"""Signed chat-to-maintenance handoff with private, non-executable test releases."""

import asyncio
import hashlib
import json
import re
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import pytest
from test_local_release_update import install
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
from test_release_maintenance import (
    _release_card,
    _release_decide,
    _release_read,
    _release_status,
    _ticket,
    source,
    verification,
)
from test_setup_assistant import admit

from jarvis_core.protocol import RpcError
from jarvis_core.recovery import canonical

_STATUS = "gateway.update.proposal.status"
_DISMISS = "gateway.update.proposal.dismiss"
_REVIEW = "gateway.update.proposal.review"
_UPDATE = "update_local"
_ROLLBACK = "rollback_local"
_PATHS = {
    _UPDATE: "maintenance.local_update_generation",
    _ROLLBACK: "maintenance.local_rollback_generation",
}


async def _status(client, ref):
    return (await client.call(_STATUS, {"session_id": ref["session_id"]}))["proposal"]


async def _generation(client, peer, ref, action):
    message = f"Consultar versión {uuid4().hex}"
    peer.scoped_calls[message] = [
        ("gateway_config", {"action": "config.get", "path": _PATHS[action]}),
    ]
    run = await client.call("runs.start", {**ref, "message": message})
    assert (await settle(client, ref, run["run_id"]))["status"] == "completed"
    return model_tool_output(peer.scoped_outputs[message][0])["value"]


async def _ask(client, peer, ref, action, *, generation_for=None):
    generation = await _generation(client, peer, ref, generation_for or action)
    assert re.fullmatch(r"[a-f0-9]{32}", generation)
    args = {"action": action, "expected_generation": generation}
    message = f"Proponer versión {uuid4().hex}"
    peer.scoped_calls[message] = [("gateway", args)]
    run = await client.call("runs.start", {**ref, "message": message})
    card = await pending_approval(client, ref, run["run_id"])
    assert card["tool_name"] == "gateway" and card["arguments"] == args
    assert card["requires_fresh_approval"] is True
    return message, run["run_id"], card


async def _ready(connection, ref, action):
    service, client, peer, *_ = connection
    message, run_id, card = await _ask(client, peer, ref, action)
    assert await _status(client, ref) is None
    assert await decide(client, ref, card) == {"accepted": True}
    final = await settle(client, ref, run_id)
    assert final["status"] == "completed" and final["cleanup_confirmed"]
    [receipt] = final["action_receipts"]
    result = model_tool_output(peer.scoped_outputs[message][0])
    assert receipt["succeeded"] and receipt["verified"]
    assert json.loads(receipt["output"]) == result
    assert re.fullmatch(r"[a-f0-9]{32}", result["request_id"])
    assert result == {
        "request_id": result["request_id"], "action": action, "proposed": True,
        "applied": False, "owner_review_required": True, "expires_in_seconds": 300,
    }
    async with asyncio.timeout(3):
        while not (ticket := await _status(client, ref)):
            await asyncio.sleep(0.005)
    scope = service.profile_lease.scope
    assert ticket == {
        "request_id": result["request_id"], "action": action,
        "session_id": ref["session_id"], "run_id": run_id,
        "profile_id": scope.profile_id, "generation": scope.generation,
    }
    assert await client.call("gateway.service_restart.status", {
        "session_id": ref["session_id"],
    }) == {"request": None}
    return ticket


async def _assert_private_operation(other, operation):
    key = {"operation_id": operation["operation_id"]}
    operations = (await other.call("maintenance.status"))["operations"]
    assert operation["operation_id"] not in {item["operation_id"] for item in operations}
    for method in ("maintenance.status", "maintenance.cancel", "maintenance.cleanup"):
        with pytest.raises(RpcError):
            await other.call(method, key)


@pytest.fixture
def synthetic_installation(tmp_path):
    # Installed releases seal their directories to 0500. TemporaryDirectory
    # restores access during cleanup, even if an assertion interrupted the test.
    with tempfile.TemporaryDirectory(prefix="install-", dir=tmp_path) as directory:
        yield Path(directory).resolve()


@pytest.mark.parametrize("action", [_UPDATE, _ROLLBACK])
@pytest.mark.parametrize("allow", [False, True])
async def test_owner_selects_verified_copy_and_decides_exact_local_effect(
    product_connection, synthetic_installation, action, allow,
):
    service, client, peer, root, _, clients = product_connection
    await initialize(client)
    ref = await new_session(client)
    other = await admit(client, service, clients, scope="owner")
    target = synthetic_installation
    install(source(root, "v1"), target)
    install(source(root, "v2"), target)
    current = (target / "CURRENT").read_bytes()
    proposal = await _ready(product_connection, ref, action)
    calls = len(peer.calls)
    assert (target / "CURRENT").read_bytes() == current
    assert not (root / "recovery-copy").exists()
    assert not (await client.call("maintenance.pending"))["pending"]

    # The owner chooses both directories and verifies a copy *after* the chat
    # has settled. No part of that selection is sent back to the provider.
    identity = await verification(service.maintenance_coordinator, root)
    args = {"proposal": proposal, "install_root": str(target), "verification_id": identity}
    if action == _UPDATE:
        args["artifact_path"] = str(source(root, "v3"))
        desired, kind, apply = "v3", "release.review", "gateway.update.apply"
    else:
        desired, kind, apply = "v1", "release.rollback.review", "maintenance.release.rollback.apply"
    assert await _status(client, ref) == proposal
    job = await client.call(_REVIEW, args)
    assert job["kind"] == kind
    checked = await _release_status(client, job)
    assert checked["phase"] == "complete", checked
    await _assert_private_operation(other, job)
    review = checked["result"]["review"]
    metadata = review["metadata"]
    assert metadata["proposal"] == proposal
    assert metadata["source_profile_and_recovery_copy_match"] and not metadata["provider_used"]
    assert metadata["recovery_copy"]["path"] == str(root / "recovery-copy")
    assert metadata["version_key"] == desired and metadata["previous_key"] == "v2"
    assert hashlib.sha256(canonical(metadata)).hexdigest() == review["review_digest"]
    assert await _status(client, ref) is None
    with pytest.raises(RpcError):
        await client.call(_REVIEW, args)
    with pytest.raises(RpcError):
        await client.call(apply, proposal)
    with pytest.raises(RpcError):
        await other.call(apply, _ticket(review))
    assert not (await client.call("maintenance.pending"))["pending"]
    # Sending the review after 90 seconds must not start a fresh two-minute
    # clock. The remaining window still allows either owner decision.
    coordinator = service.maintenance_coordinator
    clock = coordinator.clock
    coordinator.clock = lambda: clock() + 90
    operation, decision = await _release_card(client, apply, review)
    [pending] = (await client.call("maintenance.pending"))["pending"]
    assert pending["approval_id"] == decision["approval_id"]
    assert 0 < int(pending["expires_at_ns"]) - time.time_ns() <= 30_000_000_000
    await _assert_private_operation(other, operation)
    assert not (await other.call("maintenance.pending"))["pending"]
    try:
        assert await other.call("maintenance.decide", {**decision, "allow": True}) == {
            "accepted": False,
        }
    except RpcError as denied:
        assert denied.code == -32003
    assert (target / "CURRENT").read_bytes() == current
    done = await _release_decide(client, operation, decision, allow=allow)
    assert len(peer.calls) == calls
    assert done["receipt_durable"]
    if allow:
        assert done["phase"] == "complete", done
        assert done["receipt"]["effect_status"] == "current_selected"
        assert done["receipt"]["target_name"] == desired
        assert not done["result"]["release"]["launch_performed"]
        assert json.loads((target / "CURRENT").read_bytes())["release_key"] == desired
    else:
        assert done["phase"] == "denied"
        assert (target / "CURRENT").read_bytes() == current
        assert not (target / "releases" / "v3").exists()
    repeated = await client.call(apply, _ticket(review))
    assert repeated["operation_id"] == operation["operation_id"]
    with pytest.raises(RpcError):
        await other.call(apply, _ticket(review))
    assert not (await client.call("maintenance.pending"))["pending"]


@pytest.mark.parametrize("action", [_UPDATE, _ROLLBACK])
async def test_owner_card_expires_with_review_without_publication_or_replay(
    product_connection, synthetic_installation, action,
):
    service, client, _, root, *_ = product_connection
    target = synthetic_installation
    install(source(root, "v1"), target)
    install(source(root, "v2"), target)
    current = (target / "CURRENT").read_bytes()
    ref = await new_session(client)
    proposal = await _ready(product_connection, ref, action)
    coordinator = service.maintenance_coordinator
    selection = {"proposal": proposal, "install_root": str(target),
                 "verification_id": await verification(coordinator, root)}
    if action == _UPDATE:
        selection["artifact_path"] = str(source(root, "v3"))
        kind, apply = "release.review", "gateway.update.apply"
    else:
        kind, apply = "release.rollback.review", "maintenance.release.rollback.apply"

    # Freeze the review clock so RPC latency cannot expire the review before
    # submission. The approval authority counts the remaining 50 ms itself.
    now = coordinator.clock()
    coordinator.clock = lambda: now
    result = await _release_read(client, _REVIEW, selection, kind)
    ticket = _ticket(result["review"])
    now += 119.95
    operation = await client.call(apply, ticket)
    assert operation["phase"] == "awaiting_owner"
    done = await _release_status(client, operation)
    assert done["phase"] == "failed" and done["error_code"] == "maintenance_review_expired"
    assert done["receipt_durable"] and done["receipt"] is None
    assert (await client.call(apply, ticket))["operation_id"] == operation["operation_id"]
    assert not (await client.call("maintenance.pending"))["pending"]
    assert await _status(client, ref) is None
    assert (target / "CURRENT").read_bytes() == current
    assert not (target / "releases" / "v3").exists()


@pytest.mark.parametrize("reason", ["deny", "cancel", "other_action"])
async def test_proposal_requires_fresh_consent_for_its_own_action(product_connection, reason):
    _, client, peer, *_ = product_connection
    ref = await new_session(client)
    expected = _ROLLBACK if reason == "other_action" else _UPDATE
    _, run, card = await _ask(client, peer, ref, _UPDATE, generation_for=expected)
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"]}
    for mode in ("always", "session"):
        with pytest.raises(RpcError, match="aprobación nueva"):
            await client.call("approvals.decide", {**decision, "allow": True, "remember": mode})
    if reason == "cancel":
        assert (await client.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
    else:
        assert (await client.call("approvals.decide", {
            **decision, "allow": reason == "other_action",
        }))["accepted"]
    final = await settle(client, ref, run)
    assert not any(item["succeeded"] for item in final["action_receipts"])
    assert await _status(client, ref) is None


async def test_unsettled_proposal_is_never_reviewable_after_cancellation(product_connection):
    _, client, peer, *_ = product_connection
    ref = await new_session(client)
    original = peer.chat

    async def pause_after_proposal(message, **kwargs):
        answer = await original(message, **kwargs)
        if message.startswith("Proponer versión"):
            peer.hold_entered.set()
            await peer.hold_release.wait()
        return answer

    peer.chat = pause_after_proposal
    message, run, card = await _ask(client, peer, ref, _ROLLBACK)
    assert await decide(client, ref, card) == {"accepted": True}
    try:
        await asyncio.wait_for(peer.hold_entered.wait(), 5)
        assert model_tool_output(peer.scoped_outputs[message][0])["proposed"]
        assert await _status(client, ref) is None
        assert (await client.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
    finally:
        peer.hold_release.set()
    assert (await settle(client, ref, run))["status"] == "cancelled"
    assert await _status(client, ref) is None


async def test_proposal_is_private_to_owner_chat_turn_and_action(product_connection):
    service, client, _, root, _, clients = product_connection
    reader = await admit(client, service, clients, scope="read")
    other = await admit(client, service, clients, scope="owner")
    ref, sibling = await new_session(client), await new_session(client)
    proposal = await _ready(product_connection, ref, _UPDATE)
    target = root / "install"
    target.mkdir(mode=0o700)
    selection = {
        "artifact_path": str(source(root, "v1")), "install_root": str(target),
        "verification_id": await verification(service.maintenance_coordinator, root),
    }
    assert await _status(client, sibling) is None
    with pytest.raises(RpcError) as denied:
        await _status(reader, ref)
    assert denied.value.code == -32003
    assert await _status(other, ref) is None
    for connection in (reader, other):
        with pytest.raises(RpcError):
            await connection.call(_DISMISS, proposal)
        with pytest.raises(RpcError):
            await connection.call(_REVIEW, {**selection, "proposal": proposal})
    for changed in (
        {"request_id": uuid4().hex}, {"profile_id": uuid4().hex}, {"run_id": uuid4().hex},
        {"session_id": sibling["session_id"]}, {"action": _ROLLBACK},
        {"generation": True}, {"generation": proposal["generation"] + 1}, {"extra": True},
    ):
        forged = {**proposal, **changed}
        with pytest.raises(RpcError):
            await client.call(_DISMISS, forged)
        with pytest.raises(RpcError):
            await client.call(_REVIEW, {**selection, "proposal": forged})
    with pytest.raises(RpcError):
        await client.call("gateway.update.review", {**selection, "proposal": proposal})
    for change in ({"verification_id": uuid4().hex}, {"artifact_path": "../otro"}, {"url": ""}):
        with pytest.raises(RpcError):
            await client.call(_REVIEW, {**selection, **change, "proposal": proposal})
    assert await _status(client, ref) == proposal
    assert await client.call(_DISMISS, proposal) == {"dismissed": True}
    assert await _status(client, ref) is None
    with pytest.raises(RpcError):
        await client.call(_DISMISS, proposal)
    with pytest.raises(RpcError):
        await client.call(_REVIEW, {**selection, "proposal": proposal})
    assert not list(target.iterdir())


@pytest.mark.parametrize("reason", ["expiry", "generation", "new_turn"])
async def test_proposal_expires_and_cannot_be_reused(product_connection, reason):
    service, client, *_ = product_connection
    ref = await new_session(client)
    now = service.service_restart.clock()
    service.service_restart.clock = lambda: now
    ticket = await _ready(product_connection, ref, _ROLLBACK)
    if reason == "expiry":
        now += 299
        assert await _status(client, ref) == ticket
        now += 1
    elif reason == "generation":
        await new_session(client)
    else:
        run = await client.call("runs.start", {**ref, "message": "Otro turno"})
        await settle(client, ref, run["run_id"])
    assert await _status(client, ref) is None
    with pytest.raises(RpcError) as stale:
        await client.call(_DISMISS, ticket)
    assert stale.value.code == -32042


async def test_previous_copy_cannot_cover_turn_and_failed_review_is_not_replayed(
    product_connection,
):
    service, client, _, root, *_ = product_connection
    ref = await new_session(client)
    target = root / "install"
    target.mkdir(mode=0o700)
    identity = await verification(service.maintenance_coordinator, root)
    ticket = await _ready(product_connection, ref, _UPDATE)
    args = {"proposal": ticket, "verification_id": identity,
            "install_root": str(target), "artifact_path": str(source(root, "v1"))}
    assert await _release_read(
        client, _REVIEW, args, "release.review",
        error="release_recovery_copy_does_not_match_current_profile",
    ) is None
    with pytest.raises(RpcError):
        await client.call(_REVIEW, args)
    assert await _status(client, ref) is None
    assert not list(target.iterdir())
    assert not (await client.call("maintenance.pending"))["pending"]


async def test_proposed_turn_does_not_queue_a_self_invalidating_alert(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    _, run, card = await _ask(client, peer, ref, _UPDATE)
    await interact(client, ref, "notifications.configure", {
        "revision": 0, "enabled": True, "silenced": False,
    })
    assert await decide(client, ref, card) == {"accepted": True}
    assert (await settle(client, ref, run))["status"] == "completed"
    snapshot = await client.call("product.snapshot", {**ref, "run_id": run})
    assert not any(row["kind"] == "notification" for row in snapshot["interactions"])
    assert (await _status(client, ref))["run_id"] == run
