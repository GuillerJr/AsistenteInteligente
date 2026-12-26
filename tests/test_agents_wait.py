"""Cross-turn waits over signed IPC and the real runtime with a synthetic model."""

import asyncio
import json
from decimal import Decimal
from uuid import uuid4

import pytest
from test_delegation import job_snapshot, spec
from test_product_goal_budgets import budget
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
from jarvis_core.protocol import LocalRpcClient, RpcError

_CHILD_ANSWER = "RESULTADO PRIVADO DEL HIJO 7912"


async def _start_held_goal(client, peer, ref, *, reservation=None, allocation=None):
    original = peer.chat

    async def answer(message, **options):
        result = await original(message, **options)
        if message == "hold":
            result["answer"] = _CHILD_ANSWER
        return result

    peer.chat = answer
    message = "Delega en segundo plano"
    arguments = {**spec("hold", timeout=30), "background": True, **(allocation or {})}
    peer.scoped_calls[message] = [("agents_delegate", arguments)]
    run = (await client.call("runs.start", {
        **ref, "message": message, **(reservation or {}),
    }))["run_id"]
    approval = await pending_approval(client, ref, run)
    assert approval["tool_name"] == "agents_delegate"
    assert approval["arguments"] == arguments
    assert [call["message"] for call in peer.calls] == [message]
    with pytest.raises(RpcError):
        await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
            "digest": approval["digest"], "allow": True, "remember": "session"})
    assert (await decide(client, ref, approval))["accepted"]
    await asyncio.wait_for(peer.hold_entered.wait(), 5)
    assert (await settle(client, ref, run))["status"] == "completed"
    started = model_tool_output(peer.scoped_outputs[message][0])
    background_run = started["parent_run_id"]
    assert background_run != run and started["background"] is True
    assert started["permits_replay"] is False
    events = (await client.call("events.poll", {**ref, "run_id": run}))["events"]
    links = [row["payload"] for row in events if row["kind"] == "coordination.background_started"]
    assert links == [{"goal_id": started["goal_id"], "parent_run_id": background_run,
                      **{name.replace("background_", "reservation_"): value
                         for name, value in (allocation or {}).items()}}]
    snapshot = await job_snapshot(client, ref, started)
    assert snapshot["status"] == "running" and not snapshot["settled"]
    return started


async def _start_wait(client, peer, ref, started, message, *, timeout=15, **reservation):
    arguments = {key: started[key] for key in ("parent_run_id", "goal_id")}
    peer.scoped_calls[message] = [("agents_wait", {**arguments, "timeout_seconds": timeout})]
    return (await client.call("runs.start", {**ref, "message": message, **reservation}))["run_id"]


async def _wait_requested(client, ref, run):
    async with asyncio.timeout(5):
        while True:
            events = (await client.call("events.poll", {**ref, "run_id": run}))["events"]
            if any(row["kind"] == "tool.requested" and row["payload"]["tool_name"] == "agents_wait"
                   for row in events):
                return
            await asyncio.sleep(0.005)


async def test_later_turn_joins_held_child_and_reuses_durable_result(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    started = await _start_held_goal(client, peer, ref)
    foreground = (await client.call("runs.list", {**ref, "foreground_only": True}))["runs"]
    assert len(foreground) == 1 and foreground[0]["status"] == "completed"
    all_runs = (await client.call("runs.list", ref))["runs"]
    assert {row["run_id"]: row["status"] for row in all_runs} == {
        foreground[0]["run_id"]: "completed", started["parent_run_id"]: "running",
    }
    waiter = await _start_wait(client, peer, ref, started, "Esperar al hijo activo")
    await _wait_requested(client, ref, waiter)
    assert "Esperar al hijo activo" not in peer.scoped_outputs
    assert (await job_snapshot(client, ref, started))["status"] == "running"

    peer.hold_release.set()
    run = await settle(client, ref, waiter)
    assert run["status"] == "completed"
    receipt = run["action_receipts"][0]
    assert receipt["tool_name"] == "agents_wait" and not receipt["verified"]
    joined = model_tool_output(peer.scoped_outputs["Esperar al hijo activo"][0])
    assert joined["timed_out"] is False and joined["permits_replay"] is False
    goal = joined["goal"]
    assert goal["goal_id"] == started["goal_id"] and goal["status"] == "completed"
    assert goal["settled"] and goal["children"][0]["answer"] == _CHILD_ANSWER

    again = await _start_wait(client, peer, ref, started, "Volver a leer el resultado", timeout=0)
    assert (await settle(client, ref, again))["status"] == "completed"
    assert model_tool_output(peer.scoped_outputs["Volver a leer el resultado"][0]) == joined
    assert [call["message"] for call in peer.calls].count("hold") == 1


async def test_wait_denies_unrelated_session_and_unmatched_goal(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref, unrelated = await new_session(client), await new_session(client)
    started = await _start_held_goal(client, peer, ref)
    for scope, target, message in (
        (unrelated, started, "Leer otro chat"),
        (ref, {**started, "goal_id": uuid4().hex}, "Leer un objetivo inexistente"),
    ):
        waiter = await _start_wait(client, peer, scope, target, message, timeout=0)
        assert (await settle(client, scope, waiter))["status"] == "completed"
        [reply] = peer.scoped_outputs[message]
        assert reply["success"] is False
        receipt = json.loads(reply["contentItems"][0]["text"])
        assert receipt["error"] == "delegation_wait_unavailable"
        assert not receipt["output"]
    assert (await job_snapshot(client, ref, started))["status"] == "running"


async def test_wait_is_hidden_in_shared_and_temporary_chats(product_connection):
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
    for actor, scope, message in (
        (owner, ref, "Dueño en chat compartido"),
        (collaborator, ref, "Colaborador en chat compartido"),
        (owner, temporary, "Dueño en chat temporal"),
    ):
        run = (await actor.call("runs.start", {**scope, "message": message}))["run_id"]
        assert (await settle(actor, scope, run))["status"] == "completed"
        assert "agents_wait" not in offered[message]

    for scope in (ref, temporary):
        await coordinate(owner, scope, "budget.configure", {"token_limit": 10})
    for actor, scope in ((owner, ref), (collaborator, ref), (owner, temporary)):
        with pytest.raises(RpcError):
            await actor.call("runs.start", {**scope, "message": "Reservar fuera de ámbito",
                "expected_budget_revision": 1, "reservation_tokens": 4})
        assert (await budget(owner, scope))["reservations"] == []
    assert len(peer.calls) == 3


async def test_wait_deadline_and_cancellation_do_not_cancel_target(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    started = await _start_held_goal(client, peer, ref)

    waiter = await _start_wait(client, peer, ref, started, "Espera con plazo", timeout=1)
    assert (await settle(client, ref, waiter))["status"] == "completed"
    timeout = model_tool_output(peer.scoped_outputs["Espera con plazo"][0])
    assert timeout["timed_out"] is True and timeout["permits_replay"] is False
    assert timeout["goal"]["status"] == "running" and not timeout["goal"]["settled"]
    assert _CHILD_ANSWER not in json.dumps(timeout)

    waiter = await _start_wait(client, peer, ref, started, "Espera cancelada")
    await _wait_requested(client, ref, waiter)
    assert (await client.call("runs.cancel", {**ref, "run_id": waiter}))["accepted"]
    cancelled = await settle(client, ref, waiter)
    assert cancelled["status"] == "cancelled" and cancelled["cleanup_confirmed"]
    assert "Espera cancelada" not in peer.scoped_outputs
    held = await job_snapshot(client, ref, started)
    assert held["status"] == "running" and not held["settled"]

    peer.hold_release.set()
    waiter = await _start_wait(client, peer, ref, started, "Espera posterior")
    assert (await settle(client, ref, waiter))["status"] == "completed"
    goal = model_tool_output(peer.scoped_outputs["Espera posterior"][0])["goal"]
    assert goal["children"][0]["run_id"] == held["children"][0]["run_id"]
    assert goal["children"][0]["answer"] == _CHILD_ANSWER
    assert [call["message"] for call in peer.calls].count("hold") == 1


async def test_fully_reserved_chat_cannot_launch_a_background_goal(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 10, "expected_revision": 0})
    original = peer.chat
    offered = {}

    async def inspect(message, **options):
        offered.update({row["name"]: row["inputSchema"] for row in options["tool_specs"]})
        options["on_event"]("usage.final", {"run_total_tokens": 1})
        return await original(message, **options)

    peer.chat = inspect
    message = "Intentar segundo plano en chat con presupuesto"
    peer.scoped_calls[message] = [("agents_delegate", {
        **spec("hold", timeout=30), "background": True,
    })]
    run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    approval = await pending_approval(client, ref, run)
    assert "agents_wait" in offered
    assert "background" not in offered["agents_delegate"]["properties"]
    assert (await decide(client, ref, approval))["accepted"]
    settled = await settle(client, ref, run)
    assert settled["status"] == "completed"
    assert settled["action_receipts"][0]["error"] == "delegation_background_budget_unavailable"
    assert [call["message"] for call in peer.calls] == [message]
    assert (await client.call("delegations.list", ref))["goals"] == []


def _metered_peer(peer):
    """Only final token counts are available. Cost must remain unknown."""
    original = peer.chat
    offers = {}

    async def answer(message, **options):
        offers[message] = {row["name"]: row["inputSchema"]["properties"]
                           for row in options["tool_specs"] if row["name"] == "agents_delegate"}
        result = await original(message, **options)
        options["on_event"]("usage.final", {"run_total_tokens": 2 if message == "hold" else 1})
        return result

    peer.chat = answer
    return offers


@pytest.mark.parametrize("tokens,cost", [(True, True), (True, False), (False, True)])
async def test_background_and_wait_share_only_the_approved_chat_balance(
        product_connection, tokens, cost):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    limits, allocation = {}, {}
    launch, wait = {"expected_budget_revision": 1}, {"expected_budget_revision": 1}
    if tokens:
        limits["token_limit"] = 12
        launch["reservation_tokens"] = 4
        # A child may finish exactly at the host-only coordinator's token cap.
        allocation["background_tokens"] = 2 if not cost else 6
        wait["reservation_tokens"] = 3
    if cost:
        limits["cost_limit"] = "1"
        launch["reservation_cost"] = "0.1"
        allocation["background_cost"] = "0.3"
        wait["reservation_cost"] = "0.2"
    await coordinate(client, ref, "budget.configure", limits)
    offers = _metered_peer(peer)
    started = await _start_held_goal(client, peer, ref, reservation=launch, allocation=allocation)
    properties = offers["Delega en segundo plano"]["agents_delegate"]
    assert {key for key in properties if key.startswith("background")} == {
        "background", *allocation,
    }
    active = await budget(client, ref)
    assert len(active["reservations"]) == 2
    root = next(row for row in active["reservations"] if row["run_id"] == started["parent_run_id"])
    assert root["status"] == "dispatched" and root["parent_reservation_id"] is None
    assert root["reserved_tokens"] == allocation.get("background_tokens")
    assert root["reserved_cost"] == allocation.get("background_cost")
    if tokens:
        assert active["committed_tokens"] == allocation["background_tokens"] + 1
    if cost:
        assert Decimal(active["committed_cost"]) == Decimal("0.4")

    message = "Recoger el resultado presupuestado"
    waiter = await _start_wait(client, peer, ref, started, message, **wait)
    await _wait_requested(client, ref, waiter)
    before = await budget(client, ref)
    assert {row["run_id"] for row in before["reservations"] if row["status"] == "dispatched"} == {
        started["parent_run_id"], waiter,
    }
    # A third run must fail even when there is room for it.
    with pytest.raises(RpcError):
        await client.call("runs.start", {**ref, "message": "Otro turno simultáneo",
            "expected_budget_revision": 1, **({"reservation_tokens": 1} if tokens else {}),
            **({"reservation_cost": "0.01"} if cost else {})})
    assert await budget(client, ref) == before

    peer.hold_release.set()
    assert (await settle(client, ref, waiter))["status"] == "completed"
    result = model_tool_output(peer.scoped_outputs[message][0])
    assert result["goal"]["settled"] and result["goal"]["goal_id"] == started["goal_id"]
    [child] = result["goal"]["children"]
    assert child["answer"] == _CHILD_ANSWER
    child_ref = {"session_id": child["session_id"], "temporary": False}
    [child_charge] = (await budget(client, child_ref))["reservations"]
    assert child_charge["parent_reservation_id"] == root["reservation_id"]
    assert child_charge["actual_tokens"] == 2
    final = await budget(client, ref)
    assert final["actual_tokens"] == final["committed_tokens"] == 4
    assert final["actual_cost"] is None and not final["cost_known"]
    if cost:
        assert Decimal(final["committed_cost"]) == Decimal("0.6")
    assert len(final["reservations"]) == 3
    assert all(row["status"] == "settled" and row["cleanup_confirmed"]
               for row in final["reservations"])
    assert [row["message"] for row in peer.calls] == ["Delega en segundo plano", "hold", message]


async def test_reviewed_reservation_requires_current_revision_and_exact_limits(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 12})
    base = {**ref, "message": "Reserva parcial", "expected_budget_revision": 1,
            "reservation_tokens": 4, "reservation_cost": "0.1"}
    with pytest.raises(RpcError):
        await client.call("runs.start", base)  # The cost dimension was never configured.
    configured = await coordinate(client, ref, "budget.configure", {
        "token_limit": 12, "cost_limit": "1", "expected_revision": 1,
    })
    assert configured["revision"] == 2
    for change in ({"expected_budget_revision": 1}, {"expected_budget_revision": True},
                   {"reservation_tokens": 0}, {"reservation_tokens": True},
                   {"reservation_tokens": 13}, {"reservation_cost": "1.000000000001"},
                   {"reservation_cost": "0"}, {"reservation_cost": 0.1},
                   {"reservation_tokens": None}, {"reservation_cost": None}):
        with pytest.raises(RpcError):
            await client.call("runs.start", {**base, "expected_budget_revision": 2, **change})
    for omitted in ("reservation_cost", "reservation_tokens"):
        request = {**base, "expected_budget_revision": 2}
        del request[omitted]
        with pytest.raises(RpcError):
            await client.call("runs.start", request)
    assert (await budget(client, ref))["reservations"] == []
    assert (await client.call("runs.list", ref))["runs"] == []
    assert not peer.calls


@pytest.mark.parametrize("allocation,allow", [
    ({"background_tokens": 5, "background_cost": "0.2"}, False),
    ({"background_tokens": 7, "background_cost": "0.2"}, True),
    ({"background_tokens": 5, "background_cost": "0.900000000001"}, True),
    ({"background_tokens": 5}, True),
    ({"background_cost": "0.2"}, True),
    ({"background_tokens": 1, "background_cost": "0.2"}, True),
    ({"background_tokens": 5, "background_cost": "0.000000000001"}, True),
])
async def test_denied_or_unfunded_background_creates_no_reservation_or_child(
        product_connection, allocation, allow):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 10, "cost_limit": "1"})
    _metered_peer(peer)
    message = "Revisar antes de reservar"
    arguments = {**spec("Primer hijo", "Segundo hijo"), "background": True, **allocation}
    peer.scoped_calls[message] = [("agents_delegate", arguments)]
    run = (await client.call("runs.start", {**ref, "message": message,
        "reservation_tokens": 4, "reservation_cost": "0.1", "expected_budget_revision": 1
    }))["run_id"]
    approval = await pending_approval(client, ref, run)
    assert approval["arguments"] == arguments
    [foreground] = (await budget(client, ref))["reservations"]
    assert foreground["run_id"] == run
    assert (await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
        "digest": approval["digest"], "allow": allow}))["accepted"]
    receipt = await settle(client, ref, run)
    if allow:
        assert receipt["action_receipts"][0]["error"] == "delegation_background_budget_unavailable"
    else:
        assert receipt["error"] == "approval_denied"
    [only] = (await budget(client, ref))["reservations"]
    assert only["run_id"] == run
    assert (await client.call("delegations.list", ref))["goals"] == []
    assert [row["message"] for row in peer.calls] == [message]


async def test_wait_timeout_and_cancel_preserve_background_reservation(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 12})
    _metered_peer(peer)
    started = await _start_held_goal(client, peer, ref,
        reservation={"reservation_tokens": 4}, allocation={"background_tokens": 6})
    target = started["parent_run_id"]
    root = next(row for row in (await budget(client, ref))["reservations"]
                if row["run_id"] == target)
    waiter = await _start_wait(client, peer, ref, started, "Plazo", timeout=1,
                               reservation_tokens=2)
    assert (await settle(client, ref, waiter))["status"] == "completed"
    assert model_tool_output(peer.scoped_outputs["Plazo"][0])["timed_out"]
    waiter = await _start_wait(client, peer, ref, started, "Cancelar", reservation_tokens=2)
    await _wait_requested(client, ref, waiter)
    assert (await client.call("runs.cancel", {**ref, "run_id": waiter}))["accepted"]
    cancelled = await settle(client, ref, waiter)
    assert cancelled["status"] == "cancelled" and cancelled["cleanup_confirmed"]
    active = await budget(client, ref)
    assert root in active["reservations"] and root["status"] == "dispatched"
    assert active["committed_tokens"] == 10 and active["actual_tokens"] is None
    assert not (await job_snapshot(client, ref, started))["settled"]
    peer.hold_release.set()
    assert (await settle(client, ref, target))["status"] == "completed"
    goal = await job_snapshot(client, ref, started)
    assert goal["settled"] and goal["children"][0]["answer"] == _CHILD_ANSWER
    final = await budget(client, ref)
    assert final["committed_tokens"] == 6 and not final["usage_known"]
    assert [row["message"] for row in peer.calls].count("hold") == 1


async def test_background_cancellation_blocks_admission_during_child_cleanup(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 12})
    _metered_peer(peer)
    original = peer.chat
    cleaning, release = asyncio.Event(), asyncio.Event()

    async def retain_cleanup(message, **options):
        try:
            return await original(message, **options)
        finally:
            if message == "hold":
                cleaning.set()
                await release.wait()

    peer.chat = retain_cleanup
    try:
        started = await _start_held_goal(client, peer, ref,
            reservation={"reservation_tokens": 4}, allocation={"background_tokens": 6})
        target = started["parent_run_id"]
        response = await client.call("delegations.cancel", {
            **ref, "parent_run_id": target, "goal_id": started["goal_id"]})
        assert response["accepted"] and not response["settled"]
        await asyncio.wait_for(cleaning.wait(), 5)
        before = await budget(client, ref)
        assert before["committed_tokens"] == 7
        with pytest.raises(RpcError):
            await client.call("runs.start", {**ref, "message": "Durante la limpieza",
                "expected_budget_revision": 1, "reservation_tokens": 2})
        assert await budget(client, ref) == before
    finally:
        release.set()
    receipt = await settle(client, ref, target)
    assert receipt["status"] == "cancelled" and receipt["cleanup_confirmed"]
    assert len(peer.calls) == 2


@pytest.mark.parametrize("cancel", [False, True])
async def test_budgeted_join_admits_a_later_read_only_with_reconciled_usage(
        product_connection, cancel):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await coordinate(client, ref, "budget.configure", {"token_limit": 12})
    _metered_peer(peer)
    started = await _start_held_goal(client, peer, ref,
        reservation={"reservation_tokens": 4}, allocation={"background_tokens": 6})
    target = started["parent_run_id"]
    allocation = {"expected_budget_revision": 1, "reservation_tokens": 2}
    waiter = await _start_wait(client, peer, ref, started, "Primera espera", **allocation)
    try:
        await _wait_requested(client, ref, waiter)
        if cancel:
            assert (await client.call("runs.cancel", {**ref, "run_id": waiter}))["accepted"]
            stopped = await settle(client, ref, waiter)
            assert stopped["status"] == "cancelled" and stopped["cleanup_confirmed"]
        assert not (await job_snapshot(client, ref, started))["settled"]
    finally:
        peer.hold_release.set()
    assert (await settle(client, ref, target))["status"] == "completed"
    assert (await settle(client, ref, waiter))["status"] == ("cancelled" if cancel else "completed")
    finished = await job_snapshot(client, ref, started)
    [child] = finished["children"]
    assert finished["settled"] and child["answer"] == _CHILD_ANSWER
    child_ref = {"session_id": child["session_id"], "temporary": False}
    child_budget = await budget(client, child_ref)
    [charge] = child_budget["reservations"]
    before = await budget(client, ref)
    rows = {r["run_id"]: r for r in before["reservations"]}
    assert charge["parent_reservation_id"] == rows[target]["reservation_id"]
    assert rows[target]["actual_tokens"] == 0 and charge["actual_tokens"] == 2
    assert before["committed_tokens"] == (5 if cancel else 4)
    later = "Consultar el mismo resultado"
    if cancel:
        # Unreported usage retains custody even with spare balance and a settled child.
        assert rows[waiter]["status"] == "unknown" and not rows[waiter]["usage_known"]
        with pytest.raises(RpcError, match="saldo y las reservas pendientes") as blocked:
            await _start_wait(client, peer, ref, started, later, timeout=0, **allocation)
        assert blocked.value.code == -32012
        assert await budget(client, ref) == before
        assert not any(call["message"] == later for call in peer.calls)
    else:
        read = await _start_wait(client, peer, ref, started, later, timeout=0, **allocation)
        assert (await settle(client, ref, read))["status"] == "completed"
        report = model_tool_output(peer.scoped_outputs[later][0])
        assert report == model_tool_output(peer.scoped_outputs["Primera espera"][0])
        assert not report["permits_replay"] and report["goal"]["children"] == [child]
        after = await budget(client, ref)
        assert after["committed_tokens"] == after["actual_tokens"] == 5
    assert (await job_snapshot(client, ref, started)) == finished
    assert await budget(client, child_ref) == child_budget
    assert [call["message"] for call in peer.calls].count("hold") == 1
