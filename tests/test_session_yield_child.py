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


async def _start(connection, monkeypatch, *, wrong_child=False):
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
    assert (await decide(client, ref, card))["accepted"]
    if not wrong_child:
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
