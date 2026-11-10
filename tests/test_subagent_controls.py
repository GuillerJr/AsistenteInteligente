"""Signed IPC and synthetic local turns for the subagents model tool."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_agents_wait import _CHILD_ANSWER, _start_held_goal
from test_delegation import job_snapshot
from test_product_service import (
    coordinate,
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.codex import CodexClient
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.state import StateError


def _target(goal, child=None):
    target = {key: goal[key] for key in ("parent_run_id", "goal_id")}
    if child is not None:
        target["child_run_id"] = child["run_id"]
    return target


async def _propose(client, peer, ref, arguments):
    message = "Control sintético " + uuid4().hex
    peer.scoped_calls[message] = [("subagents", arguments)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    return message, run_id


async def _review(client, peer, ref, arguments):
    message, run_id = await _propose(client, peer, ref, arguments)
    approval = await pending_approval(client, ref, run_id)
    assert approval["tool_name"] == "subagents" and approval["arguments"] == arguments
    assert message not in peer.scoped_outputs
    return message, run_id, approval


async def _approved(client, peer, ref, arguments):
    message, run_id, approval = await _review(client, peer, ref, arguments)
    assert (await decide(client, ref, approval))["accepted"]
    result = await settle(client, ref, run_id)
    replies = peer.scoped_outputs.get(message, [])
    if result["error"] == "tool_outcome_unknown":
        assert not replies
        return result, None
    [reply] = replies
    return result, reply


async def _list(client, peer, ref, goal):
    _, reply = await _approved(client, peer, ref, {"action": "list", **_target(goal)})
    return model_tool_output(reply)


async def test_subagent_list_and_zero_wait_expose_only_direct_child_metadata(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [active] = (await job_snapshot(client, ref, goal))["children"]
    listing = await _list(client, peer, ref, goal)
    assert listing["action"] == "list" and listing["permits_replay"] is False
    assert _target(listing) == _target(goal)
    [child] = listing["children"]
    assert child["run_id"] == active["run_id"] and child["status"] == "running"
    _, reply = await _approved(client, peer, ref, {
        "action": "wait", **_target(goal, child), "timeout_seconds": 0,
    })
    observed = model_tool_output(reply)
    assert observed["child"]["run_id"] == child["run_id"]
    assert observed["child"]["status"] == "running" and observed["timed_out"] is False
    assert (await job_snapshot(client, ref, goal))["status"] == "running"

    peer.hold_release.set()
    await settle(client, ref, goal["parent_run_id"])
    snapshot = await job_snapshot(client, ref, goal)
    assert snapshot["children"][0]["answer"] == _CHILD_ANSWER
    settled = await _list(client, peer, ref, goal)
    assert settled["children"][0]["status"] == "completed"
    assert "answer" not in settled["children"][0] and _CHILD_ANSWER not in json.dumps(settled)
    assert [call["message"] for call in peer.calls].count("hold") == 1


async def test_subagent_wait_deadline_keeps_child_active(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [child] = (await job_snapshot(client, ref, goal))["children"]
    _, reply = await _approved(client, peer, ref, {
        "action": "wait", **_target(goal, child), "timeout_seconds": 1,
    })
    observed = model_tool_output(reply)
    assert observed["timed_out"] is True and observed["permits_replay"] is False
    assert observed["child"]["status"] == "running"
    assert (await job_snapshot(client, ref, goal))["status"] == "running"
    peer.hold_release.set()
    assert (await settle(client, ref, goal["parent_run_id"]))["status"] == "completed"


async def test_subagent_stop_requires_exact_fresh_approval_and_never_restarts(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [child] = (await job_snapshot(client, ref, goal))["children"]
    target = {"action": "stop", **_target(goal, child)}
    _, run_id, approval = await _review(client, peer, ref, target)
    request = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    wrong_digest = "0" * 64 if approval["digest"] != "0" * 64 else "1" * 64
    wrong = await client.call("approvals.decide", {
        **request, "digest": wrong_digest, "allow": True,
    })
    assert wrong["accepted"] is False
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**request, "allow": True, "remember": "always"})
    assert (await client.call("approvals.decide", {**request, "allow": False}))["accepted"]
    assert (await settle(client, ref, run_id))["error"] == "approval_denied"
    assert (await job_snapshot(client, ref, goal))["children"][0]["status"] == "running"

    _, stopped = await _approved(client, peer, ref, target)
    receipt = model_tool_output(stopped)
    assert receipt["child_run_id"] == child["run_id"] and receipt["permits_replay"] is False
    assert receipt["status"] == "cancellation_requested"
    await settle(client, ref, goal["parent_run_id"])
    state = await job_snapshot(client, ref, goal)
    assert state["settled"] and state["children"][0]["status"] == "cancelled"
    assert [call["message"] for call in peer.calls].count("hold") == 1


async def test_subagent_stop_reports_unknown_if_cancellation_status_write_fails(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [child] = (await job_snapshot(client, ref, goal))["children"]
    persist_status = service.store.set_run_status

    def fail_cancellation_status(scope, run_id, status):
        if run_id == child["run_id"] and status == "cancelling":
            raise StateError("fixture_cancel_status_write_failed")
        return persist_status(scope, run_id, status)

    monkeypatch.setattr(service.store, "set_run_status", fail_cancellation_status)
    result, reply = await _approved(client, peer, ref, {"action": "stop", **_target(goal, child)})
    assert reply is None
    [receipt] = result["action_receipts"]
    assert receipt["error"] == "subagent_cancellation_unconfirmed"
    assert receipt["effect_status"] == "unknown"
    outcome = json.loads(receipt["output"])
    assert outcome["status"] == "unknown" and outcome["permits_replay"] is False
    await settle(client, ref, goal["parent_run_id"])
    assert (await job_snapshot(client, ref, goal))["children"][0]["status"] == "cancelled"


@pytest.mark.parametrize("wrong", ["source_session", "goal", "child"])
async def test_subagent_stop_denies_mismatched_scope(product_connection, wrong):
    _, client, peer, *_ = product_connection
    await initialize(client)
    origin, other = await new_session(client), await new_session(client)
    goal = await _start_held_goal(client, peer, origin)
    [child] = (await job_snapshot(client, origin, goal))["children"]
    args = {"action": "stop", **_target(goal, child)}
    if wrong == "goal":
        args["goal_id"] = uuid4().hex
    if wrong == "child":
        args["child_run_id"] = uuid4().hex
    ref = other if wrong == "source_session" else origin
    result, reply = await _approved(client, peer, ref, args)
    assert reply["success"] is False
    [receipt] = result["action_receipts"]
    assert receipt["error"] == "subagent_control_unavailable" and not receipt["output"]
    assert (await job_snapshot(client, origin, goal))["children"][0]["status"] == "running"


@pytest.mark.parametrize("acknowledged", [True, False])
async def test_subagent_steer_binds_current_turn_and_reports_uncertain_ack(
        product_connection, monkeypatch, acknowledged):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [held] = [call for call in peer.calls if call["message"] == "hold"]
    turn, steers = "primer-turno-sintetico", []

    def active_turn(thread):
        if thread == held["bound_thread_id"] and not peer.hold_release.is_set():
            return turn
        return None

    async def steer(thread, target, message, *, request_id):
        steers.append((thread, target, message, request_id))
        return {"turn_id": target, "accepted": acknowledged}

    monkeypatch.setattr(peer, "active_turn_id", active_turn, raising=False)
    monkeypatch.setattr(peer, "steer", steer, raising=False)
    [child] = (await _list(client, peer, ref, goal))["children"]
    args = {"action": "steer", **_target(goal, child), "message": "CORRECCIÓN EXACTA",
            "expected_turn_sha256": child["turn_sha256"]}
    proposed, run_id, approval = await _review(client, peer, ref, args)
    turn = "otro-turno-sintetico"
    assert (await decide(client, ref, approval))["accepted"]
    assert not (await settle(client, ref, run_id))["action_receipts"][0]["succeeded"]
    assert peer.scoped_outputs[proposed][0]["success"] is False and steers == []

    [current] = (await _list(client, peer, ref, goal))["children"]
    assert current["turn_sha256"] != child["turn_sha256"]
    result, reply = await _approved(client, peer, ref, {
        **args, "expected_turn_sha256": current["turn_sha256"],
    })
    [receipt] = result["action_receipts"]
    assert len(steers) == 1
    assert steers[0][:3] == (held["bound_thread_id"], turn, args["message"])
    if acknowledged:
        assert reply["success"] is True
    else:
        assert reply is None
    assert receipt["effect_status"] == ("known" if acknowledged else "unknown")
    assert (await job_snapshot(client, ref, goal))["children"][0]["status"] == "running"
    peer.hold_release.set()
    await settle(client, ref, goal["parent_run_id"])
    assert len(steers) == 1 and [call["message"] for call in peer.calls].count("hold") == 1


async def test_subagent_steer_rechecks_approval_at_provider_write_lock(
        product_connection, monkeypatch):
    service, client, peer, root, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    goal = await _start_held_goal(client, peer, ref)
    [held] = [call for call in peer.calls if call["message"] == "hold"]
    thread, turn = held["bound_thread_id"], "turno-sintetico"
    provider = CodexClient(Path("/bin/false"), root / "provider-guard")
    entered, writes = asyncio.Event(), []

    async def drain():
        pass

    async def steer(thread_id, turn_id, message, *, request_id):
        entered.set()
        await provider._write({"id": 1, "method": "turn/steer", "params": {
            "threadId": thread_id, "expectedTurnId": turn_id, "message": message,
            "requestId": request_id,
        }})
        return {"turn_id": turn_id, "accepted": True}

    provider._process = SimpleNamespace(returncode=None,
                                        stdin=SimpleNamespace(write=writes.append, drain=drain))
    provider.before_io = service._provider_io
    monkeypatch.setattr(peer, "active_turn_id", lambda key: turn if key == thread else None,
                        raising=False)
    monkeypatch.setattr(peer, "steer", steer, raising=False)
    [child] = (await _list(client, peer, ref, goal))["children"]
    _, run_id, approval = await _review(client, peer, ref, {
        "action": "steer", **_target(goal, child), "message": "CORRECCIÓN REVOCADA",
        "expected_turn_sha256": child["turn_sha256"],
    })
    async with provider._write_lock:
        assert (await decide(client, ref, approval))["accepted"]
        await asyncio.wait_for(entered.wait(), 5)
        assert (await client.call("approvals.revoke", ref))["revoked"]
    [receipt] = (await settle(client, ref, run_id))["action_receipts"]
    assert not receipt["succeeded"] and writes == []
    assert (await job_snapshot(client, ref, goal))["children"][0]["status"] == "running"


async def test_subagent_controls_hidden_in_shared_and_temporary_chats(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    ref = await new_session(owner)
    temporary = await new_session(owner, temporary=True)
    key = ClientIdentity.generate()
    review = await owner.call("clients.review", {"public_key": key.public_key,
                                                 "scope": "owner", "expected_revision": 1})
    await owner.call("clients.admit", {field: review[field]
                                      for field in ("review_id", "review_digest")})
    collaborator = LocalRpcClient(service.directory, identity=key, max_frame_bytes=1024 * 1024)
    clients.append(collaborator)
    await collaborator.connect()
    await coordinate(owner, ref, "session.member", {
        "member_id": key.client_id, "role": "collaborate", "expected_revision": 1,
    })
    original = peer.chat
    offered = {}

    async def inspect(message, **options):
        offered[message] = {row["name"] for row in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = inspect
    for actor, scope in ((owner, ref), (collaborator, ref), (owner, temporary)):
        message = "Inspección sintética " + uuid4().hex
        run = (await actor.call("runs.start", {**scope, "message": message}))["run_id"]
        await settle(actor, scope, run)
        assert "subagents" not in offered[message]
