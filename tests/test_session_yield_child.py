"""Signed foreground handoff joined with its actual background delegation."""

import asyncio
import json
from uuid import uuid4

import pytest
from test_delegation import spec
from test_product_service import (
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection

from jarvis_core.protocol import RpcError
from jarvis_core.state import SessionRef, StateError

_PARENT = "Solicitud de la raíz"
_CHECKPOINT = "MARCADOR PRIVADO 813"
_ANSWER = "INFORME HIJO 439"


async def _start(connection, monkeypatch, *, wrong_child=False, revoke_child=None):
    service, client, peer, *_ = connection
    await initialize(client)
    ref = await new_session(client)
    original = peer.chat
    monkeypatch.setattr(peer, "supports_turn_handoff", True, raising=False)
    data = {"release": asyncio.Event(), "interrupt": asyncio.Event(), "successors": []}

    async def chat(message, **options):
        if message == "hold":
            reply = await original(message, **options)
            return {**reply, "answer": _ANSWER}
        if message != _PARENT:
            data["successors"].append(options)
            return await original(message, **options)
        options["on_thread"]("jarvis-yield-parent")
        call = options["on_tool_call"]
        background = {**spec("hold", timeout=30), "background": True}
        goal = model_tool_output(await call("agents_delegate", background))
        await peer.hold_entered.wait()
        wait = {key: goal[key] for key in ("parent_run_id", "goal_id")}
        info = model_tool_output(await call("agents_wait", {**wait, "timeout_seconds": 0}))
        [child] = info["goal"]["children"]
        data.update(goal=goal["goal_id"], child=child)
        inspect = {"mode": "inspect", "session_id": child["session_id"],
                   "expected_title": child["expected_title"]}
        inspected = model_tool_output(await call("sessions_yield", inspect))
        arguments = {"mode": "yield_child", "goal_id": goal["goal_id"],
                     "child_run_id": uuid4().hex if wrong_child else child["run_id"],
                     "controller": inspected["target"], "checkpoint": _CHECKPOINT,
                     "expires_in_seconds": 60}
        try:
            await call("sessions_yield", arguments)
        except asyncio.CancelledError:
            data["interrupt"].set()
            await data["release"].wait()
            options["on_interrupt_settled"]()
            raise
        return {"thread_id": "jarvis-yield-parent", "answer": "Sin cesión"}

    monkeypatch.setattr(peer, "chat", chat)
    run = (await client.call("runs.start", {**ref, "message": _PARENT}))["run_id"]
    for tool in ("agents_delegate", "sessions_yield"):
        card = await pending_approval(client, ref, run)
        assert card["tool_name"] == tool
        if tool == "sessions_yield":
            assert card["arguments"]["mode"] == "inspect"
        assert (await decide(client, ref, card))["accepted"]
    card = await pending_approval(client, ref, run)
    assert card["arguments"]["mode"] == "yield_child"
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**ref, "allow": True, "remember": "session",
            "approval_id": card["approval_id"], "digest": card["digest"]})
    child_session = data["child"]["session_id"]
    if revoke_child == "card_open":
        reply = await client.call("approvals.revoke", {"session_id": child_session})
        assert reply["revoked"]
    elif revoke_child == "after_consent":
        original_decide = service.authority.decide

        def revoke_after_grant(approval_id, allow, **kwargs):
            accepted = original_decide(approval_id, allow, **kwargs)
            if accepted and allow and approval_id == card["approval_id"]:
                # The parent's grant exists, but its waiter has not resumed.
                service.authority.revoke(child_session)
            return accepted

        monkeypatch.setattr(service.authority, "decide", revoke_after_grant)
    assert (await decide(client, ref, card))["accepted"]
    if not wrong_child and revoke_child is None:
        await asyncio.wait_for(data["interrupt"].wait(), 5)
        data["yield_id"] = service.session_yields.pending[run]["yield_id"]
    return ref, run, data


async def _settled(service, client, ref, run_id):
    result = await settle(client, ref, run_id)
    observer = service._settlers.get(run_id)
    if observer is not None:
        await asyncio.wait_for(asyncio.shield(observer), 5)
    return result


@pytest.mark.parametrize("parent_first", [True, False])
async def test_only_exact_child_resumes_once_after_both_receipts(
        product_connection, monkeypatch, parent_first):
    service, client, peer, *_ = product_connection
    ref, parent, data = await _start(product_connection, monkeypatch)
    source = SessionRef(ref["session_id"])
    goal, child = data["goal"], data["child"]
    first, last = ((parent, data["release"]), (goal, peer.hold_release))
    if not parent_first:
        first, last = last, first
    try:
        first[1].set()
        assert (await _settled(service, client, ref, first[0]))["status"] == "completed"
        assert data["successors"] == []
    finally:
        last[1].set()
    assert (await _settled(service, client, ref, last[0]))["status"] == "completed"
    proof = (await settle(client, ref, parent))["turn_handoff"]
    assert proof["goal_id"] == goal and proof["child_run_id"] == child["run_id"]
    record = service.store.session_yield_record(source, parent, data["yield_id"])
    assert record["status"] == "claimed"
    claim = record["claim"]
    assert claim["controller_run_id"] == child["run_id"] and claim["goal_id"] == goal
    next_run = claim["successor_run_id"]
    assert (await _settled(service, client, ref, next_run))["status"] == "completed"
    await service.session_yields.after_settlement(source, parent)
    await service.session_yields.after_settlement(source, goal)
    [successor] = data["successors"]
    assert successor["thread_id"] is None and successor["tool_specs"] == []
    history = json.dumps(successor["history"], ensure_ascii=False)
    assert all(item in history for item in (_ANSWER, _PARENT, _CHECKPOINT, child["run_id"]))
    assert not service.session_yields.child_waits and not service.session_yields.successor_history
    events = await client.call("events.poll", {**ref, "run_id": next_run})
    assert _ANSWER not in json.dumps(events) and _CHECKPOINT not in json.dumps(events)


@pytest.mark.parametrize("stop", ["cancel", "revoke_parent", "revoke_child", "expire", "new_turn"])
async def test_child_handoff_fails_closed_on_cancellation_or_context_change(
        product_connection, monkeypatch, stop):
    service, client, peer, *_ = product_connection
    ref, parent, data = await _start(product_connection, monkeypatch)
    source = SessionRef(ref["session_id"])
    data["release"].set()
    assert (await _settled(service, client, ref, parent))["status"] == "completed"
    goal, child = data["goal"], data["child"]
    old = service.store.session_yield_record(source, parent, data["yield_id"])
    # Explicit resume is never an alternative dispatch path for a child wait.
    with pytest.raises(StateError, match="session_yield_scope_changed"):
        service.store.claim_session_yield(source, parent, data["yield_id"],
            controller=SessionRef(child["session_id"]), controller_run_id=child["run_id"],
            owner=old["intent"]["owner"], source_binding=old["intent"]["source_binding"],
            controller_binding=old["intent"]["controller_binding"], successor_run_id=uuid4().hex,
            message_sha256="b" * 64)
    if stop == "cancel":
        reply = await client.call("delegations.cancel", {**ref, "parent_run_id": goal,
                                                         "goal_id": goal})
        assert reply["accepted"]
    elif stop == "revoke_parent":
        await client.call("approvals.revoke", ref)
    elif stop == "revoke_child":
        await client.call("approvals.revoke", {"session_id": child["session_id"]})
    elif stop == "expire":
        service.session_yields.child_waits[goal]["deadline"] = 0
    else:
        service.store.append_message(source, "user", "Consulta independiente")
    peer.hold_release.set()
    await _settled(service, client, ref, goal)
    assert data["successors"] == [] and not service.session_yields.child_waits
    assert service.store.session_yield_record(source, parent, data["yield_id"])["claim"] is None


async def test_background_goal_cannot_substitute_an_unrelated_child(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    ref, parent, data = await _start(product_connection, monkeypatch, wrong_child=True)
    peer.hold_release.set()
    closed = await _settled(service, client, ref, parent)
    assert "turn_handoff" not in closed
    assert closed["action_receipts"][-1]["error"] == "session_yield_child_unavailable"
    await _settled(service, client, ref, data["goal"])
    assert data["successors"] == [] and not service.session_yields.child_waits


@pytest.mark.parametrize("when", ["card_open", "after_consent"])
async def test_revoking_child_during_parent_review_blocks_the_handoff(
        product_connection, monkeypatch, when):
    service, client, peer, *_ = product_connection
    ref, parent, data = await _start(product_connection, monkeypatch, revoke_child=when)
    data["release"].set()
    try:
        closed = await _settled(service, client, ref, parent)
        assert closed["action_receipts"][-1]["error"] == "session_yield_context_changed"
        assert "turn_handoff" not in closed and not data["interrupt"].is_set()
    finally:
        peer.hold_release.set()
    await _settled(service, client, ref, data["goal"])
    assert not service.session_yields._child_reviews
    assert not service.session_yields.child_waits and data["successors"] == []


async def test_provider_revocation_after_claim_prevents_dispatch_under_a_new_account(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    ref, parent, data = await _start(product_connection, monkeypatch)
    source = SessionRef(ref["session_id"])
    data["release"].set()
    assert (await _settled(service, client, ref, parent))["status"] == "completed"
    original_start = service.session_sends.start_linked
    revoked = []

    def change_account():
        # The synthetic peer stays connected, as after a fresh ChatGPT login.
        # Revocation must outlive the gap between releasing and acquiring slots.
        revoked.append(tuple(service._handles))
        service._provider_account_revoked()

    async def revoke_before_dispatch(*args, **kwargs):
        asyncio.get_running_loop().call_soon(change_account)
        return await original_start(*args, **kwargs)

    monkeypatch.setattr(service.session_sends, "start_linked", revoke_before_dispatch)
    peer.hold_release.set()
    assert (await _settled(service, client, ref, data["goal"]))["status"] == "completed"
    assert revoked == [()]
    record = service.store.session_yield_record(source, parent, data["yield_id"])
    assert record["status"] == "claimed"
    successor = record["claim"]["successor_run_id"]
    with pytest.raises(StateError, match="run_not_found"):
        service.store.get_run(source, successor)
    await service.session_yields.after_settlement(source, data["goal"])
    assert not service.session_yields.successor_history and not service.session_yields.child_waits
    assert successor not in service._automation_run_guards and data["successors"] == []


@pytest.mark.parametrize("cancel", [False, True])
async def test_child_handoff_with_pending_write_consumes_only_the_reviewed_result(
        product_connection, monkeypatch, cancel):
    service, client, peer, *_ = product_connection
    original = peer.chat
    args = {"path": "a20-verificacion.txt", "text": "A20-SOLO-ESTE-HIJO"}
    target = service.directory / "workspace" / args["path"]

    async def request_write(message, **options):
        reply = await original(message, **options)
        if message == "hold":
            await options["on_tool_call"]("workspace_write", args)
        return reply

    peer.chat = request_write
    ref, parent, data = await _start(product_connection, monkeypatch)
    source = SessionRef(ref["session_id"])
    child, goal = data["child"], data["goal"]
    child_ref = {"session_id": child["session_id"], "temporary": False}
    peer.hold_release.set()
    try:
        card = await pending_approval(client, child_ref, child["run_id"])
        assert card["tool_name"] == "workspace_write" and card["arguments"] == args
    finally:
        data["release"].set()
    closed = await _settled(service, client, ref, parent)
    assert closed["turn_handoff"]["child_run_id"] == child["run_id"]
    assert closed["status"] == "completed" and closed["cleanup_confirmed"]
    assert not data["successors"] and not target.exists()
    assert service.store.session_yield_record(source, parent, data["yield_id"])["status"] == "ready"
    if cancel:
        result = await client.call("delegations.cancel", {**ref, "parent_run_id": goal,
                                                          "goal_id": goal})
        assert result["accepted"]
    else:
        assert (await decide(client, child_ref, card))["accepted"]
    coordinator = await _settled(service, client, ref, goal)
    leaf = await _settled(service, client, child_ref, child["run_id"])
    assert coordinator["status"] == leaf["status"] == ("cancelled" if cancel else "completed")
    assert coordinator["cleanup_confirmed"] and leaf["cleanup_confirmed"]
    assert not (await client.call("approvals.list", child_ref))["approvals"]
    record = service.store.session_yield_record(source, parent, data["yield_id"])
    if cancel:
        assert not target.exists() and record["claim"] is None
        assert not data["successors"]
        assert not (await decide(client, child_ref, card))["accepted"]
        assert not target.exists()
    else:
        assert target.read_bytes() == args["text"].encode()
        [action] = leaf["action_receipts"]
        assert action["tool_name"] == "workspace_write" and action["verified"]
        claim = record["claim"]
        assert claim["controller_run_id"] == child["run_id"] and claim["goal_id"] == goal
        successor = await _settled(service, client, ref, claim["successor_run_id"])
        assert successor["status"] == "completed" and not successor["action_receipts"]
        [options] = data["successors"]
        assert not options["tool_specs"]
        history = json.dumps(options["history"], ensure_ascii=False)
        assert _ANSWER in history and _CHECKPOINT in history and args["text"] not in history
