"""Synthetic budget boundaries, checkpoint preservation and signed service integration."""

import json
from dataclasses import replace
from uuid import uuid4

import pytest
from test_codex_usage import CounterPeer, _window
from test_service_management import new_agent, run, session
from test_service_session_context import context_host as context_host

from jarvis_core.codex import CodexError
from jarvis_core.context_budget import history_budget, prepare_history
from jarvis_core.state import SessionRef, StateStore


def inputs(**changes):
    return {"message": "Pregunta", "tool_specs": [], "instructions": "",
            "memory_context": "", "context_data": "", **changes}


def test_budget_reserves_utf8_text_and_an_independent_tool_allowance():
    assert history_budget(**inputs()) == 16000
    values = inputs(message="ñ" * 15000, instructions="á" * 4000, context_data="x" * 10000,
                    memory_context="m" * 3000)
    assert history_budget(**values) == 65536 - 4096 - 51000
    tools = [{"name": "a", "description": ""}]
    size = len(json.dumps(tools, ensure_ascii=False).encode())
    tools[0]["description"] = "x" * (262144 - size)
    assert history_budget(**{**values, "tool_specs": tools}) == 65536 - 4096 - 51000 - 20
    tools[0]["description"] += "x"
    with pytest.raises(CodexError, match="codex_tools_invalid"):
        history_budget(**{**values, "tool_specs": tools})


def test_essential_input_overflow_fails_before_loading_any_history():
    exact = inputs(message="m" * 32000, instructions="i" * 8192, context_data="c" * 16000,
                   memory_context="e" * 5248)
    assert history_budget(**exact) == 0
    with pytest.raises(CodexError, match="codex_context_budget_exceeded"):
        prepare_history(None, None, run_id=uuid4().hex, frozen=None,
                        **{**exact, "memory_context": "e" * 5249})


def test_frozen_handoff_is_all_or_nothing_with_no_fallback_to_live_data():
    frozen = [{"type": "message", "role": "user",
               "content": [{"type": "input_text", "text": "ñ"}]}]
    initial = len(json.dumps(frozen, ensure_ascii=False, separators=(",", ":")).encode())
    frozen[0]["content"][0]["text"] += "x" * (16000 - initial)
    history, budget = prepare_history(None, None, run_id=uuid4().hex, frozen=frozen, **inputs())
    assert history is frozen and budget == 16000
    with pytest.raises(CodexError, match="session_yield_history_too_large"):
        prepare_history(None, None, run_id=uuid4().hex, frozen=frozen,
                        **inputs(message="p" * 32000, instructions="i" * 8192,
                                 memory_context="m" * 8000))
    frozen[0]["content"][0]["text"] += "x"
    with pytest.raises(CodexError, match="session_yield_history_too_large"):
        prepare_history(None, None, run_id=uuid4().hex, frozen=frozen, **inputs())
    assert frozen[0]["content"][0]["text"] == "ñ" + "x" * (16001 - initial)


def test_checkpoint_that_cannot_fit_is_not_removed_or_sliced(tmp_path):
    with StateStore(tmp_path.resolve() / "profile" / "state.sqlite3") as store:
        ref = store.create_session().ref
        store.append_message(ref, "user", "Inicio " + "ñ" * 3000)
        before = store.compact_context(ref, expected_revision=1, operation_id=uuid4().hex)
        for extra in (11000, 16000):
            with pytest.raises(CodexError, match="context_checkpoint_exceeds_budget"):
                prepare_history(store, ref, run_id=uuid4().hex, frozen=None,
                                **inputs(message="p" * 32000, instructions="i" * 8192,
                                         context_data="c" * extra, memory_context="m" * 5248))
        assert store.context_snapshot(ref) == before
        history, _ = prepare_history(store, ref, run_id=uuid4().hex, frozen=None, **inputs())
        assert "Inicio " + "ñ" * 3000 in history[0]["content"][0]["text"]


async def test_fresh_turn_fits_recent_messages_once_and_resumes_without_reinjecting(
    context_host, monkeypatch,
):
    service, client, peer, _ = context_host
    agent = await new_agent(client, instructions="i" * 8000)
    ref = await session(client, agent=agent["agent_id"])
    scope = SessionRef(**ref)
    service.store.append_message(scope, "user", "ANTIGUO " + "x" * 11000)
    service.store.append_message(scope, "assistant", "Datos recientes")
    monkeypatch.setattr(service, "_media_context", lambda *_: "x" * 15000)
    prompt = "ñ" * 15000
    first = await run(client, ref, prompt)
    assert first["status"] == "completed"
    sent, options = peer.calls[0]
    assert sent == prompt and options["thread_id"] is None
    assert [item["content"][0]["text"] for item in options["history"]] == ["Datos recientes"]
    budget = history_budget(**inputs(
        message=prompt, tool_specs=options["tool_specs"], instructions=options["instructions"],
        memory_context=options.get("memory_context", ""), context_data=options["context_data"],
    ))
    events = (await client.call("events.poll", {**ref, "run_id": first["run_id"]}))["events"]
    assert 0 < budget < 11000
    assert [row["payload"] for row in events if row["kind"] == "context.restored"] == [
        {"messages": 1, "budget_bytes": budget},
    ]
    thread = service.store.get_session(scope).provider_thread_id
    assert thread
    assert (await run(client, ref, "Siguiente"))["status"] == "completed"
    assert peer.calls[1][1]["thread_id"] == thread
    assert peer.calls[1][1]["history"] == []


async def test_signed_turn_with_oversized_essentials_fails_locally_and_can_retry(
    context_host, monkeypatch,
):
    service, client, peer, _ = context_host
    agent = await new_agent(client, instructions="i" * 8192)
    ref = await session(client, agent=agent["agent_id"])
    prepare = service.memory_intelligence.prepare_recall

    async def full_memory(*args):
        return replace(await prepare(*args), text="m" * 8000)

    monkeypatch.setattr(service.memory_intelligence, "prepare_recall", full_memory)
    monkeypatch.setattr(service, "_media_context", lambda *_: "x" * 16000)
    failed = await run(client, ref, "p" * 32000)
    assert failed["status"] == "failed" and failed["error"] == "codex_context_budget_exceeded"
    assert peer.calls == []
    assert (await run(client, ref, "Reintentar"))["status"] == "completed"
    assert len(peer.calls) == 1 and peer.calls[0][1]["history"] == []


@pytest.mark.parametrize("temporary", [False, True])
async def test_rejected_pending_message_preserves_thread_and_releases_budget(
        context_host, temporary):
    service, client, peer, root = context_host
    await client.call("product.initialize", {})
    ref = await session(client, temporary=temporary)
    await client.call("product.coordination", {**ref, "kind": "budget.configure",
        "arguments": {"token_limit": 2000, "expected_revision": 0}})
    provider = CounterPeer(root / "counter", [
        [(None, _window(last=1000, window=5100, total=1000))], [(None, 1010)],
    ])
    peer.chat = provider.chat
    try:
        assert (await run(client, ref, "Uno"))["status"] == "completed"
        rejected = await run(client, ref, "ññx")
        assert rejected["status"] == "failed" and rejected["outcome"] == "known"
        assert rejected["error"] == "codex_context_budget_exceeded"
        assert service.store.get_session(SessionRef(**ref)).provider_thread_id == "own-thread"
        budget = (await client.call("product.snapshot", ref))["budget"]
        assert budget["actual_tokens"] == budget["committed_tokens"] == 1000
        assert (await run(client, ref, "ññ"))["status"] == "completed"
        assert [name for name, _ in provider.requests] == [
            "thread/start", "turn/start", "turn/start",
        ]
        assert provider.requests[-1][1]["threadId"] == "own-thread"
        assert provider.requests[-1][1]["input"] == [{"type": "text", "text": "ññ"}]
        assert (await client.call("product.snapshot", ref))["budget"]["actual_tokens"] == 1010
    finally:
        await provider.aclose()


async def test_remote_error_with_same_text_does_not_claim_zero_dispatch(context_host):
    service, client, peer, _ = context_host
    ref = await session(client)
    await run(client, ref, "Inicio")

    async def uncertain(*args, **kwargs):
        raise CodexError("codex_context_budget_exceeded")

    peer.chat = uncertain
    rejected = await run(client, ref, "Segundo")
    assert rejected["status"] == "failed" and rejected["outcome"] == "unknown"
    assert service.store.get_session(SessionRef(**ref)).provider_thread_id is None
