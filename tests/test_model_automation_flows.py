"""Private reviewed sequences over signed IPC and a synthetic model."""

import asyncio
import json
from uuid import uuid4

import pytest
from test_model_automations import _change, _propose, _read
from test_product_service import (
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_service_automation_events import activate
from test_service_management import start_scheduler, synthetic_decision

from jarvis_core.automation_continuations import _validate
from jarvis_core.automation_flows import (
    AutomationFlowError,
    AutomationFlowStore,
    disarm_automation_document,
)
from jarvis_core.protocol import RpcError
from jarvis_core.scheduler import DispatchResult
from jarvis_core.state import SessionRef
from jarvis_core.tools import ToolError

_STEPS = [{"prompt": "Marca A-47 inicial", "pause_after": True},
          {"prompt": "Marca A-47 final", "pause_after": False}]
_PLAN = {"action": "flow_create", "title": "Plan privado", "enabled": True, "steps": _STEPS}


def _control(row, action):
    args = {"flow_id": row["flow_id"], "expected_revision": row["revision"],
            "expected_title": row["title"], "action": action}
    if action in {"flow_update", "flow_resume"}:
        args["steps"] = row["steps"]
    return args


async def _until(service, flow_id, status):
    async with asyncio.timeout(8):
        while True:
            row = service.automation_flows.get_flow(flow_id)
            if row["status"] == status:
                return row
            assert row["status"] in {"queued", "running"}, row
            await asyncio.sleep(0.01)


async def test_flow_in_same_chat_pauses_edits_and_resumes_once(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref, other = await new_session(client), await new_session(client)
    await start_scheduler(client)
    await _change(client, peer, ref, _PLAN, expected_error="automation_runner_not_active")
    await activate(client)
    await _change(client, peer, ref, _PLAN, allow=False)
    assert not service.automation_flows.list_flows()
    original, offered = peer.chat, {}

    async def observe(message, **options):
        offered[message] = {tool["name"] for tool in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = observe
    row = (await _change(client, peer, ref, _PLAN))["flow"]
    identity = row["flow_id"]
    first = await _until(service, identity, "paused")
    assert first["cursor"] == 1 and len(first["receipts"]) == 1
    assert "automations" not in offered[_STEPS[0]["prompt"]]
    assert not (await client.call("automation.list"))["flows"]
    assert not model_tool_output(await _read(client, peer, other, "flow_list"))["flows"]
    wrong = await _read(client, peer, other, "flow_get", flow_id=identity)
    assert not wrong["success"] and _PLAN["title"] not in json.dumps(wrong)
    brief = model_tool_output(await _read(client, peer, ref, "flow_list"))
    assert brief["flows"][0]["flow_id"] == identity and "prompt" not in json.dumps(brief)
    details = model_tool_output(await _read(client, peer, ref, "flow_get", flow_id=identity))
    assert details["flow"]["steps"] == _STEPS
    resume = _control(first, "flow_resume")
    await _change(client, peer, other, resume, expected_error="automation_not_found")
    await _change(client, peer, ref, resume, allow=False)
    updated = [_STEPS[0], {"prompt": "Último paso revisado", "pause_after": False}]
    await _change(client, peer, ref, dict(resume, steps=updated),
                  expected_error="automation_revision_conflict")
    await _change(client, peer, ref, dict(_control(first, "flow_update"), steps=updated))
    await _change(client, peer, ref, resume, expected_error="automation_revision_conflict")
    revised = service.automation_flows.get_flow(identity)
    await _change(client, peer, ref, _control(revised, "flow_resume"))
    final = await _until(service, identity, "completed")
    assert final["cursor"] == 2 and len(final["receipts"]) == 2
    for run_id in final["run_ids"]:
        assert service.store.session_for_run(run_id) == SessionRef(ref["session_id"])
    messages = [call["message"] for call in peer.calls]
    assert messages.count(_STEPS[0]["prompt"]) == messages.count(updated[1]["prompt"]) == 1
    assert _STEPS[1]["prompt"] not in messages
    await _change(client, peer, ref, _control(final, "flow_resume"),
                  expected_error="automation_flow_terminal")


async def test_cancel_paused_flow_by_approved_revision_only(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    paused = (await _change(client, peer, ref, dict(_PLAN, enabled=False)))["flow"]
    cancel = _control(paused, "flow_cancel")
    await _change(client, peer, ref, dict(cancel, expected_title="otra"),
                  expected_error="automation_revision_conflict")
    await _change(client, peer, ref, cancel, allow=False)
    result = await _change(client, peer, ref, cancel)
    assert result["flow"]["status"] == "cancelled"
    assert not service.automation_flows.get_flow(paused["flow_id"])["run_ids"]


@pytest.mark.parametrize(("resume", "cancel"), [(False, True), (True, True), (True, False)])
async def test_delayed_plan_requires_its_successful_origin(
        product_connection, monkeypatch, resume, cancel):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    await activate(client)
    arguments = _PLAN
    if resume:
        paused = (await _change(client, peer, ref, dict(_PLAN, enabled=False)))["flow"]
        arguments = _control(service.automation_flows.get_flow(paused["flow_id"]), "flow_resume")

    # Hold the runner until the original handle has left the in-memory map.
    store = service.automation_flows._resource
    claim_next = store.claim_next
    blocked = True
    monkeypatch.setattr(store, "claim_next", lambda: None if blocked else claim_next())
    original = peer.chat
    origin = "Activar plan con ejecutor ocupado"

    async def hold_after_activation(message, **options):
        output = await original(message, **options)
        if message == origin:
            peer.hold_entered.set()
            await peer.hold_release.wait()
        return output

    peer.chat = hold_after_activation
    run_id, review = await _propose(client, peer, ref, origin, arguments)
    assert (await synthetic_decision(client, ref, review))["accepted"]
    await asyncio.wait_for(peer.hold_entered.wait(), timeout=5)
    [queued] = service.automation_flows.list_flows()
    assert queued["status"] == "queued" and queued["activation"]["run_id"] == run_id
    if cancel:
        assert (await client.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
        receipt = await settle(client, ref, run_id)
        assert receipt["status"] == "cancelled" and receipt["outcome"] == "unknown"
    else:
        peer.hold_release.set()
        receipt = await settle(client, ref, run_id)
        assert receipt["status"] == "completed" and receipt["outcome"] == "known"
        [action] = receipt["action_receipts"]
        assert action["operation_id"] == queued["activation"]["operation_id"]
        # A successful run must not vouch for a different operation.
        store._change(lambda data: data["flows"][0]["activation"].update(operation_id=uuid4().hex))
    async with asyncio.timeout(5):
        while run_id in service._handles:
            await asyncio.sleep(0.01)
    blocked = False
    service.automation_runner.wake()
    failed = await _until(service, queued["flow_id"], "failed")
    assert failed["error_code"] == "automation_claim_unavailable"
    assert not failed["run_ids"] and not failed["cursor"]
    assert _STEPS[0]["prompt"] not in [call["message"] for call in peer.calls]


async def test_flow_step_announces_and_enforces_one_time_permission(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    await activate(client)
    args = {"path": "paso.txt", "text": "Revisión sintética"}
    peer.scoped_calls[_STEPS[0]["prompt"]] = [("workspace_write", args)]
    row = (await _change(client, peer, ref, _PLAN))["flow"]
    async with asyncio.timeout(5):
        while not (active := service.automation_flows.get_flow(row["flow_id"]))["claim_run_id"]:
            await asyncio.sleep(0.01)
    review = await pending_approval(client, ref, active["claim_run_id"])
    assert review["tool_name"] == "workspace_write" and review["requires_fresh_approval"] is True
    for mode in ("session", "always"):
        with pytest.raises(RpcError) as error:
            await client.call("approvals.decide", {
                **ref, "approval_id": review["approval_id"], "digest": review["digest"],
                "allow": True, "remember": mode,
            })
        assert error.value.code == -32602
    assert (await synthetic_decision(client, ref, review, allow=False))["accepted"]
    failed = await _until(service, row["flow_id"], "failed")
    assert failed["error_code"] == "automation_step_denied"
    assert not (service._workspace_path / args["path"]).exists()

    # The same tool outside a sequence still supports a remembered decision.
    peer.scoped_calls["Escribir directamente"] = [("workspace_write", args)]
    run = await client.call("runs.start", {**ref, "message": "Escribir directamente"})
    direct = await pending_approval(client, ref, run["run_id"])
    assert direct["requires_fresh_approval"] is False
    assert (await synthetic_decision(client, ref, direct, allow=False))["accepted"]
    await settle(client, ref, run["run_id"])


@pytest.mark.parametrize("steps", [
    [], [_STEPS[0]], [_STEPS[0], _STEPS[0]], [*_STEPS, {"prompt": "x", "pause_after": 1}],
    [dict(_STEPS[0], prompt="é" * 4000), _STEPS[1]], [dict(_STEPS[0], command="x"), _STEPS[1]],
])
def test_invalid_flow_rejected_before_confirmation(steps):
    with pytest.raises(ToolError):
        _validate(dict(_PLAN, steps=steps))


def test_chat_flow_store_durable_and_invisible_to_hook_controls(tmp_path):
    store = AutomationFlowStore(tmp_path.resolve() / "profile" / "automation.json")
    target = {"session_id": uuid4().hex, "workspace_id": uuid4().hex, "owner_id": "a" * 64,
              "security_generation": 0, "agent_revision": 1}
    chat = target, "jarvis", "b" * 64
    event = uuid4().hex
    plan = dict(title="Plan", agent_id="jarvis", workspace_id=chat[2], target=target,
                steps=_STEPS, enabled=True,
                activation={"run_id": uuid4().hex, "operation_id": event})
    row = store.create_chat_flow(**plan)
    key = row["flow_id"]
    with pytest.raises(AutomationFlowError, match="automation_event_conflict"):
        store.create_chat_flow(**plan)
    with pytest.raises(AutomationFlowError, match="automation_not_found"):
        store.cancel(key, 1)
    with pytest.raises(AutomationFlowError, match="automation_event_invalid"):
        store.emit("manual", event, target, source="chat")
    row = store.control_chat_flow(key, 1, "pause", chat=chat)
    assert row["status"] == "paused" and store.claim_next() is None

    def resume(revision):
        activation = {"run_id": uuid4().hex, "operation_id": uuid4().hex}
        result = store.control_chat_flow(key, revision, "resume", chat=chat, steps=_STEPS,
                                         activation=activation)
        assert result["activation"] == activation and result["event_id"] == event
        return activation

    with pytest.raises(AutomationFlowError, match="automation_activation_invalid"):
        store.control_chat_flow(key, 2, "resume", chat=chat, steps=_STEPS)
    origin = resume(2)
    first = store.claim_next()
    assert first.activation == origin
    row = store.finish_step(first, DispatchResult(uuid4().hex))
    assert row["cursor"] == 1
    store = AutomationFlowStore(store.document.path)
    assert store.get_flow(key) == row and store.claim_next() is None
    with pytest.raises(AutomationFlowError, match="automation_completed_steps_fixed"):
        store.control_chat_flow(key, row["revision"], "update", chat=chat,
                                steps=[dict(_STEPS[0], prompt="otro"), _STEPS[1]])
    resume(row["revision"])
    assert store.recover_unfinished() == 1
    row = store.get_flow(key)
    assert row["status"] == "paused" and row["error_code"] == "automation_restart_paused"
    # Simulate stored v1 plans from before activation receipts were recorded.
    store._change(lambda data: data["flows"][0].pop("activation"))
    data = store.document.read()
    assert disarm_automation_document(data)["flows"][0]["status"] == "interrupted"
    resume(row["revision"])
    second = store.claim_next()
    running = store.get_flow(key)
    stopped = store.control_chat_flow(key, running["revision"], "cancel", chat=chat)
    assert stopped["outcome"] == "unknown"
    assert store.finish_step(second, DispatchResult(uuid4().hex)) == stopped
    assert store.claim_next() is None
