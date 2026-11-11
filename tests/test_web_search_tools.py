"""Signed search, vault and approval integration with a synthetic transport."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest
from test_product_service import (
    ProductPeer,
    coordinate,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_secret_management import PASS, open_vault, review, save, state, use
from test_secret_management import decide as decide_secret
from test_service_media import admit
from test_tavily_search import endpoint, response

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.tavily_search import TAVILY_SEARCH_ENDPOINT
from jarvis_core.web import WebError

KEY = "tvly-synthetic-test-1234"
OTHER_KEY = "tvly-synthetic-replacement-5678"
QUERY = "¿Dónde se documenta la prueba sintética?"
ROWS = [{"rank": 1, "title": "Fuente de prueba", "url": "https://www.iana.org/domains/example",
         "snippet": "Dato externo sintético"}]


class SearchPeer:
    def __init__(self):
        self.wire = []
        self.before_wire = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.unconfirmed = False

    async def __call__(self, query, limit, *, api_key, guard, deadline):
        assert deadline > asyncio.get_running_loop().time()
        self.before_wire.set()
        await self.release.wait()
        guard()
        key = api_key()
        guard(commit=True)
        self.wire.append((query, limit, key))
        if self.unconfirmed:
            raise WebError("web_search_response_unconfirmed", uncertain=True)
        guard()
        return ROWS


async def _configure(client):
    await open_vault(client)
    record = await save(client, "tavily", TAVILY_SEARCH_ENDPOINT, KEY)
    result = await use(client, record)
    assert result["connection"] == {
        "adapter": "tavily", "destination": TAVILY_SEARCH_ENDPOINT, "status": "configured",
    }
    assert KEY not in json.dumps(result)
    return record


async def _start(client, model, ref, **arguments):
    identity = uuid4().hex
    params = {**ref, "request_id": identity, "message": f"Consulta sintética {identity}"}
    model.scoped_calls[params["message"]] = [("web_search", arguments)]
    assert (await client.call("runs.start", params))["run_id"] == identity
    return params


def _choice(ref, card, **overrides):
    return {**ref, "approval_id": card["approval_id"], "digest": card["digest"],
            "allow": True, **overrides}


async def test_web_search_requires_exact_fresh_approval_and_retains_sources(product_connection):
    service, client, model, _, identity, _ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    await initialize(client)
    await _configure(client)
    assert not transport.before_wire.is_set()
    ref = await new_session(client)
    sibling = await new_session(client)
    run = await _start(client, model, ref, query=QUERY, limit=2)
    card = await pending_approval(client, ref, run["request_id"])
    assert card["tool_name"] == "web_search" and card["requester_client_id"] == identity.client_id
    assert card["arguments"] == {"query": QUERY, "limit": 2}
    assert KEY not in json.dumps(card)
    assert not transport.before_wire.is_set()
    assert not (await client.call("approvals.decide", _choice(sibling, card)))["accepted"]
    bad_digest = "0" * 64 if card["digest"] != "0" * 64 else "1" * 64
    assert not (await client.call("approvals.decide", _choice(ref, card, digest=bad_digest)))[
        "accepted"]
    for scope in ("session", "always"):
        with pytest.raises(RpcError, match="aprobación nueva"):
            await client.call("approvals.decide", _choice(ref, card, remember=scope))
    assert not transport.before_wire.is_set()
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    receipt = await settle(client, ref, run["request_id"])
    [action] = receipt["action_receipts"]
    assert action["succeeded"] and not action["verified"] and action["effect_status"] == "known"
    expected = {"provider": "tavily", "results": ROWS, "source_status": "external_unverified",
                "permits_replay": False}
    assert json.loads(action["output"]) == expected and not action["output_truncated"]
    assert action["output_sha256"] == hashlib.sha256(action["output"].encode()).hexdigest()
    [model_reply] = model.scoped_outputs[run["message"]]
    assert model_tool_output(model_reply) == expected
    assert "sin verificación independiente" in model_reply["contentItems"][1]["text"]
    assert KEY not in json.dumps([receipt, model_reply])
    assert transport.wire == [(QUERY, 2, KEY)]

    repeat = await _start(client, model, ref, query=QUERY, limit=2)
    repeated = await pending_approval(client, ref, repeat["request_id"])
    assert repeated["approval_id"] != card["approval_id"] and repeated["digest"] != card["digest"]
    assert not (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    assert (await client.call("approvals.decide", _choice(ref, repeated, allow=False)))["accepted"]
    assert (await settle(client, ref, repeat["request_id"]))["error"] == "approval_denied"
    assert (await settle(client, ref, run["request_id"])) == receipt
    assert transport.wire == [(QUERY, 2, KEY)]


async def test_web_search_receipt_preserves_all_openable_sources_above_preview_limit(
    product_connection, monkeypatch,
):
    _, client, model, *_ = product_connection
    results = [{
        "rank": rank,
        "title": f"Documentación de prueba {rank}",
        "url": f"https://example.org/referencia/{rank}?idioma=es&pagina={rank}",
        "snippet": ("Información pública, edición en español. " * 8).strip(),
    } for rank in range(1, 9)]
    reply = response(json.dumps({"results": [
        {"title": row["title"], "url": row["url"], "content": row["snippet"]}
        for row in results
    ]}, ensure_ascii=False).encode())
    writer, events, _, _ = endpoint(monkeypatch, reply)
    await initialize(client)
    await _configure(client)
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY, limit=8)
    card = await pending_approval(client, ref, run["request_id"])
    assert not events
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]

    settled = await settle(client, ref, run["request_id"])
    [receipt] = settled["action_receipts"]
    [model_reply] = model.scoped_outputs[run["message"]]
    assert settled["status"] == "completed" and receipt["succeeded"] and not receipt["verified"]
    assert receipt["effect_status"] == "known" and not receipt["output_truncated"]
    raw = receipt["output"].encode()
    assert receipt["output_bytes"] == len(raw) > 512
    assert receipt["output_sha256"] == hashlib.sha256(raw).hexdigest()
    assert json.loads(raw) == model_tool_output(model_reply) == {
        "provider": "tavily", "results": results,
        "source_status": "external_unverified", "permits_replay": False,
    }
    [request] = writer.requests
    assert json.loads(request.split(b"\r\n\r\n", 1)[1])["max_results"] == 8
    assert [event for event in events if isinstance(event, tuple) and event[0] == "resolve"] == [
        ("resolve", "api.tavily.com"),
    ]


async def test_web_search_only_offered_to_selected_private_owner(product_connection):
    service, client, model, root, _, clients = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    await initialize(client)
    private = await new_session(client)
    temporary = await new_session(client, temporary=True)
    shared = await new_session(client)
    foreign = ClientIdentity.generate()
    await admit(client, foreign)
    other = LocalRpcClient(service.directory, identity=foreign, max_frame_bytes=1024 * 1024)
    clients.append(other)
    await other.connect()
    foreign_workspace = root / "espacio-sintetico-ajeno"
    foreign_workspace.mkdir(mode=0o700)
    service.product.coordination.register_workspace(
        foreign.client_id, workspace_id=uuid4().hex, name="Carpeta de prueba ajena",
        path=foreign_workspace,
    )
    foreign_private = await new_session(other)
    await coordinate(client, shared, "session.member", {
        "member_id": foreign.client_id, "role": "collaborate", "expected_revision": 1,
    })
    offered = {}
    chat = model.chat

    async def observe(message, **options):
        offered[message] = {row["name"] for row in options["tool_specs"]}
        return await chat(message, **options)

    model.chat = observe

    async def hidden(actor, ref):
        run = await _start(actor, model, ref, query=QUERY)
        receipt = await settle(actor, ref, run["request_id"])
        assert "web_search" not in offered[run["message"]]
        assert not receipt["action_receipts"]
        assert not (await actor.call("approvals.list", ref))["approvals"]

    await hidden(client, private)
    await _configure(client)
    await hidden(client, temporary)
    await hidden(client, shared)
    await hidden(other, shared)
    await hidden(other, foreign_private)
    await client.call("secrets.lock")
    await hidden(client, private)
    assert not transport.before_wire.is_set()


@pytest.mark.parametrize("invalidate", ["replace", "revoke"])
async def test_web_search_selection_is_pinned_until_dispatch(product_connection, invalidate):
    service, client, model, *_ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    transport.release.clear()
    await initialize(client)
    record = await _configure(client)
    replacement = await save(client, "tavily", TAVILY_SEARCH_ENDPOINT, OTHER_KEY)
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY)
    card = await pending_approval(client, ref, run["request_id"])
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    try:
        await asyncio.wait_for(transport.before_wire.wait(), 3)
        if invalidate == "replace":
            await use(client, replacement)
        else:
            await decide_secret(client, await review(client, "revoke", record=record))
    finally:
        transport.release.set()
    [action] = (await settle(client, ref, run["request_id"]))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "known"
    assert not action["output"] and not transport.wire


async def test_web_search_unconfirmed_request_is_not_replayed(product_connection):
    service, client, model, *_ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    transport.unconfirmed = True
    await initialize(client)
    await _configure(client)
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY)
    card = await pending_approval(client, ref, run["request_id"])
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    receipt = await settle(client, ref, run["request_id"])
    [action] = receipt["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert action["error"] == "web_search_response_unconfirmed" and not action["output"]
    assert (await client.call("runs.start", run))["run_id"] == run["request_id"]
    assert not (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    assert (await settle(client, ref, run["request_id"])) == receipt
    assert transport.wire == [(QUERY, 5, KEY)]


async def test_vault_restart_and_revocation_keep_real_search_receipts_secret_free(
    product_connection, monkeypatch,
):
    service, client, model, _, identity, _ = product_connection
    reply = response(json.dumps({"results": [
        {"title": ROWS[0]["title"], "url": ROWS[0]["url"], "content": ROWS[0]["snippet"]},
        {"title": "Eco en texto", "url": "https://example.org/echo", "content": KEY},
        {"title": "Eco en enlace", "url": f"https://example.org/?value=%74{KEY[1:]}"},
    ]}).encode())
    writer, _, _, _ = endpoint(monkeypatch, reply)
    await initialize(client)
    record = await _configure(client)
    ref = await new_session(client)
    first = await _start(client, model, ref, query=QUERY, limit=3)
    approval = await pending_approval(client, ref, first["request_id"])
    assert (await client.call("approvals.decide", _choice(ref, approval)))["accepted"]
    saved = await settle(client, ref, first["request_id"])
    [success] = saved["action_receipts"]
    [first_model_reply] = model.scoped_outputs[first["message"]]
    assert success["succeeded"] and success["effect_status"] == "known"
    assert json.loads(success["output"])["results"] == ROWS
    assert model_tool_output(first_model_reply)["results"] == ROWS
    assert success["output_sha256"] == hashlib.sha256(success["output"].encode()).hexdigest()
    [request] = writer.requests
    headers, payload = request.split(b"\r\n\r\n")
    assert f"\r\nAuthorization: Bearer {KEY}\r\n".encode() in headers + b"\r\n"
    assert KEY.encode() not in payload and writer.closed and writer.joined
    old_review = await review(client, "use", record=record)
    await client.aclose()
    await service.aclose()

    restarted_model = ProductPeer()
    restarted = JarvisService(service.directory, restarted_model,
                              bootstrap_public_key=identity.public_key)
    restarted_model.service = restarted
    blocked_writer, events, _, _ = endpoint(monkeypatch, reply)
    await restarted.start()
    try:
        async with LocalRpcClient(restarted.directory, identity=identity) as owner:
            async def assert_unselected():
                run = await _start(owner, restarted_model, ref, query=QUERY)
                unavailable = await settle(owner, ref, run["request_id"])
                assert unavailable["error"] == "tool_not_offered"
                assert not unavailable["action_receipts"]
                assert not (await owner.call("approvals.list", ref))["approvals"]

            assert await state(owner) == {"state": "locked", "revision": record["revision"],
                                          "secrets": []}
            assert await settle(owner, ref, first["request_id"]) == saved
            # Like the desktop client, reopen the product context on the new service.
            await initialize(owner)
            with pytest.raises(RpcError) as locked:
                await use(owner, record)
            await assert_unselected()
            unlocked = await open_vault(owner, create=False)
            assert unlocked["secrets"] == [record]
            with pytest.raises(RpcError) as stale:
                await decide_secret(owner, old_review)
            await assert_unselected()
            assert not events

            assert (await use(owner, record))["connection"]["status"] == "configured"
            run = await _start(owner, restarted_model, ref, query=QUERY)
            try:
                card = await pending_approval(owner, ref, run["request_id"])
            except TimeoutError:
                latest = await owner.call("runs.get", {**ref, "run_id": run["request_id"]})
                current = latest["run"]
                pytest.fail("No apareció la aprobación tras reabrir el perfil: "
                            f"{current['status']}/{current['error']}/{current['error_type']}")
            # Revoke the selected version before approving the next operation.
            revoked = await decide_secret(owner, await review(owner, "revoke", record=record))
            assert revoked["vault"]["secrets"] == []
            assert (await owner.call("approvals.decide", _choice(ref, card)))["accepted"]
            refused = await settle(owner, ref, run["request_id"])
            [failure] = refused["action_receipts"]
            assert not failure["succeeded"] and failure["effect_status"] == "known"
            assert failure["error"] == "web_search_unavailable" and not failure["output"]
            assert not (await owner.call("approvals.decide", _choice(ref, card)))["accepted"]
            with pytest.raises(RpcError) as removed:
                await use(owner, record)
            await assert_unselected()
            assert not events and not blocked_writer.requests
            public_data = json.dumps([
                approval, saved, first_model_reply, unlocked, card, revoked, refused,
                restarted_model.scoped_outputs, str(locked.value), str(stale.value),
                str(removed.value),
            ], ensure_ascii=False)
            assert all(marker not in public_data for marker in (PASS, KEY))
            for path in restarted.directory.rglob("*"):
                if path.is_file():
                    assert path.stat().st_size <= 4 * 1024 * 1024
                    raw = path.read_bytes()
                    assert all(marker.encode() not in raw for marker in (PASS, KEY)), path.name
    finally:
        await restarted.aclose()
