"""Signed end-to-end local delegation with synthetic accounts and effects."""

import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from test_product_service import (
    ProductPeer,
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
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef, StateError


def delegation_to(message, *, steps, timeout=20, background=False):
    return {
        "objective": "Objetivo sintético " + message,
        "max_steps": steps,
        "timeout_seconds": timeout,
        "children": [{"agent_id": "jarvis", "expected_revision": 1,
                      "message": message, "max_steps": steps}],
        **({"background": True} if background else {}),
    }


def child_ref(goal, index=0):
    return {"session_id": goal["children"][index]["session_id"],
            "temporary": goal["temporary"]}


async def goal_with_child(client, ref, run_id):
    async with asyncio.timeout(5):
        while True:
            goals = (await client.call("delegations.list", ref))["goals"]
            for goal in goals:
                if goal["parent_run_id"] == run_id and goal["children"]:
                    return goal
            await asyncio.sleep(0.005)


async def read_goal(client, ref, goal):
    return (await client.call("delegations.get", {
        **ref, "parent_run_id": goal["parent_run_id"], "goal_id": goal["goal_id"],
    }))["goal"]


async def start_manual(client, ref, spec):
    return (await client.call("delegations.start", {
        **ref, "request_id": uuid4().hex, **spec,
    }))["goal"]


def install_peer(peer, scripts):
    original = peer.chat
    offers = {}

    async def scripted(message, **options):
        offers[message] = {row["name"]: row for row in options["tool_specs"]}
        reply = await original(message, **options)
        if script := scripts.get(message):
            answer = await script(options)
            if answer is not None:
                reply["answer"] = answer
        return reply

    peer.chat = scripted
    return offers


async def test_local_recursive_delegation_reserves_own_budget_and_fresh_approvals(
        product_connection):
    service, client, peer, _, identity, _ = product_connection
    workspace = (await initialize(client))["workspaces"][0]
    ref = await new_session(client, workspace_id=workspace["workspace_id"])
    await coordinate(client, ref, "budget.configure", {"token_limit": 30, "expected_revision": 0})
    # Simulate both ancestor lanes saturated by their only holders. A leaf
    # admitted with a shared semaphore would stay queued behind its ancestors.
    service.runtime._slots = asyncio.Semaphore(1)
    service.runtime._delegated_slots = (asyncio.Semaphore(1), asyncio.Semaphore(1))
    leaf_write = {"path": "recursion.txt", "text": "JARVIS RECURSIVO 4826"}
    runtime_workspace = service.bind_product_workspace(
        identity.client_id, SessionRef(ref["session_id"], False))
    service.automation_permissions.remember(
        tool="workspace_write", arguments=leaf_write, client_id=identity.client_id,
        agent_id="jarvis", workspace_id=runtime_workspace.workspace_id,
        session_id=ref["session_id"], temporary=False, mode="always")
    replies = {}

    async def delegate_root(options):
        options["on_event"]("usage.update", {"run_total_tokens": 2})
        replies["raíz"] = await options["on_tool_call"](
            "agents_delegate", delegation_to("hijo", steps=8))
        options["on_event"]("usage.final", {"run_total_tokens": 2})
        return "RESPUESTA SINTÉTICA RAÍZ 3182"

    async def delegate_child(options):
        options["on_event"]("usage.update", {"run_total_tokens": 3})
        replies["hijo"] = await options["on_tool_call"](
            "agents_delegate", delegation_to("nieto", steps=3))
        options["on_event"]("usage.final", {"run_total_tokens": 3})
        return "RESPUESTA SINTÉTICA HIJO 6174"

    async def leaf(options):
        await options["on_tool_call"]("workspace_write", leaf_write)
        options["on_event"]("usage.final", {"run_total_tokens": 1})
        return "RESPUESTA SINTÉTICA NIETO 9431"

    offers = install_peer(peer, {"raíz": delegate_root, "hijo": delegate_child, "nieto": leaf})
    run_id = (await client.call("runs.start", {**ref, "message": "raíz"}))["run_id"]
    root_approval = await pending_approval(client, ref, run_id)
    assert root_approval["tool_name"] == "agents_delegate" and len(peer.calls) == 1
    assert await decide(client, ref, root_approval) == {"accepted": True}
    root = await read_goal(client, ref, await goal_with_child(client, ref, run_id))
    child = child_ref(root)
    child_run = root["children"][0]["run_id"]
    child_approval = await pending_approval(client, child, child_run)
    assert child_approval["tool_name"] == "agents_delegate" and len(peer.calls) == 2
    assert "background" not in offers["hijo"]["agents_delegate"]["inputSchema"]["properties"]
    assert await decide(client, ref, child_approval) == {"accepted": False}
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**child,
            "approval_id": child_approval["approval_id"], "digest": child_approval["digest"],
            "allow": True, "remember": "session"})
    assert await decide(client, child, child_approval) == {"accepted": True}
    nested = await goal_with_child(client, child, child_run)
    [route] = (await read_goal(client, ref, root))["approval_descendants"]
    grandchild = {"session_id": route["session_id"], "temporary": root["temporary"]}
    grandchild_run = route["run_id"]
    assert route["parent_run_id"] == child_run
    assert grandchild == child_ref(nested) and grandchild_run == nested["children"][0]["run_id"]
    leaf_approval = await pending_approval(client, grandchild, grandchild_run)
    assert leaf_approval["tool_name"] == "workspace_write"
    assert leaf_approval["arguments"] == leaf_write
    assert await decide(client, child, leaf_approval) == {"accepted": False}
    assert "agents_delegate" not in offers["nieto"]
    assert all(row["thread_id"] is None for row in peer.calls)
    assert all(not row["history"] for row in peer.calls)
    path = Path(workspace["path"]) / leaf_write["path"]
    assert not path.exists()
    assert await decide(client, grandchild, leaf_approval) == {"accepted": True}
    root_receipt = await settle(client, ref, run_id)
    child_receipt = await settle(client, child, child_run)
    leaf_receipt = await settle(client, grandchild, grandchild_run)
    assert all(row["status"] == "completed" for row in (root_receipt, child_receipt, leaf_receipt))
    assert root_receipt["action_receipts"][0]["succeeded"]
    assert child_receipt["action_receipts"][0]["succeeded"]
    assert leaf_receipt["action_receipts"][0]["verified"]
    assert path.read_text() == leaf_write["text"]
    assert not (await read_goal(client, ref, root))["approval_descendants"]
    assert not service._delegated_child_runs
    budgets = [(await client.call("product.snapshot", target))["budget"]
               for target in (ref, child, grandchild)]
    assert budgets[0]["actual_tokens"] == 6
    root_budget, child_budget, leaf_budget = [row["reservations"][0] for row in budgets]
    assert child_budget["parent_reservation_id"] == root_budget["reservation_id"]
    assert leaf_budget["parent_reservation_id"] == child_budget["reservation_id"]
    reserved = [row["reserved_tokens"] for row in (root_budget, child_budget, leaf_budget)]
    assert reserved == [30, 28, 25]

    await client.aclose()
    await service.aclose()
    reopened_peer = ProductPeer()
    reopened = JarvisService(service.directory, reopened_peer,
                             bootstrap_public_key=identity.public_key)
    reopened_peer.service = reopened
    try:
        await reopened.start()
        async with LocalRpcClient(service.directory, identity=identity) as owner:
            await initialize(owner)
            for target, receipt, approval, answer in (
                (ref, root_receipt, root_approval, "RESPUESTA SINTÉTICA RAÍZ 3182"),
                (child, child_receipt, child_approval, "RESPUESTA SINTÉTICA HIJO 6174"),
                (grandchild, leaf_receipt, leaf_approval, "RESPUESTA SINTÉTICA NIETO 9431"),
            ):
                assert await settle(owner, target, receipt["run_id"]) == receipt
                assert (receipt["answer"], receipt["answer_source"]) == (answer, "model")
                assert receipt["cleanup_confirmed"]
                events = (await owner.call("events.poll", {
                    **target, "run_id": receipt["run_id"],
                }))["events"]
                assert [row["payload"] for row in events
                        if row["kind"] == "approval.decision_recorded"] == [{
                    "approval_id": approval["approval_id"], "accepted": True,
                    "approver_client_id": identity.client_id,
                }]
            for target, goal, name, source, descendant, downstream in (
                (ref, root, "raíz", root_receipt, child, child_receipt),
                (child, nested, "hijo", child_receipt, grandchild, leaf_receipt),
            ):
                result = await read_goal(owner, target, goal)
                assert result["settled"] and not result["permits_replay"]
                assert result["parent_run_id"] == source["run_id"]
                assert result["approval_descendants"] == []
                payload = model_tool_output(replies[name])
                assert payload["goal_id"] == result["goal_id"]
                assert payload["parent_run_id"] == result["parent_run_id"]
                [observed] = result["children"]
                assert payload["children"] == [observed]
                assert (observed["session_id"], observed["run_id"]) == (
                    descendant["session_id"], downstream["run_id"])
                assert observed["answer"] == downstream["answer"]
                assert observed["answer_source"] == "model"
                assert observed["answer_sha256"] == hashlib.sha256(
                    downstream["answer"].encode()).hexdigest()
                [delegation_receipt] = source["action_receipts"]
                assert not delegation_receipt["verified"]
                raw = json.loads(replies[name]["contentItems"][0]["text"])["output"]
                assert delegation_receipt["output_sha256"] == hashlib.sha256(
                    raw.encode()).hexdigest()
            assert not reopened_peer.calls
    finally:
        await reopened.aclose()


@pytest.mark.parametrize("reason", ["budget", "background", "denied"])
async def test_recursive_delegation_refuses_unapproved_or_out_of_envelope_work(
        product_connection, reason):
    _, client, peer, _, _, _ = product_connection
    await initialize(client)
    ref = await new_session(client)
    invalid = delegation_to("no debe ejecutarse", steps=3 if reason == "budget" else 1,
                            background=reason == "background")

    async def child_script(options):
        await options["on_tool_call"]("agents_delegate", invalid)

    install_peer(peer, {"hijo limitado": child_script})
    root = await start_manual(client, ref, delegation_to("hijo limitado", steps=4))
    root = await goal_with_child(client, ref, root["parent_run_id"])
    child = child_ref(root)
    child_run = root["children"][0]["run_id"]
    review = await pending_approval(client, child, child_run)
    assert await client.call("approvals.decide", {**child, "approval_id": review["approval_id"],
        "digest": review["digest"], "allow": reason != "denied"}) == {"accepted": True}
    receipt = await settle(client, child, child_run)
    await settle(client, ref, root["parent_run_id"])
    assert [row["message"] for row in peer.calls] == ["hijo limitado"]
    assert (await client.call("delegations.list", child))["goals"] == []
    if reason == "denied":
        assert receipt["error"] == "approval_denied"
    else:
        error = ("delegation_nested_budget_unavailable" if reason == "budget"
                 else "delegation_nested_unavailable")
        assert receipt["action_receipts"][0]["error"] == error
        assert receipt["action_receipts"][0]["effect_status"] == "known"


@pytest.mark.parametrize("temporary", [True, False], ids=["temporary", "shared"])
async def test_recursive_tool_is_not_offered_outside_private_durable_owner_lineage(
        product_connection, temporary):
    service, client, peer, _, _, clients = product_connection
    workspace = (await initialize(client, temporary=temporary))["workspaces"][0]
    ref = await new_session(client, temporary=temporary, workspace_id=workspace["workspace_id"])
    if not temporary:
        collaborator = ClientIdentity.generate()
        review = await client.call("clients.review", {"public_key": collaborator.public_key,
            "scope": "owner", "expected_revision": 1})
        await client.call("clients.admit", {key: review[key]
                                           for key in ("review_id", "review_digest")})
        other = LocalRpcClient(service.directory, identity=collaborator)
        clients.append(other)
        await other.connect()
        await coordinate(client, ref, "session.member", {"member_id": collaborator.client_id,
            "role": "read", "expected_revision": 1})
    offers = install_peer(peer, {})
    root = await start_manual(client, ref, delegation_to("hijo restringido", steps=6))
    await settle(client, ref, root["parent_run_id"])
    assert "agents_delegate" not in offers["hijo restringido"]
    assert (await read_goal(client, ref, root))["approval_descendants"] == []


@pytest.mark.parametrize("stop", ["cancel", "deadline", "subagents"])
async def test_root_cancels_recursive_tree_and_waits_for_leaf_cleanup(product_connection, stop):
    service, client, peer, _, _, _ = product_connection
    await initialize(client)
    ref = await new_session(client)
    leaf_entered, leaf_cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def child_script(options):
        await options["on_tool_call"]("agents_delegate", delegation_to("nieto ocupado", steps=2,
                                                                       timeout=60))

    async def leaf_script(_options):
        leaf_entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            leaf_cleaning.set()
            await release.wait()

    install_peer(peer, {"hijo ocupado": child_script, "nieto ocupado": leaf_script})
    try:
        timeout = 3 if stop == "deadline" else 20
        spec = delegation_to("hijo ocupado", steps=6, timeout=timeout,
                             background=stop == "subagents")
        if stop == "subagents":
            prompt = "Delegación de prueba en segundo plano"
            peer.scoped_calls[prompt] = [("agents_delegate", spec)]
            launch = (await client.call("runs.start", {**ref, "message": prompt}))["run_id"]
            approval = await pending_approval(client, ref, launch)
            assert approval["arguments"] == spec
            assert (await decide(client, ref, approval))["accepted"]
            assert (await settle(client, ref, launch))["status"] == "completed"
            [reply] = peer.scoped_outputs[prompt]
            started = model_tool_output(reply)
            assert started["background"] and started["parent_run_id"] != launch
        else:
            started = await start_manual(client, ref, spec)
        root_run = started["parent_run_id"]
        root = await goal_with_child(client, ref, root_run)
        child = child_ref(root)
        child_run = root["children"][0]["run_id"]
        await decide(client, child, await pending_approval(client, child, child_run))
        nested = await goal_with_child(client, child, child_run)
        grandchild = child_ref(nested)
        grandchild_run = nested["children"][0]["run_id"]
        await asyncio.wait_for(leaf_entered.wait(), 2)
        assert service._handles[child_run].deadline == service._handles[grandchild_run].deadline
        if stop == "cancel":
            result = await client.call("delegations.cancel", {
                **ref, "parent_run_id": root_run, "goal_id": root["goal_id"],
            })
            assert result["accepted"]
        if stop == "subagents":
            arguments = {"action": "stop", "goal_id": root["goal_id"],
                         "parent_run_id": root_run, "child_run_id": child_run}
            prompt = "Cancelación de prueba desde la raíz"
            peer.scoped_calls[prompt] = [("subagents", arguments)]
            control = (await client.call("runs.start", {**ref, "message": prompt}))["run_id"]
            approval = await pending_approval(client, ref, control)
            assert approval["tool_name"] == "subagents" and approval["arguments"] == arguments
            assert not leaf_cleaning.is_set()
            assert (await decide(client, ref, approval))["accepted"]
            control_receipt = await settle(client, ref, control)
            assert control_receipt["status"] == "completed"
            [receipt] = control_receipt["action_receipts"]
            assert json.loads(receipt["output"]) == {
                **arguments, "status": "cancellation_requested", "permits_replay": False,
            }
        await asyncio.wait_for(leaf_cleaning.wait(), 5)
        assert not (await read_goal(client, ref, root))["settled"]
        assert not (await read_goal(client, child, nested))["settled"]
        if stop != "subagents":
            with pytest.raises(RpcError):
                await client.call("runs.start", {**ref, "message": "no adelantar limpieza"})
    finally:
        release.set()
    root_receipt = await settle(client, ref, root_run)
    child_receipt = await settle(client, child, child_run)
    leaf_receipt = await settle(client, grandchild, grandchild_run)
    assert root_receipt["status"] == ("cancelled" if stop == "cancel" else "failed")
    assert child_receipt["status"] in {"cancelled", "failed"}
    assert leaf_receipt["status"] in {"cancelled", "failed"}
    assert all(row["cleanup_confirmed"] for row in (root_receipt, child_receipt, leaf_receipt))
    root_final = await read_goal(client, ref, root)
    nested_final = await read_goal(client, child, nested)
    assert root_final["settled"] and nested_final["settled"]
    assert not root_final["permits_replay"] and not nested_final["permits_replay"]
    assert (root_final["children"][0]["run_id"], root_final["children"][0]["status"]) == (
        child_run, child_receipt["status"])
    assert (nested_final["children"][0]["run_id"], nested_final["children"][0]["status"]) == (
        grandchild_run, leaf_receipt["status"])
    assert [call["message"] for call in peer.calls].count("nieto ocupado") == 1
    assert not service._delegated_child_runs


async def test_missing_grandchild_receipt_keeps_the_branch_unknown_without_replay(
        product_connection, monkeypatch):
    service, client, peer, _, _, _ = product_connection
    workspace = (await initialize(client))["workspaces"][0]
    ref = await new_session(client, workspace_id=workspace["workspace_id"])
    destination = Path(workspace["path"]) / "recibo-incierto.txt"

    async def child_script(options):
        await options["on_tool_call"]("agents_delegate", delegation_to("nieto incierto", steps=3))

    async def leaf_script(options):
        await options["on_tool_call"]("workspace_write", {
            "path": destination.name, "text": "EFECTO SINTÉTICO 7319",
        })

    install_peer(peer, {"hijo incierto": child_script, "nieto incierto": leaf_script})
    request = {**ref, "request_id": uuid4().hex, **delegation_to("hijo incierto", steps=7)}
    started = (await client.call("delegations.start", request))["goal"]
    root = await goal_with_child(client, ref, started["parent_run_id"])
    child, child_run = child_ref(root), root["children"][0]["run_id"]
    await decide(client, child, await pending_approval(client, child, child_run))
    nested = await goal_with_child(client, child, child_run)
    leaf, leaf_run = child_ref(nested), nested["children"][0]["run_id"]
    approval = await pending_approval(client, leaf, leaf_run)
    finish = service.store.finish_run

    def lose_leaf_receipt(ref, run_id, **options):
        if run_id == leaf_run:
            raise StateError("synthetic_grandchild_receipt_lost")
        return finish(ref, run_id, **options)

    monkeypatch.setattr(service.store, "finish_run", lose_leaf_receipt)
    await decide(client, leaf, approval)
    result = await settle(client, ref, root["parent_run_id"])
    assert result["status"] == "failed" and result["outcome"] == "unknown"
    nested_result = await read_goal(client, child, nested)
    assert nested_result["status"] == "failed" and not nested_result["settled"]
    assert nested_result["error_code"] == "coordination_child_receipt_unconfirmed"
    child_result = await settle(client, child, child_run)
    assert child_result["action_receipts"][0]["effect_status"] == "unknown"
    assert (await read_goal(client, ref, root))["children"][0]["unknown_effects"]
    assert not service._delegated_child_runs and not service._active_goals
    retry = (await client.call("delegations.start", request))["goal"]
    assert retry["goal_id"] == started["goal_id"] and not retry["permits_replay"]
    assert destination.read_text() == "EFECTO SINTÉTICO 7319"
    assert [row["message"] for row in peer.calls] == ["hijo incierto", "nieto incierto"]
