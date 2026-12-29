"""A-19: use one signed owner, varying the agent and the folder independently."""

import asyncio
import json

import pytest
from test_memory_intelligence import SyntheticEncoder
from test_product_service import (
    coordinate,
    decide,
    initialize,
    model_tool_output,
    pending_approval,
    product_connection,
    settle,
)

import jarvis_core.memory_intelligence as intelligence
from jarvis_core.memory import MemoryScope
from jarvis_core.protocol import RpcError

__all__ = ["product_connection"]


async def _chats(client, root):
    first = (await initialize(client))["workspaces"][0]
    agents = [(await client.call("agents.create", {
        "name": f"Agente {name}", "instructions": f"Consulta solo las notas de {name}.",
    }))["agent"]["agent_id"] for name in ("Norte", "Sur")]

    async def chat(agent, folder):
        session = (await client.call("sessions.create", {
            "title": "Chat de memoria", "agent_id": agent, "workspace_id": folder["workspace_id"],
        }))["session"]
        return {"session_id": session["session_id"], "temporary": False}

    a = await chat(agents[0], first)
    other = root / "carpeta-dos"
    other.mkdir(mode=0o700)
    second = await coordinate(client, a, "workspace.register", {
        "name": "Carpeta dos", "path": str(other),
    })
    return {
        "AMBAR": a,
        "COBRE": await chat(agents[1], first),
        "NACAR": await chat(agents[0], second),
        "ZAFIRO": await chat(agents[1], second),
    }


async def _store(client, peer, ref, marker):
    message = "Guardar " + marker
    peer.scoped_calls[message] = [
        ("memory_store", {"key": "nota", "text": "MOSAICO " + marker}),
    ]
    run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    card = await pending_approval(client, ref, run)
    assert card["tool_name"] == "memory_store"
    assert (await decide(client, ref, card))["accepted"]
    [receipt] = (await settle(client, ref, run))["action_receipts"]
    assert receipt["succeeded"] and receipt["verified"]


async def _enable(client, ref, *, index=False):
    policy = (await client.call("memory.intelligence.status", ref))["intelligence"]["policy"]
    assert not policy["settings"]["auto_recall_enabled"]
    review = (await client.call("memory.intelligence.policy.review", {
        **ref, "expected_revision": policy["revision"], "expected_digest": policy["digest"],
        "settings": {"auto_recall_enabled": True, "auto_index_enabled": index,
                     "mode": "hybrid_local" if index else "lexical",
                     "source_policy": "approved_notes_only"},
    }))["review"]
    await client.call("memory.intelligence.policy.apply", {
        **ref, "review_id": review["review_id"], "review_digest": review["review_digest"],
    })
    return MemoryScope(policy["scope"]["agent_id"], policy["scope"]["workspace_id"])


async def test_ipc_turn_recall_and_tools_reject_another_agent_or_folder(
        product_connection, monkeypatch):
    _, client, peer, root, *_ = product_connection
    chats = await _chats(client, root)
    citations = {}
    for marker, ref in chats.items():
        await _store(client, peer, ref, marker)
        await _enable(client, ref)
        [hit] = (await client.call("memory.search", {**ref, "query": "MOSAICO"}))["matches"]
        citations[marker] = hit["citation"]
    assert len({citation["document_id"] for citation in citations.values()}) == 4

    calls = []
    chat = peer.chat

    async def capture(message, **options):
        calls.append(json.loads(options["memory_context"]))
        return await chat(message, **options)

    monkeypatch.setattr(peer, "chat", capture)
    for marker, ref in chats.items():
        [document] = (await client.call("memory.list", ref))["documents"]
        assert document["key"] == "nota" and document["revision"] == 1
        assert document["document_id"] == citations[marker]["document_id"]
        expected = "MOSAICO " + marker
        resolved = await client.call("memory.resolve", {**ref, "citation": citations[marker]})
        assert resolved["excerpt"] == expected
        others = [key for key in chats if key != marker]
        for other in others:
            assert not (await client.call("memory.search", {**ref, "query": other}))["matches"]
            with pytest.raises(RpcError, match="cita"):
                await client.call("memory.resolve", {**ref, "citation": citations[other]})
        peer.scoped_calls["MOSAICO"] = [
            ("memory_recall", {"query": "MOSAICO"}),
            ("memory_get", {"citation": citations[marker]}),
            *(("memory_get", {"citation": citations[key]}) for key in others),
        ]
        run = (await client.call("runs.start", {**ref, "message": "MOSAICO"}))["run_id"]
        assert (await settle(client, ref, run))["status"] == "completed"
        [note] = calls[-1]["notes"]
        assert note["excerpt"] == expected and calls[-1]["permissions"] is False
        recall, own, *blocked = peer.scoped_outputs["MOSAICO"]
        [match] = model_tool_output(recall)["hits"]
        assert match["citation"] == citations[marker]
        assert model_tool_output(own)["excerpt"] == expected
        assert len(blocked) == 3 and not any(response["success"] for response in blocked)
        assert all(key not in json.dumps(blocked) for key in others)


def _mock_encoder(monkeypatch, facade, encoder=SyntheticEncoder):
    monkeypatch.setattr(facade, "engine_factory", encoder)
    monkeypatch.setattr(facade, "_model_files_signature", lambda: ((1, 2, 3, 4, 5),))
    monkeypatch.setattr(intelligence, "inspect_model", lambda *a, **k: {
        "ready": True, "model_fingerprint": "d" * 64, "bytes": 42,
    })


async def test_background_index_does_not_inherit_first_chat_workspace(
        product_connection, monkeypatch):
    service, client, peer, root, *_ = product_connection
    chats = await _chats(client, root)
    facade = service.memory_intelligence
    _mock_encoder(monkeypatch, facade)
    for marker, ref in chats.items():
        await _store(client, peer, ref, marker)
    # A single loop serves all four registrations, regardless of who first
    # opened the panel. Start it outside the default workspace.
    for ref in reversed(chats.values()):
        await _enable(client, ref, index=True)
    async with asyncio.timeout(12):
        while True:
            jobs = [j for j in facade._jobs.values() if j.metadata["kind"] == "index_auto"]
            if len(jobs) == len(chats):
                break
            await asyncio.sleep(0.05)
        await asyncio.gather(*(j.task for j in jobs))
    assert all(j.metadata["phase"] == "complete" for j in jobs)
    assert len({j.scope_key for j in jobs}) == 4
    for marker, ref in chats.items():
        status = (await client.call("memory.intelligence.status", ref))["intelligence"]
        assert status["index"]["document_count"] == 1
        assert status["current_job"]["kind"] == "index_auto"
        # Every vector is identical, so only scope filtering can keep out
        # notes from the other agent or folder.
        [match] = (await client.call("memory.search", {
            **ref, "query": "MOSAICO", "mode": "hybrid_local",
        }))["matches"]
        assert match["excerpt"] == "MOSAICO " + marker


@pytest.mark.parametrize("round_trip", [False, True])
async def test_workspace_move_during_encoding_never_publishes_the_stale_index(
        product_connection, monkeypatch, round_trip):
    service, client, peer, root, *_ = product_connection
    ref = (await _chats(client, root))["ZAFIRO"]
    facade = service.memory_intelligence
    encoding, release = asyncio.Event(), asyncio.Event()

    class PausedEncoder(SyntheticEncoder):
        async def embed_document(self, text, **options):
            encoding.set()
            await release.wait()
            return await super().embed_document(text, **options)

    _mock_encoder(monkeypatch, facade, PausedEncoder)
    await _store(client, peer, ref, "ZAFIRO")
    original = await _enable(client, ref, index=True)
    try:
        await asyncio.wait_for(encoding.wait(), 10)
        [job] = facade._jobs.values()
        assert job.metadata["phase"] == "running"
        other = root / "carpeta-tres"
        other.mkdir(mode=0o700)
        await client.call("workspace.set", {**ref, "path": str(other)})
        assert not (await client.call("memory.list", ref))["documents"]
        if round_trip:
            await client.call("workspace.set", {**ref, "path": str(root / "carpeta-dos")})
            assert len((await client.call("memory.list", ref))["documents"]) == 1
    finally:
        release.set()
    await asyncio.wait_for(job.task, 5)
    assert job.metadata["phase"] == "failed"
    assert job.metadata["error"] == "memory_scope_changed"
    assert job.metadata["receipt"]["status"] == "not_published"
    assert job.metadata["receipt"]["cleanup_confirmed"]
    assert facade.index.status(original)["state"] == "absent"
