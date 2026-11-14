"""Signed search and approval integration with a synthetic transport."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest
from test_parallel_search import SearchEndpoint, handshake, search_result
from test_product_service import (
    coordinate,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_secret_management import open_vault, review
from test_service_media import admit

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.parallel_search import SEARCH_PROVIDER
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.web import WebError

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

    async def __call__(self, query, limit, *, guard, deadline):
        assert deadline > asyncio.get_running_loop().time()
        self.before_wire.set()
        await self.release.wait()
        guard()
        guard(commit=True)
        self.wire.append((query, limit))
        if self.unconfirmed:
            raise WebError("web_search_response_unconfirmed", uncertain=True)
        guard()
        return ROWS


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
    assert not transport.before_wire.is_set()
    ref = await new_session(client)
    sibling = await new_session(client)
    run = await _start(client, model, ref, query=QUERY, limit=2)
    card = await pending_approval(client, ref, run["request_id"])
    assert card["tool_name"] == "web_search" and card["requester_client_id"] == identity.client_id
    assert card["arguments"] == {"query": QUERY, "limit": 2}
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
    expected = {"provider": SEARCH_PROVIDER, "results": ROWS,
                "source_status": "external_unverified", "permits_replay": False}
    assert json.loads(action["output"]) == expected and not action["output_truncated"]
    assert action["output_sha256"] == hashlib.sha256(action["output"].encode()).hexdigest()
    [model_reply] = model.scoped_outputs[run["message"]]
    assert model_tool_output(model_reply) == expected
    assert "sin verificación independiente" in model_reply["contentItems"][1]["text"]
    assert transport.wire == [(QUERY, 2)]

    repeat = await _start(client, model, ref, query=QUERY, limit=2)
    repeated = await pending_approval(client, ref, repeat["request_id"])
    assert repeated["approval_id"] != card["approval_id"] and repeated["digest"] != card["digest"]
    assert not (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    assert (await client.call("approvals.decide", _choice(ref, repeated, allow=False)))["accepted"]
    assert (await settle(client, ref, repeat["request_id"]))["error"] == "approval_denied"
    assert (await settle(client, ref, run["request_id"])) == receipt
    assert transport.wire == [(QUERY, 2)]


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
    rows = [{"title": row["title"], "url": row["url"], "excerpts": [row["snippet"]]}
            for row in results]
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result(rows)])
    await initialize(client)
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY, limit=8)
    card = await pending_approval(client, ref, run["request_id"])
    assert not endpoint.requests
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
        "provider": SEARCH_PROVIDER, "results": results,
        "source_status": "external_unverified", "permits_replay": False,
    }
    assert len(endpoint.requests) == 3
    headers, payload = endpoint.requests[-1][1:]
    assert "authorization" not in headers
    assert payload["params"]["arguments"] == {"objective": QUERY, "search_queries": [QUERY]}
    endpoint.assert_closed()


async def test_web_search_only_offered_to_private_owner(product_connection):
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

    await hidden(client, temporary)
    await hidden(client, shared)
    await hidden(other, shared)
    assert not transport.before_wire.is_set()
    for actor, ref in ((client, private), (other, foreign_private)):
        run = await _start(actor, model, ref, query=QUERY)
        card = await pending_approval(actor, ref, run["request_id"])
        assert "web_search" in offered[run["message"]]
        assert (await actor.call("approvals.decide", _choice(ref, card, allow=False)))["accepted"]
        assert (await settle(actor, ref, run["request_id"]))["error"] == "approval_denied"
    assert not transport.before_wire.is_set()


async def test_web_search_rechecks_scope_before_dispatch(product_connection):
    service, client, model, *_ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    transport.release.clear()
    await initialize(client)
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY)
    card = await pending_approval(client, ref, run["request_id"])
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    try:
        await asyncio.wait_for(transport.before_wire.wait(), 3)
        service._maintenance = True
        transport.release.set()
        [action] = (await settle(client, ref, run["request_id"]))["action_receipts"]
    finally:
        service._maintenance = False
        transport.release.set()
    assert not action["succeeded"] and action["effect_status"] == "known"
    assert not action["output"] and not transport.wire


async def test_legacy_vault_reference_can_be_revoked_but_never_used_for_search(product_connection):
    service, client, model, _, identity, _ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    await initialize(client)
    vault = await open_vault(client)
    target = "https://api.tavily.com/search"
    with pytest.raises(RpcError):
        await review(client, "put", target=("tavily", target))
    # Seed the format already present in old profiles, below the retired IPC adapter.
    record = service.secrets.vault.put(
        identity.client_id, label="Referencia anterior", destination=target,
        adapter="tavily", value="tvly-synthetic-inactive-1234",
        expected_revision=vault["revision"], guard=lambda: None,
    )
    for action in ("use", "rotate"):
        with pytest.raises(RpcError):
            await review(client, action, record=record)
    ticket = await review(client, "revoke", record=record)
    revoked = await client.call("secrets.decide", {
        "review_id": ticket["review_id"], "digest": ticket["digest"], "allow": True,
    })
    assert revoked["vault"]["secrets"] == []
    await client.call("secrets.lock")
    ref = await new_session(client)
    run = await _start(client, model, ref, query=QUERY)
    card = await pending_approval(client, ref, run["request_id"])
    assert (await client.call("approvals.decide", _choice(ref, card)))["accepted"]
    [action] = (await settle(client, ref, run["request_id"]))["action_receipts"]
    assert action["succeeded"] and json.loads(action["output"])["provider"] == SEARCH_PROVIDER
    assert transport.wire == [(QUERY, 5)]


async def test_web_search_unconfirmed_request_is_not_replayed(product_connection):
    service, client, model, *_ = product_connection
    transport = service.web_search_tools.transport = SearchPeer()
    transport.unconfirmed = True
    await initialize(client)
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
    assert transport.wire == [(QUERY, 5)]
