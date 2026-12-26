"""Signed supervisor handoff. No process is signalled or restarted by these tests."""

import asyncio
import os
import re
from uuid import uuid4

import pytest
import test_session_portals as portals
from test_product_service import (
    decide,
    initialize,
    interact,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_service_parent_lifetime import arguments
from test_setup_assistant import admit

import jarvis_core.service as module
from jarvis_core.host_profile import HostProfileError
from jarvis_core.protocol import RpcError

_IDENTITY = "gateway.service_restart.identity"
_STATUS = "gateway.service_restart.status"
_CLAIM = "gateway.service_restart.claim"
_DISMISS = "gateway.service_restart.dismiss"
_PATH = "maintenance.service_restart_generation"


async def _status(client, ref):
    return (await client.call(_STATUS, {"session_id": ref["session_id"]}))["request"]


async def _generation(client, peer, ref):
    message = f"Generación sintética {uuid4().hex}"
    peer.scoped_calls[message] = [("gateway_config", {"action": "config.get", "path": _PATH})]
    run = await client.call("runs.start", {**ref, "message": message})
    assert (await settle(client, ref, run["run_id"]))["status"] == "completed"
    result = model_tool_output(peer.scoped_outputs[message][0])
    assert result["owner_controlled"] is True
    return result["value"]


async def _propose(client, peer, ref, *, stale=False):
    generation = await _generation(client, peer, ref)
    assert re.fullmatch(r"[a-f0-9]{32}", generation)
    if stale:
        generation = "0" * 32 if generation != "0" * 32 else "1" * 32
    args = {"action": "restart_service", "expected_generation": generation}
    message = f"Reinicio sintético {uuid4().hex}"
    peer.scoped_calls[message] = [("gateway", args)]
    run = await client.call("runs.start", {**ref, "message": message, "request_id": uuid4().hex})
    card = await pending_approval(client, ref, run["run_id"])
    assert card["tool_name"] == "gateway" and card["arguments"] == args
    assert card["requires_fresh_approval"] is True
    return message, run["run_id"], card


def _scheduled(peer, message):
    output = model_tool_output(peer.scoped_outputs[message][0])
    request_id = output["request_id"]
    assert re.fullmatch(r"[a-f0-9]{32}", request_id)
    assert output == {
        "scheduled": True, "restarted": False, "request_id": request_id,
        "confirmation_required": True, "expires_in_seconds": 300,
    }
    return request_id


async def _ready(service, client, peer, ref):
    message, run_id, card = await _propose(client, peer, ref)
    assert await decide(client, ref, card) == {"accepted": True}
    final = await settle(client, ref, run_id)
    assert final["status"] == "completed" and final["cleanup_confirmed"]
    [receipt] = final["action_receipts"]
    assert receipt["succeeded"]
    async with asyncio.timeout(3):
        while not (ticket := await _status(client, ref)):
            await asyncio.sleep(0.005)
    scope = service.profile_lease.scope
    assert ticket == {
        "request_id": _scheduled(peer, message), "session_id": ref["session_id"],
        "run_id": run_id, "profile_id": scope.profile_id, "generation": scope.generation,
        "pid": os.getpid(),
    }
    expected = {key: ticket[key] for key in ("pid", "profile_id", "generation")}
    assert await client.call(_IDENTITY) == expected
    return ticket


async def test_completion_notification_cannot_invalidate_its_own_restart(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    message, run_id, card = await _propose(client, peer, ref)
    await interact(client, ref, "notifications.configure", {
        "revision": 0, "enabled": True, "silenced": False,
    })
    assert await decide(client, ref, card) == {"accepted": True}
    assert (await settle(client, ref, run_id))["status"] == "completed"
    async with asyncio.timeout(3):
        while not (ticket := await _status(client, ref)):
            await asyncio.sleep(0.005)
    assert ticket["request_id"] == _scheduled(peer, message)
    snapshot = await client.call("product.snapshot", {**ref, "run_id": run_id})
    # The native monitor automatically claims queued notifications. This is
    # a write, so even delivering this turn's own alert would stale the ticket.
    for row in snapshot["interactions"]:
        if row["kind"] == "notification" and row["status"] == "queued":
            await interact(client, ref, "notification.claim", {
                "id": row["id"], "revision": row["revision"],
            }, run_id=run_id)
    assert await _status(client, ref) == ticket
    assert await client.call(_DISMISS, ticket) == {"dismissed": True}
    ordinary = await client.call("runs.start", {**ref, "message": "Aviso normal"})
    assert (await settle(client, ref, ordinary["run_id"]))["status"] == "completed"
    control = await client.call("product.snapshot", {**ref, "run_id": ordinary["run_id"]})
    assert any(row["kind"] == "notification" and row["status"] == "queued"
               for row in control["interactions"])
    assert service.service_restart.pending is None


async def test_identity_is_owner_only_and_does_not_advance_generation(product_connection):
    service, client, _, _, _, clients = product_connection
    reader = await admit(client, service, clients, scope="read")
    with pytest.raises(RpcError) as denied:
        await reader.call(_IDENTITY)
    assert denied.value.code == -32003
    scope = service.profile_lease.scope
    for _ in range(2):
        assert await client.call(_IDENTITY) == {
            "pid": os.getpid(), "profile_id": scope.profile_id, "generation": scope.generation,
        }
    assert service.profile_lease.scope == scope
    with pytest.raises(RpcError):
        await client.call(_IDENTITY, {"pid": os.getpid()})


async def test_temporary_chat_cannot_use_a_durable_generation(product_connection):
    _, client, peer, *_ = product_connection
    origin = await new_session(client)
    generation = await _generation(client, peer, origin)
    assert re.fullmatch(r"[a-f0-9]{32}", generation)
    transient = await new_session(client, temporary=True)
    message = "Intento temporal"
    peer.scoped_calls[message] = [("gateway", {
        "action": "restart_service", "expected_generation": generation,
    })]
    run = await client.call("runs.start", {**transient, "message": message})
    # A runtime can reject the request at tool selection or at dispatch. Even
    # granting an ordinary operation card cannot turn it into a durable request.
    async with asyncio.timeout(5):
        while True:
            params = {**transient, "run_id": run["run_id"]}
            cards = (await client.call("approvals.list", params))["approvals"]
            if cards:
                assert await decide(client, transient, cards[0]) == {"accepted": True}
                break
            final = (await client.call("runs.get", params))["run"]
            if final["status"] in {"completed", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.005)
    final = await settle(client, transient, run["run_id"])
    assert not any(row["succeeded"] for row in final["action_receipts"])
    assert await _status(client, origin) is None
    assert not peer.closed


async def test_existing_temporary_chat_blocks_claim_even_if_native_list_is_stale(
    product_connection,
):
    service, client, peer, *_ = product_connection
    await new_session(client, temporary=True)
    ref = await new_session(client)
    ticket = await _ready(service, client, peer, ref)
    with pytest.raises(RpcError, match="profile_not_quiescent"):
        await client.call(_CLAIM, ticket)
    assert not service.profile_gate.draining_for_restart
    assert await client.call(_DISMISS, ticket) == {"dismissed": True}


async def test_other_chat_live_portal_blocks_restart_and_closing_stales_ticket(product_connection):
    service, client, peer, *_ = product_connection
    origin = await new_session(client)
    other = await new_session(client)
    async with portals.upstream(portals.response()) as (port, requests):
        link = await portals.opened(client, other, port)
        ticket = await _ready(service, client, peer, origin)
        assert await _status(client, other) is None
        with pytest.raises(RpcError, match="profile_not_quiescent"):
            await client.call(_CLAIM, ticket)
        assert not service.profile_gate.draining_for_restart
        assert await _status(client, origin) == ticket
        assert (await client.call("portal.list", other))["portals"] == [link]
        assert not (await client.call("portal.list", origin))["portals"]

        close = await portals.review(client, other, {
            "action": "close", "portal_id": link["portal_id"],
        })
        assert (await portals.decide(client, other, close))["closed"]
        assert not requests and not service.portals.blockers
        assert service.profile_lease.scope.generation != ticket["generation"]
        assert await _status(client, origin) is None
        with pytest.raises(RpcError):
            await client.call(_CLAIM, ticket)
        assert not service.profile_gate.draining_for_restart


@pytest.mark.parametrize("action", ["deny", "cancel", "stale"])
async def test_only_a_fresh_approved_generation_can_schedule(product_connection, action):
    _, client, peer, *_ = product_connection
    ref = await new_session(client)
    _, run, card = await _propose(client, peer, ref, stale=action == "stale")
    assert await _status(client, ref) is None
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"]}
    for mode in ("session", "always"):
        with pytest.raises(RpcError, match="aprobación nueva"):
            await client.call("approvals.decide", {**decision, "allow": True, "remember": mode})
    if action == "cancel":
        assert (await client.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
    else:
        assert (await client.call("approvals.decide", {
            **decision, "allow": action == "stale",
        }))["accepted"]
    final = await settle(client, ref, run)
    if action == "stale":
        [receipt] = final["action_receipts"]
        assert not receipt["succeeded"]
    else:
        assert final["action_receipts"] == []
    assert await _status(client, ref) is None
    assert not peer.closed


@pytest.mark.parametrize("cancel", [True, False])
async def test_model_receipt_does_not_offer_restart_before_turn_settles(product_connection, cancel):
    _, client, peer, *_ = product_connection
    ref = await new_session(client)
    original = peer.chat

    async def pause_after_tool(message, **kwargs):
        answer = await original(message, **kwargs)
        if message.startswith("Reinicio sintético"):
            peer.hold_entered.set()
            await peer.hold_release.wait()
        return answer

    peer.chat = pause_after_tool
    message, run_id, card = await _propose(client, peer, ref)
    assert await decide(client, ref, card) == {"accepted": True}
    try:
        await asyncio.wait_for(peer.hold_entered.wait(), 5)
        request_id = _scheduled(peer, message)
        assert await _status(client, ref) is None
        if cancel:
            assert (await client.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
    finally:
        peer.hold_release.set()
    final = await settle(client, ref, run_id)
    assert final["status"] == ("cancelled" if cancel else "completed")
    if cancel:
        assert await _status(client, ref) is None
    else:
        ticket = await _status(client, ref)
        assert ticket["request_id"] == request_id and ticket["run_id"] == run_id
        assert await client.call(_DISMISS, ticket) == {"dismissed": True}
        assert await _status(client, ref) is None
        with pytest.raises(RpcError):
            await client.call(_CLAIM, ticket)
    assert (await client.call("service.status"))["ready"] and not peer.closed


async def test_foreign_clients_sibling_and_modified_ticket_cannot_claim(product_connection):
    service, client, peer, _, _, clients = product_connection
    foreign = await admit(client, service, clients, scope="owner")
    reader = await admit(client, service, clients, scope="read")
    ref, sibling = await new_session(client), await new_session(client)
    ticket = await _ready(service, client, peer, ref)
    assert await _status(client, sibling) is None
    with pytest.raises(RpcError):
        await _status(reader, ref)
    try:
        assert await _status(foreign, ref) is None
    except RpcError as error:
        assert error.code in {-32003, -32041}
    for rpc in (_CLAIM, _DISMISS):
        for other in (reader, foreign):
            with pytest.raises(RpcError):
                await other.call(rpc, ticket)
        for fields in (
            {"generation": ticket["generation"] + 1}, {"generation": True},
            {"request_id": uuid4().hex}, {"session_id": sibling["session_id"]},
            {"run_id": uuid4().hex}, {"profile_id": uuid4().hex},
            {"pid": ticket["pid"] + 1}, {"extra": "rechazar"},
        ):
            with pytest.raises(RpcError):
                await client.call(rpc, {**ticket, **fields})
        assert await _status(client, ref) == ticket
    assert await client.call(_DISMISS, ticket) == {"dismissed": True}


@pytest.mark.parametrize("reason", ["expiry", "generation"])
async def test_stale_request_cannot_be_claimed_or_reissued(product_connection, reason):
    service, client, peer, *_ = product_connection
    ref = await new_session(client)
    now = service.service_restart.clock()
    service.service_restart.clock = lambda: now
    ticket = await _ready(service, client, peer, ref)
    if reason == "expiry":
        now += 299
        assert await _status(client, ref) == ticket
        now += 2
    else:
        await new_session(client)
        assert service.profile_lease.scope.generation != ticket["generation"]
    with pytest.raises(RpcError):
        await client.call(_CLAIM, ticket)
    assert await _status(client, ref) is None
    assert (await client.call("service.status"))["ready"]


async def test_claim_requires_idle_and_drains_once_until_timeout(product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    ref = await new_session(client)
    ticket = await _ready(service, client, peer, ref)
    # No generation change: a reader is active, then releases its admission.
    with service.profile_gate.admit("synthetic.active_reader"):
        with pytest.raises(RpcError):
            await client.call(_CLAIM, ticket)
    assert await _status(client, ref) == ticket
    assert await client.call(_CLAIM, ticket) == {"request": ticket, "draining": True}
    assert not peer.closed and not service._closing
    for name, params in [
        ("service.status", {}), ("sessions.create", {"title": "Bloqueada"}),
        ("runs.start", {**ref, "message": "No despachar"}), (_CLAIM, ticket),
    ]:
        with pytest.raises(RpcError):
            await client.call(name, params)
    assert not any(call["message"] == "No despachar" for call in peer.calls)
    assert (await client.call("automation.status"))["active"] == 0
    assert "operations" in await client.call("maintenance.status")
    with pytest.raises(HostProfileError):
        with service.profile_gate.exclusive():
            pytest.fail("an active drain must also exclude maintenance cuts")
    monkeypatch.setattr(service.profile_gate, "_restart_until", 0.0)
    assert (await client.call("service.status"))["ready"]
    assert await _status(client, ref) is None
    with pytest.raises(RpcError):
        await client.call(_CLAIM, ticket)
    await new_session(client)
    assert not peer.closed


@pytest.mark.parametrize("fields", [
    {"expected_profile_device": "123"},
    {"expected_profile_inode": "123"},
    {"expected_profile_device": "1", "expected_profile_inode": "-2"},
    {"expected_profile_device": "1", "expected_profile_inode": "1" * 21},
])
async def test_invalid_restart_identity_never_creates_profile(tmp_path, fields, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("invalid restart identity must not reach the provider")

    monkeypatch.setattr(module, "CodexClient", forbidden)
    with pytest.raises(HostProfileError):
        await module._serve(arguments(tmp_path, **fields))
    assert not (tmp_path / "absent").exists()


async def test_restart_does_not_touch_different_profile_at_same_path(tmp_path, monkeypatch):
    path = tmp_path / "absent"
    path.mkdir(mode=0o700)
    identity = path.stat()
    path.rename(tmp_path / "saved")
    path.mkdir(mode=0o700)

    def forbidden(*args, **kwargs):
        pytest.fail("a replaced profile must not reach the provider")

    monkeypatch.setattr(module, "CodexClient", forbidden)
    with pytest.raises(HostProfileError):
        await module._serve(arguments(tmp_path, expected_profile_device=str(identity.st_dev),
                                      expected_profile_inode=str(identity.st_ino)))
    assert not list(path.iterdir()) and not list((tmp_path / "saved").iterdir())


async def test_matching_physical_profile_reaches_provider_admission(tmp_path, monkeypatch):
    args = arguments(tmp_path)
    lease = module.ProfileLease.acquire(args.state)
    identity = lease.identity
    lease.close()

    def stop_at_provider(*args, **kwargs):
        raise RuntimeError("synthetic-admission-complete")

    monkeypatch.setattr(module, "CodexClient", stop_at_provider)
    with pytest.raises(RuntimeError, match="synthetic-admission-complete"):
        await module._serve(arguments(tmp_path, expected_profile_device=str(identity.device),
                                      expected_profile_inode=str(identity.inode)))
    # Constructor failure releases the old lock without starting a process.
    module.ProfileLease.acquire(args.state, create=False).close()
