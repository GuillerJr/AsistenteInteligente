"""A-50 policy at the owner RPC and authenticated delivery boundaries."""

from uuid import uuid4

import pytest
from test_service_management import ManagementPeer, run, session
from test_service_management import management as management

from jarvis_core.agent_link import AgentLinkError
from jarvis_core.agent_messages import SECOND, Contact, digest
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef


def decision(ref, review):
    return {**ref, "review_id": review["review_id"],
            "review_digest": review["review_digest"], "allow": True}


async def review(client, ref, action, **kwargs):
    status = await client.call("a2a.status", ref)
    return await client.call("a2a.review", {
        **ref, "action": action, "local_fingerprint": status["local"]["fingerprint"],
        "peer_fingerprint": status["peer"]["fingerprint"] if status["peer"] else None,
        **kwargs,
    })


async def approve(client, ref, action, **kwargs):
    ticket = await review(client, ref, action, **kwargs)
    return await client.call("a2a.decide", decision(ref, ticket))


@pytest.fixture
async def linked(management):
    first, a, _, root = management
    second = JarvisService(root / "b", ManagementPeer())
    try:
        await second.start()
        async with LocalRpcClient(root / "b", max_frame_bytes=1024 * 1024) as b:
            for client in (a, b):
                await client.call("product.initialize", {})
            src, dst = await session(a), await session(b)
            origin = (await run(a, src, "Origen"))["run_id"]
            source = await a.call("a2a.status", src)
            target = await b.call("a2a.status", dst)
            await approve(a, src, "pair", code=target["local"]["code"])
            await approve(b, dst, "pair", code=source["local"]["code"])
            yield first.agent_exchanges, a, src, second.agent_exchanges, b, dst, origin
    finally:
        await second.aclose()


async def test_invalid_contact_temporary_session_and_review_scope(management):
    service, client, _, root = management
    ref, other = await session(client), await session(client)
    with pytest.raises(RpcError):
        await client.call("a2a.status", await session(client, temporary=True))
    card = (await client.call("a2a.status", ref))["local"]
    endpoint = {"public_key": "a" * 64, "path": str(root / "b" / "agents.sock")}
    code = Contact.create(endpoint, uuid4().hex, "prueba").card["code"]
    for invalid in (card["code"], code + "=", code + "A", "jarvis1.!!!!", None, "x" * 2049):
        with pytest.raises(RpcError):
            await review(client, ref, "pair", code=invalid)
    old = decision(ref, await review(client, ref, "pair", code=code))
    ticket = decision(ref, await review(client, ref, "pair", code=code))
    for forged in (old, ticket | other, ticket | {"review_digest": "0" * 64},
                   ticket | {"allow": 1}, ticket | {"code": code}):
        with pytest.raises(RpcError):
            await client.call("a2a.decide", forged)
    service.agent_exchanges.clock = lambda: 10**25
    with pytest.raises(RpcError):
        await client.call("a2a.decide", ticket)
    assert not (root / "p" / "agents.sock").exists()


@pytest.mark.parametrize("scope", ["read", "owner"])
async def test_non_owner_of_shared_chat_cannot_access_or_confirm(management, scope):
    _, client, _, root = management
    await client.call("product.initialize", {})
    ref = await session(client)
    identity = ClientIdentity.generate()
    invite = await client.call("clients.review", {
        "public_key": identity.public_key, "scope": scope, "expected_revision": 1})
    await client.call("clients.admit", {k: invite[k] for k in ("review_id", "review_digest")})
    await client.call("product.coordination", {
        **ref, "kind": "session.member", "arguments": {
            "member_id": identity.client_id, "expected_revision": 1,
            "role": "read" if scope == "read" else "collaborate",
        },
    })
    endpoint = {"public_key": "b" * 64, "path": str(root / "b" / "agents.sock")}
    code = Contact.create(endpoint, uuid4().hex, "prueba").card["code"]
    ticket = await review(client, ref, "pair", code=code)
    async with LocalRpcClient(root / "p", identity=identity) as other:
        for method, params in (
            ("a2a.status", ref), ("a2a.decide", decision(ref, ticket)),
            ("a2a.review", {**ref, "action": "pair", "code": code, "peer_fingerprint": None,
                            "local_fingerprint": ticket["local"]["fingerprint"]})):
            with pytest.raises(RpcError):
                await other.call(method, params)
    assert (await client.call("a2a.decide", decision(ref, ticket)))["status"] == "paired"


async def test_question_bound_to_latest_turn_and_revoked_before_send(linked):
    first, a, src, _, b, dst, origin = linked
    arguments = {"text": "consulta", "run_id": origin, "timeout_seconds": 60}
    for invalid in ({"text": "  /start"}, {"text": "x\x01"}, {"text": "é" * 2001},
                    {"tools": []}, {"timeout_seconds": True}, {"timeout_seconds": 301},
                    {"run_id": uuid4().hex}):
        with pytest.raises(RpcError):
            await review(a, src, "ask", **(arguments | invalid))
    ask = decision(src, await review(a, src, "ask", **arguments))
    arguments["run_id"] = (await run(a, src, "Segundo turno"))["run_id"]
    with pytest.raises(RpcError):
        await a.call("a2a.decide", ask)
    ask = decision(src, await review(a, src, "ask", **arguments))
    await a.call("approvals.revoke", src)
    with pytest.raises(RpcError):
        await a.call("a2a.decide", ask)
    assert not first.routes
    assert not (await b.call("a2a.status", dst))["items"]


async def test_signed_replay_unknown_wrong_turn_wrong_parent_late_and_command(linked):
    first, a, src, second, b, dst, origin = linked
    sent = await approve(a, src, "ask", text="Consulta", run_id=origin, timeout_seconds=60)
    route = first.routes[SessionRef(**src)]
    question = route.items[sent["message_id"]].question
    peer = route.peer.endpoint
    own = first.link.endpoint
    with pytest.raises(RpcError):
        await second.receive("0" * 64, question)
    for change in ({}, {"source": "c" * 64}, {"target": "e" * 64}, {"method": "runs.start"},
                   {"text": "/nuevo"}, {"sent_ns": 0}, {"timeout_seconds": 301}):
        frame = (question | {"id": uuid4().hex} | change) if change else question
        with pytest.raises(AgentLinkError):
            await first.link.exchange(peer, frame, guard=lambda: None)
    assert len((await b.call("a2a.status", dst))["items"]) == 1
    frame = {"id": uuid4().hex, "kind": "reply", "source": question["target"],
             "target": question["source"], "run_id": origin, "text": "Respuesta",
             "parent_id": question["id"], "parent_digest": digest(question),
             "sent_ns": second.clock()}
    for change in ({"run_id": uuid4().hex}, {"parent_id": uuid4().hex},
                   {"parent_digest": "0" * 64}, {"text": " /reset"}, {"permissions": ["all"]}):
        with pytest.raises(AgentLinkError):
            await second.link.exchange(own, frame | change, guard=lambda: None)
    ticket = await review(b, dst, "reply", text="Sí", parent_id=question["id"])
    first.clock = second.clock = lambda: question["sent_ns"] + 60 * SECOND
    with pytest.raises(RpcError):
        await b.call("a2a.decide", decision(dst, ticket))
    with pytest.raises(AgentLinkError):
        await second.link.exchange(own, frame, guard=lambda: None)
    for client, ref in ((a, src), (b, dst)):
        item, = (await client.call("a2a.status", ref))["items"]
        assert item["status"] == "expired" and item["reply"] is None


async def test_response_remains_on_original_turn_and_cannot_be_reused(linked):
    first, a, src, second, b, dst, origin = linked
    other = await session(a)
    args = {"text": "consulta", "run_id": origin, "timeout_seconds": 120}
    one = (await approve(a, src, "ask", **args))["message_id"]
    two = (await approve(a, src, "ask", **args))["message_id"]
    later = (await run(a, src, "No es el destino"))["run_id"]
    reply = await approve(b, dst, "reply", parent_id=one, text="Respuesta uno")
    assert reply["status"] == "sent"
    status = await a.call("a2a.status", src)
    assert status["run_id"] == later != origin
    assert not (await a.call("a2a.status", other))["items"]
    assert status["items"][0]["run_id"] == origin
    assert status["items"][0]["reply"] == "Respuesta uno"
    route = first.routes[SessionRef(**src)]
    for parent_id in (one, two):
        question = route.items[parent_id].question
        frame = {"id": reply["operation_id"], "kind": "reply", "source": question["target"],
                 "target": question["source"], "run_id": origin, "text": "Copia",
                 "parent_id": parent_id, "parent_digest": digest(question),
                 "sent_ns": second.clock()}
        with pytest.raises(AgentLinkError):
            await second.link.exchange(first.link.endpoint, frame, guard=lambda: None)
    assert (await a.call("a2a.status", src))["items"][1]["reply"] is None


async def test_lost_ack_preserves_one_delivery_and_no_repeat(linked, monkeypatch):
    first, a, src, _, b, dst, origin = linked
    exchange = first.link.exchange

    async def lose_ack(*args, **kwargs):
        await exchange(*args, **kwargs)
        raise AgentLinkError("agent_link_timeout")

    monkeypatch.setattr(first.link, "exchange", lose_ack)
    ticket = await review(a, src, "ask", text="consulta", run_id=origin, timeout_seconds=90)
    receipt = await a.call("a2a.decide", decision(src, ticket))
    assert receipt["status"] == "uncertain"
    with pytest.raises(RpcError):
        await a.call("a2a.decide", decision(src, ticket))
    assert len((await b.call("a2a.status", dst))["items"]) == 1
    await approve(b, dst, "reply", text="Confirmado", parent_id=receipt["message_id"])
    item, = (await a.call("a2a.status", src))["items"]
    assert item["status"] == "answered" and item["reply"] == "Confirmado"
