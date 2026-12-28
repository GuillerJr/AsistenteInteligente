"""A-10. Signed IPC and real workspace effects with synthetic proposals and decisions."""

import asyncio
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


async def test_signed_revoke_after_grant_stops_dispatch_and_retry_needs_fresh_review(
        management, monkeypatch):
    service, owner, peer, _ = management
    await owner.call("product.initialize")
    ref = await session(owner)
    path = service._workspace_path / "a10-revocable.txt"
    peer.plans["escribe"] = [("workspace_write", {"path": path.name, "text": "A10"})]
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
        key = (await owner.call("runs.start", {**ref, "message": "escribe"}))["run_id"]
        card = await pending(owner, ref, key)
        try:
            assert (await owner.call("approvals.decide", decision(ref, card)))["accepted"]
            await asyncio.wait_for(issued.wait(), 5)
            assert await owner.call("approvals.revoke", ref) == {"revoked": True, "count": 1}
        finally:
            release.set()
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
