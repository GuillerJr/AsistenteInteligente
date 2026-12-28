"""A-10. Signed IPC and real workspace effects with synthetic proposals and decisions."""

import asyncio
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import pytest
from test_service_management import management as management
from test_service_management import pending, session, settled, synthetic_decision

from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.runtime import ApprovalRequest
from jarvis_core.tools import canonical_arguments, operation_digest


def test_native_approval_identity_vector():
    # Same bytes as CapabilityModelsTests, independent of Foundation's JSON number types.
    arguments = {"path": "qa/nota.txt", "text": "Prueba ñ 9007199254740993"}
    operation = ApprovalRequest("b" * 32, "a" * 32, "e" * 32, "workspace_write",
                                canonical_arguments(arguments), "")
    assert operation_digest(operation) == (
        "8dfc7152c55f8f6776fc7f5d61d33904cdd2bc22e639ddbf7c75575c67111c3c")


def decision(ref, card):
    return {**ref, "allow": True, **{key: card[key] for key in (
        "approval_id", "run_id", "operation_id", "digest")}}


async def test_signed_decision_rejects_rewritten_arguments_and_only_one_connection_wins(management):
    service, owner, peer, _ = management
    await owner.call("product.initialize")
    ref, other = await session(owner), await session(owner)
    path = service._workspace_path / "a10.txt"
    args = {"path": path.name, "text": "Aprobación única"}
    peer.plans["escribe"] = [("workspace_write", args)]
    key = (await owner.call("runs.start", {**ref, "message": "escribe"}))["run_id"]
    card = await pending(owner, ref, key)
    params = decision(ref, card)
    operation = ApprovalRequest(key, ref["session_id"], card["operation_id"], "workspace_write",
                                canonical_arguments(args), card["digest"])
    assert operation_digest(operation) == card["digest"]
    for change in ({"text": "otra versión"}, {"path": "otro.txt"}):
        modified = {**args, **change}
        altered = replace(operation, arguments_json=canonical_arguments(modified))
        for extra in ({"arguments": modified}, {"arguments_json": altered.arguments_json}):
            with pytest.raises(RpcError) as rejected:
                await owner.call("approvals.decide", {**params, **extra})
            assert rejected.value.code == -32602
        assert not (await owner.call("approvals.decide", {
            **params, "digest": operation_digest(altered)}))["accepted"]
    for change in (other, {"operation_id": uuid4().hex}, {"run_id": uuid4().hex}):
        assert not (await owner.call("approvals.decide", {**params, **change}))["accepted"]
    for missing in ("run_id", "operation_id"):
        with pytest.raises(RpcError) as incomplete:
            await owner.call("approvals.decide", {k: v for k, v in params.items() if k != missing})
        assert incomplete.value.code == -32602
    assert await pending(owner, ref, key) == card
    assert not path.exists() and not (path.parent / "otro.txt").exists()
    async with LocalRpcClient(service.directory, identity=owner.identity) as second:
        results = await asyncio.gather(*(client.call("approvals.decide", params)
                                         for client in (owner, second)))
    assert sorted(row["accepted"] for row in results) == [False, True]
    run = await settled(owner, ref, key)
    effect, = run["action_receipts"]
    assert effect["operation_id"] == card["operation_id"]
    assert effect["tool_name"] == card["tool_name"] and effect["verified"]
    assert path.read_bytes() == args["text"].encode() and not (path.parent / "otro.txt").exists()
    assert not (await synthetic_decision(owner, ref, card))["accepted"]
    events = (await owner.call("events.poll", {**ref, "run_id": key}))["events"]
    audit, = [row["payload"] for row in events if row["kind"] == "approval.decision_requested"]
    assert audit["operation_id"] == effect["operation_id"] and audit["digest"] == card["digest"]


@contextmanager
def held_grant(service, monkeypatch):
    """Stop between the real authority's decision and the runtime's first use."""
    issued, release = asyncio.Event(), asyncio.Event()
    request = service.authority.request

    async def pause_after_issue(*args, **kwargs):
        grant = await request(*args, **kwargs)
        if grant is not None:
            issued.set()
            await release.wait()
        return grant

    with monkeypatch.context() as patch:
        patch.setattr(service.authority, "request", pause_after_issue)
        try:
            yield issued
        finally:
            release.set()


async def test_signed_revoke_after_grant_stops_dispatch_and_retry_needs_fresh_review(
        management, monkeypatch):
    service, owner, peer, _ = management
    await owner.call("product.initialize")
    ref = await session(owner)
    path = service._workspace_path / "a10-revocable.txt"
    peer.plans["escribe"] = [("workspace_write", {"path": path.name, "text": "A10"})]
    with held_grant(service, monkeypatch) as issued:
        key = (await owner.call("runs.start", {**ref, "message": "escribe"}))["run_id"]
        card = await pending(owner, ref, key)
        assert (await owner.call("approvals.decide", decision(ref, card)))["accepted"]
        await asyncio.wait_for(issued.wait(), 5)
        assert await owner.call("approvals.revoke", ref) == {"revoked": True, "count": 1}
    stopped = await settled(owner, ref, key)
    assert stopped["status"] == "failed" and stopped["error"] == "approval_invalidated"
    assert not stopped["action_receipts"] and not path.exists()
    retry = (await owner.call("runs.start", {**ref, "message": "escribe"}))["run_id"]
    fresh = await pending(owner, ref, retry)
    assert fresh["arguments_json"] == card["arguments_json"]
    assert all(fresh[k] != card[k] for k in ("approval_id", "operation_id", "run_id", "digest"))
    assert not (await synthetic_decision(owner, ref, card))["accepted"]
    mixed = {**fresh, "digest": card["digest"]}
    assert not (await synthetic_decision(owner, ref, mixed))["accepted"]
    assert not path.exists()
    assert (await owner.call("approvals.decide", decision(ref, fresh)))["accepted"]
    effect, = (await settled(owner, ref, retry))["action_receipts"]
    assert effect["operation_id"] == fresh["operation_id"] and effect["verified"]
    assert path.read_bytes() == b"A10"


async def remember_write(management, mode):
    service, owner, peer, _ = management
    await owner.call("product.initialize")
    ref = await session(owner)
    path = service._workspace_path / "a10-recordada.txt"
    peer.plans["guardar"] = [("workspace_write", {"path": path.name, "text": "A10"})]
    key = (await owner.call("runs.start", {**ref, "message": "guardar"}))["run_id"]
    card = await pending(owner, ref, key)
    assert not card["requires_fresh_approval"]
    assert (await owner.call("approvals.decide", {
        **decision(ref, card), "remember": mode}))["accepted"]
    effect, = (await settled(owner, ref, key))["action_receipts"]
    assert effect["verified"] and path.read_bytes() == b"A10"
    path.unlink()  # Recreate the exact precondition for this synthetic write.
    snapshot = await owner.call("automation.permissions.list")
    rule, = snapshot["volatile_rules" if mode == "session" else "rules"]
    return ref, path, snapshot, {"id": rule["id"], "expected_revision": snapshot["revision"]}


async def test_stale_revoke_cannot_cancel_a_card_or_another_chat(management):
    _, owner, peer, _ = management
    ref, path, snapshot, revoke = await remember_write(management, "session")
    other = await session(owner)
    # A different argument needs a new review despite the remembered rule.
    peer.plans["otra"] = [("workspace_write", {"path": path.name, "text": "CAMBIO"})]
    key = (await owner.call("runs.start", {**ref, "message": "otra"}))["run_id"]
    card = await pending(owner, ref, key)
    revision = snapshot["session_revision"]
    for change in ({}, {"expected_session_revision": True},
                   {"expected_session_revision": revision - 1},
                   {"expected_session_revision": revision, "expected_revision": 0}):
        with pytest.raises(RpcError) as stale:
            await owner.call("automation.permissions.revoke", {**revoke, **change})
        assert stale.value.code == -32602
        assert await owner.call("automation.permissions.list") == snapshot
        assert (await owner.call("approvals.list", ref))["approvals"] == [card]
        assert not path.exists()

    # A valid revocation only stops the conversation to which the rule belongs.
    other_key = (await owner.call("runs.start", {**other, "message": "guardar"}))["run_id"]
    other_card = await pending(owner, other, other_key)
    params = {**revoke, "expected_session_revision": revision}
    assert (await owner.call("automation.permissions.revoke", params))["revoked"]
    assert (await settled(owner, ref, key))["status"] == "cancelled"
    assert not (await synthetic_decision(owner, ref, card))["accepted"]
    with pytest.raises(RpcError):
        await owner.call("automation.permissions.revoke", params)
    assert not path.exists()
    assert (await owner.call("approvals.decide", decision(other, other_card)))["accepted"]
    winner, = (await settled(owner, other, other_key))["action_receipts"]
    assert winner["operation_id"] == other_card["operation_id"] and path.read_bytes() == b"A10"


@pytest.mark.parametrize("mode", ["session", "always"])
async def test_revoke_remembered_permission_stops_issued_grant_and_next_use(
        management, monkeypatch, mode):
    service, owner, _, _ = management
    ref, path, snapshot, revoke = await remember_write(management, mode)
    with held_grant(service, monkeypatch) as issued:
        key = (await owner.call("runs.start", {**ref, "message": "guardar"}))["run_id"]
        await asyncio.wait_for(issued.wait(), 5)
        events = (await owner.call("events.poll", {**ref, "run_id": key}))["events"]
        remembered, = [x["payload"] for x in events if x["kind"] == "approval.remembered"]
        assert remembered["permission_id"] == revoke["id"] and not path.exists()
        assert (await owner.call("automation.permissions.revoke", {
            **revoke, "expected_session_revision": snapshot["session_revision"]}))["revoked"]
    stopped = await settled(owner, ref, key)
    assert stopped["status"] == "cancelled" and not stopped["action_receipts"]
    after = await owner.call("automation.permissions.list")
    assert not after["rules"] and not after["volatile_rules"]
    assert not path.exists()

    retry = (await owner.call("runs.start", {**ref, "message": "guardar"}))["run_id"]
    fresh = await pending(owner, ref, retry)
    assert fresh["operation_id"] != remembered["operation_id"] and not path.exists()
    assert (await synthetic_decision(owner, ref, fresh, allow=False))["accepted"]
    assert (await settled(owner, ref, retry))["error"] == "approval_denied"
    assert not path.exists()
