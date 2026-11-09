"""Cross-turn waits over signed IPC and the real runtime with a synthetic model."""

import asyncio
import json
from uuid import uuid4

from test_delegation import job_snapshot, spec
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
from jarvis_core.protocol import LocalRpcClient

_CHILD_ANSWER = "RESULTADO PRIVADO DEL HIJO 7912"


async def _start_held_goal(client, peer, ref):
    original = peer.chat

    async def answer(message, **options):
        result = await original(message, **options)
        if message == "hold":
            result["answer"] = _CHILD_ANSWER
        return result

    peer.chat = answer
    message = "Delega en segundo plano"
    peer.scoped_calls[message] = [("agents_delegate", {
        **spec("hold", timeout=30), "background": True,
    })]
    run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    approval = await pending_approval(client, ref, run)
    assert approval["tool_name"] == "agents_delegate"
    assert approval["arguments"]["background"] is True
    assert [call["message"] for call in peer.calls] == [message]
    assert (await decide(client, ref, approval))["accepted"]
    await asyncio.wait_for(peer.hold_entered.wait(), 5)
    assert (await settle(client, ref, run))["status"] == "completed"
    started = model_tool_output(peer.scoped_outputs[message][0])
    background_run = started["parent_run_id"]
    assert background_run != run and started["background"] is True
    assert started["permits_replay"] is False
    events = (await client.call("events.poll", {**ref, "run_id": run}))["events"]
    links = [row["payload"] for row in events if row["kind"] == "coordination.background_started"]
    assert links == [
        {"goal_id": started["goal_id"], "parent_run_id": background_run},
    ]
    snapshot = await job_snapshot(client, ref, started)
    assert snapshot["status"] == "running" and not snapshot["settled"]
    return started


async def _start_wait(client, peer, ref, started, message, *, timeout=15):
    arguments = {key: started[key] for key in ("parent_run_id", "goal_id")}
    peer.scoped_calls[message] = [("agents_wait", {**arguments, "timeout_seconds": timeout})]
    return (await client.call("runs.start", {**ref, "message": message}))["run_id"]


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


async def test_budgeted_chat_cannot_launch_a_second_active_reservation(product_connection):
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
