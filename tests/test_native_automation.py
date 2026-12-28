"""Broker authority, exact dispatch and uncertainty; native peers here are synthetic."""
import asyncio
import base64
import hashlib
import json
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_product_service import new_session, pending_approval, settle
from test_product_service import product_connection as product_connection

from jarvis_core.automation_permissions import AutomationPermissions
from jarvis_core.native_automation import NativeAutomationBroker
from jarvis_core.native_tools import NativeAutomationTools
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef
from jarvis_core.tools import ApprovalAuthority, ToolCatalog, ToolError, current_tool_operation
from jarvis_core.workspace import WorkspaceTools

OWNER = "a" * 64
OTHER = "b" * 64
HOST = "c" * 32
BROWSER = {"url": "https://example.com/fixture"}
_BROWSER_TARGET = {"tab_id": "1" * 32, "expected_origin": "https://example.com",
                   "snapshot_id": "2" * 32}
_RELAY_TARGET = {"target_id": "3" * 32, "expected_origin": "https://example.com"}
_BROWSER_DESTINATION = {"tab_id": "1" * 32, "expected_origin": "https://example.com",
                        "url": "https://example.com/next"}
_UPLOAD_PAYLOAD = b"SYNTHETIC ATTACHMENT 7392\x00\xff"
_BATCH_ARGS = {**_BROWSER_TARGET, "actions": [
    {"ref": "r1", "action": "fill", "text": "Marcador de prueba"},
    {"ref": "r2", "action": "click"},
]}
_DIALOG_ARGS = {**_BROWSER_TARGET, "ref": "r3", "dialog_type": "confirm",
                "expected_message": "¿Confirmar prueba?", "accept": False}
_DIALOG_PROMPT_ARGS = {**_DIALOG_ARGS, "dialog_type": "prompt", "accept": True,
                       "expected_message": "¿Valor sintético?", "prompt_text": "VALOR CDP 7319"}
_DESKTOP_TARGET = {
    "target": {"bundle_id": "com.jarvis.fixture", "pid": 7319, "launch_id": "e" * 64},
    "window_ref": "f" * 64,
}
_RECORDING_ID = "1" * 32
_RECORD_CHAT = "2" * 32
_PLAN_DIGEST = "a" * 64
_PLAN = [
    {"action": "set_value", "element": "Campo sintético", "value": "VALOR EXACTO 7319"},
    {"action": "press", "element": "Aplicar", "verify_element": "Estado",
     "expected_value": "Aplicado"},
]
_REPLAY = {**_DESKTOP_TARGET, "action": "replay", "recording_id": _RECORDING_ID,
           "plan_digest": _PLAN_DIGEST, "plan": _PLAN}
_RECORD_STEP = {
    **_DESKTOP_TARGET, "recording_id": _RECORDING_ID, "snapshot_id": "snapshot-fixture",
    "ref": "ref-fixture", "action": "set_value", "value": "VALOR EXACTO 7319",
}


@contextmanager
def client(identity=OWNER):
    token = authenticated_client.set(identity)
    try:
        yield
    finally:
        authenticated_client.reset(token)


@pytest.fixture
async def native(tmp_path):
    profile = tmp_path.resolve() / "profile"
    profile.mkdir(mode=0o700)
    root = tmp_path.resolve() / "workspace"
    root.mkdir(mode=0o700)
    owners, active, clock = {OWNER}, [True], [100.0]
    def owner(identity):
        if identity not in owners:
            raise RpcError(-32003, "synthetic owner denied")
    def guard(_run):
        if not active[0]:
            raise ToolError("synthetic_run_revoked")
    broker = NativeAutomationBroker(clock=lambda: clock[0], assert_owner=owner)
    permissions = AutomationPermissions(profile)
    workspace = WorkspaceTools(root)
    tools = NativeAutomationTools(broker, scope=lambda: (
        current_tool_operation().session_id, current_tool_operation().run_id,
    ), guard=guard, permissions=permissions, workspace=lambda: workspace,
        recording_ref=lambda _: SessionRef(current_tool_operation().session_id))
    authority = ApprovalAuthority(ttl=4)
    catalog = ToolCatalog(tools.definitions(), tools.specs(), authority=authority)
    with client():
        await broker.attach({"host_id": HOST, "capabilities": ["desktop", "browser"]})
    value = SimpleNamespace(broker=broker, permissions=permissions, workspace=workspace,
        tools=tools, authority=authority, catalog=catalog, owners=owners, active=active,
        clock=clock, root=root, pending=[])
    try:
        yield value
    finally:
        for row in broker.work.values():
            row.cancellation.set()
            row.unresolved = False
            if not row.future.done():
                row.future.set_result(broker._unknown("synthetic_fixture_cleanup"))
        await asyncio.gather(*value.pending, return_exceptions=True)
        await authority.close()
        await broker.aclose()


async def begin(native, name="browser_open", args=None, *, allow=True, session="native-chat",
                before_decision=None, run_id=None):
    cancellation = asyncio.Event()
    task = asyncio.create_task(native.catalog.execute(name, args or BROWSER,
        session_id=session, run_id=run_id or uuid4().hex, cancellation=cancellation))
    native.pending.append(task)
    async with asyncio.timeout(3):
        while not task.done() and not native.authority.list_pending():
            await asyncio.sleep(0)
        if native.authority.list_pending():
            view = native.authority.list_pending()[0]
            if before_decision is not None:
                before_decision(view)
            native.authority.decide(view.approval_id, allow)
        if allow:
            while not task.done() and not any(not row.future.done()
                                              for row in native.broker.work.values()):
                await asyncio.sleep(0)
    with client():
        polled = await native.broker.poll({"host_id": HOST})
    work = next((row for row in polled["tasks"] if
                 native.broker.work[row["operation_id"]].session_id == session), None)
    return task, cancellation, work


def request(work):
    return {"host_id": HOST, **{k: work[k] for k in ("operation_id", "nonce", "digest")}}


async def claim(native, work):
    with client():
        return await native.broker.claim(request(work))


async def finish(native, work, result=None):
    result = result if result is not None else {
        "succeeded": True, "verified": False, "effect_status": "known", "tab_id": "fixture-tab",
    }
    with client():
        return await native.broker.complete({**request(work), "result": result})


async def test_approval_is_required_and_direct_callback_cannot_enqueue(native):
    task, _, work = await begin(native, allow=False)
    assert (await task).error == "approval_denied" and work is None
    with pytest.raises(ToolError, match="authority_required"):
        await native.tools.execute("browser_open", BROWSER, asyncio.Event())
    assert not native.broker.work


async def test_relay_attach_signs_service_session_without_exposing_pairing(native):
    session = uuid4().hex

    def exact_review(review):
        assert review.tool_name == "browser_attach_relay"
        assert json.loads(review.arguments_json) == _RELAY_TARGET

    with client():
        denied, _, work = await begin(native, "browser_attach_relay", _RELAY_TARGET, allow=False)
        assert work is None and (await denied).error == "approval_denied"
        task, _, work = await begin(native, "browser_attach_relay", _RELAY_TARGET,
                                    session=session, before_decision=exact_review)
    assert work["arguments"] == {
        **_RELAY_TARGET, "browser_session_id": session, "operation_id": work["operation_id"],
    }
    assert json.loads(work["payload_json"])["arguments"] == work["arguments"]
    assert (await claim(native, work))["claimed"]
    await finish(native, work)
    assert (await task).succeeded


@pytest.mark.parametrize("override", [
    {"target_id": "not-an-invitation"},
    {"expected_origin": "https://example.com/private"},
    {"browser_session_id": "4" * 32},
    {"code": "5" * 64},
    {"endpoint": "ws://127.0.0.1:1234"},
])
async def test_relay_attach_rejects_model_supplied_transport_and_scope(native, override):
    with client():
        task, _, work = await begin(native, "browser_attach_relay", _RELAY_TARGET | override)
    assert work is None and (await task).error == "invalid_tool_arguments"
    assert not native.authority.list_pending()


async def test_exact_claim_check_receipt_and_one_shot_dispatch(native):
    task, _, work = await begin(native)
    payload = json.loads(work["payload_json"])
    assert payload == {"command": "browser_open", "arguments": work["arguments"]}
    assert hashlib.sha256(work["payload_json"].encode()).hexdigest() == work["digest"]
    assert work["arguments"]["operation_id"] == work["operation_id"]
    assert (await claim(native, work))["claimed"] is True
    with client():
        assert (await native.broker.check(request(work)))["checked"] is True
        with pytest.raises(RpcError):
            await native.broker.claim(request(work))
    completed = await finish(native, work)
    result = await task
    assert result.succeeded and result.operation_id == work["operation_id"]
    assert completed["permits_replay"] is False and not native.broker.blockers
    assert (await finish(native, work))["result_sha256"] == completed["result_sha256"]
    with client():
        with pytest.raises(RpcError):
            await native.broker.complete({**request(work), "result": {
                "succeeded": False, "verified": False, "effect_status": "unknown",
                "error": "changed",
            }})


@pytest.mark.parametrize("field", ["host_id", "nonce", "digest", "operation_id"])
async def test_mismatched_identity_cannot_claim_or_check(native, field):
    task, _, work = await begin(native)
    bad = {**request(work), field: "f" * len(request(work)[field])}
    with client():
        with pytest.raises(RpcError):
            await native.broker.claim(bad)
    assert not native.broker.work[work["operation_id"]].claimed
    await claim(native, work)
    with client():
        with pytest.raises(RpcError):
            await native.broker.check(bad)
    await finish(native, work)
    assert (await task).succeeded


async def test_another_owner_cannot_take_or_complete_this_workers_operation(native):
    native.owners.add(OTHER)
    task, _, work = await begin(native)
    with client(OTHER):
        for handler, args in [
            (native.broker.poll, {"host_id": HOST}),
            (native.broker.claim, request(work)),
            (native.broker.attach, {"host_id": "d" * 32, "capabilities": ["browser"]}),
        ]:
            with pytest.raises(RpcError):
                await handler(args)
    await claim(native, work)
    with client(OTHER):
        with pytest.raises(RpcError):
            await native.broker.complete({**request(work), "result": {
                "succeeded": True, "verified": False, "effect_status": "known",
            }})
    await finish(native, work)
    assert (await task).succeeded


async def test_client_revocation_is_checked_again_before_native_effect(native):
    task, _, work = await begin(native)
    await claim(native, work)
    native.owners.remove(OWNER)
    with client():
        with pytest.raises(RpcError):
            await native.broker.check(request(work))
    native.owners.add(OWNER)
    native.active[0] = False
    with client():
        with pytest.raises(RpcError):
            await native.broker.check(request(work))
    assert native.broker.work[work["operation_id"]].cancelled
    await finish(native, work, native.broker._unknown("cancelled_before_effect"))
    assert not (await task).succeeded


async def test_permission_revocation_only_cancels_selected_native_runs(native):
    first, second = uuid4().hex, uuid4().hex
    task, _, work = await begin(native, run_id=first)
    native.broker.cancel_runs({second})
    assert (await claim(native, work))["claimed"]
    await finish(native, work)
    assert (await task).succeeded

    task, _, work = await begin(native, run_id=second)
    native.broker.cancel_runs({second})
    with pytest.raises(RpcError):
        await claim(native, work)
    receipt = await task
    assert not receipt.succeeded and receipt.effect_status == "known"


async def test_exact_authority_revoke_prevents_dispatch_after_worker_claim(native):
    task, _, work = await begin(native)
    await claim(native, work)
    native.authority.revoke("native-chat")
    with client():
        with pytest.raises(RpcError):
            await native.broker.check(request(work))
    await finish(native, work, native.broker._unknown("revoked_cleanup"))
    reply = await task
    assert not reply.succeeded and reply.effect_status == "unknown"


async def test_cancel_before_claim_returns_no_dispatch_and_disallows_late_claim(native):
    task, cancellation, work = await begin(native)
    cancellation.set()
    with client():
        await native.broker.poll({"host_id": HOST})
        with pytest.raises(RpcError):
            await native.broker.claim(request(work))
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not native.broker.blockers


async def test_claimed_cancel_retains_owner_until_same_worker_confirms_cleanup(native):
    task, cancellation, work = await begin(native)
    await claim(native, work)
    cancellation.set()
    with client():
        poll = await native.broker.poll({"host_id": HOST})
    assert poll["cancelled"] == [work["operation_id"]]
    with pytest.raises(ToolError, match="cleanup_pending"):
        native.broker.assert_settled("native-chat")
    assert not task.done()
    await finish(native, work, native.broker._unknown("cancelled_after_dispatch"))
    with pytest.raises(asyncio.CancelledError):
        await task
    native.broker.assert_settled("native-chat")


async def test_deadline_before_claim_does_not_authorize_an_effect(native):
    task, _, work = await begin(native)
    native.clock[0] += 25
    with client():
        assert (await native.broker.poll({"host_id": HOST}))["tasks"] == []
        with pytest.raises(RpcError):
            await native.broker.claim(request(work))
    reply = await task
    assert not reply.succeeded and reply.error == "native_not_dispatched"
    assert reply.effect_status == "known"


async def test_worker_loss_is_unknown_and_late_receipt_is_cleanup_not_replay(native):
    task, _, work = await begin(native)
    await claim(native, work)
    native.clock[0] += 9
    reply = await asyncio.wait_for(task, 2)
    assert not reply.succeeded and reply.effect_status == "unknown"
    assert native.broker.blockers
    with pytest.raises(ToolError):
        native.broker.assert_settled("native-chat")
    with client():
        await native.broker.attach({"host_id": HOST, "capabilities": ["browser", "desktop"]})
        assert (await native.broker.poll({"host_id": HOST}))["tasks"] == []
    await finish(native, work, native.broker._unknown("late_cleanup_confirmation"))
    native.broker.assert_settled("native-chat")
    with client():
        with pytest.raises(RpcError):
            await native.broker.claim(request(work))
    assert reply.effect_status == "unknown"  # A late acknowledgement cannot rewrite history.


async def test_detach_needs_own_worker_cleanup_not_a_cancel_ack(native):
    task, _, work = await begin(native)
    await claim(native, work)
    with pytest.raises(TimeoutError, match="cleanup_incomplete"):
        await native.broker.aclose()
    assert not native.broker.closed
    with client():
        with pytest.raises(RpcError):
            await native.broker.detach({"host_id": HOST, "cleanup_confirmed": False})
        detached = await native.broker.detach({"host_id": HOST, "cleanup_confirmed": True})
        assert detached["detached"]
    reply = await task
    assert not reply.succeeded and not native.broker.blockers


@pytest.mark.parametrize("result", [
    {"succeeded": True, "verified": True, "effect_status": "unknown"},
    {"succeeded": True, "verified": False, "effect_status": "unknown"},
    {"succeeded": False, "verified": True, "effect_status": "known"},
    {"succeeded": False, "verified": False, "effect_status": "known", "error": {"private": "data"}},
])
async def test_malformed_or_contradictory_native_receipt_is_not_accepted(native, result):
    task, _, work = await begin(native)
    await claim(native, work)
    with client():
        with pytest.raises(RpcError) as error:
            await native.broker.complete({**request(work), "result": result})
    assert error.value.code == -32602 and not task.done()
    await finish(native, work)
    assert (await task).succeeded


async def test_ephemeral_frame_is_hash_bound_once_and_not_put_into_transcript(native):
    args = {"target": {"bundle_id": "com.jarvis.fixture", "pid": 7319,
                       "launch_id": "synthetic-launch"}, "window_ref": "synthetic-window",
            "include_frame": True}
    task, _, work = await begin(native, "desktop_observe", args)
    await claim(native, work)
    raw = b"\xff\xd8\xffsynthetic-frame-carrier\xff\xd9"
    data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    await finish(native, work, {"succeeded": True, "verified": False, "effect_status": "known",
        "schema": "jarvis.desktop.v1", "frame": {"data_url": data_url, "bytes": len(raw),
                  "sha256": hashlib.sha256(raw).hexdigest(),
                  "storage": "memory_only"}})
    reply = await task
    assert reply.succeeded and "data_url" not in reply.output and data_url not in reply.output
    assert native.tools.take_frame(reply) == data_url
    assert native.tools.take_frame(reply) is None


async def test_unexpected_frame_after_action_cannot_turn_uncertain_effect_into_known_failure(
    native,
):
    args = {"target": {"bundle_id": "com.jarvis.fixture", "pid": 7319,
                       "launch_id": "synthetic-launch"}, "window_ref": "synthetic-window",
            "snapshot_id": "synthetic-snapshot", "ref": "synthetic-ref",
            "action": "set_value", "value": "synthetic value"}
    task, _, work = await begin(native, "desktop_action", args)
    await claim(native, work)
    await finish(native, work, {"succeeded": True, "verified": True, "effect_status": "known",
                               "frame": {"data_url": "corrupted"}})
    reply = await task
    assert not reply.succeeded and reply.effect_status == "unknown"
    assert "corrupted" not in reply.output and not native.tools._frames


def _recording_success(recording_id, **details):
    return {"succeeded": True, "verified": True, "effect_status": "known",
            "recording_id": recording_id, **details}


async def test_recording_uses_exact_signed_scope_and_only_projects_the_approved_plan(native):
    start = {**_DESKTOP_TARGET, "action": "start"}
    with client():
        task, _, work = await begin(native, "desktop_sequence", start, session=_RECORD_CHAT)
    assert work["command"] == "desktop.sequence"
    recording_id = work["operation_id"]
    scope = work["arguments"]["recording_scope"]
    run_id = work["arguments"]["recording_run"]
    assert scope == native.broker.recording_scope(OWNER, SessionRef(_RECORD_CHAT))
    assert scope != native.broker.recording_scope(OWNER, SessionRef(_RECORD_CHAT, True))
    assert run_id == native.broker.work[recording_id].run_id
    await claim(native, work)
    await finish(native, work, _recording_success(recording_id, status="recording",
                                                  completed_steps=0))
    assert json.loads((await task).output)["recording_id"] == recording_id

    record = {**_RECORD_STEP, "recording_id": recording_id}
    with client():
        task, _, work = await begin(native, "desktop_record_action", record, run_id=run_id,
                                    session=_RECORD_CHAT)
    assert work["command"] == "desktop.action"
    assert work["arguments"]["recording_scope"] == scope
    assert work["arguments"]["recording_run"] == run_id
    assert {key: work["arguments"][key] for key in record} == record
    await claim(native, work)
    await finish(native, work, _recording_success(
        recording_id, recording_status="recording", completed_steps=1,
        elements=[{"value": "NEVER COPY UNRELATED WINDOW CONTENT"}], dispatched=True,
    ))
    assert "NEVER COPY" not in (await task).output

    status = {**_DESKTOP_TARGET, "action": "stop", "recording_id": recording_id}
    with client():
        task, _, work = await begin(native, "desktop_sequence", status, run_id=run_id,
                                    session=_RECORD_CHAT)
    assert work["arguments"]["recording_scope"] == scope
    await claim(native, work)
    await finish(native, work, _recording_success(
        recording_id, status="ready", completed_steps=2, plan=_PLAN,
        plan_digest=_PLAN_DIGEST, scope="NEVER COPY INTERNAL SCOPE",
    ))
    reply = await task
    assert reply.succeeded and json.loads(reply.output)["plan"] == _PLAN
    assert "NEVER COPY" not in reply.output
    durable = JarvisService._receipt(reply)
    assert durable["output_truncated"] and "VALOR EXACTO" not in durable["output"]
    assert json.loads(durable["output"])["plan_digest"] == _PLAN_DIGEST
    assert durable["output_sha256"] == hashlib.sha256(reply.output.encode()).hexdigest()

    with client():
        task, _, work = await begin(native, "desktop_sequence", status, session="3" * 32)
    assert work["arguments"]["recording_scope"] != scope
    await claim(native, work)
    await finish(native, work, {"succeeded": False, "verified": False,
        "effect_status": "known", "error_code": "recording_unavailable"})
    assert (await task).error == "recording_unavailable"


async def test_recording_requires_exact_worker_owner_and_explicit_permission(native):
    with client():
        task, _, work = await begin(native, "desktop_sequence", _REPLAY, allow=False,
                                    session=_RECORD_CHAT)
    assert (await task).error == "approval_denied" and work is None
    with client(OTHER):
        task, _, work = await begin(native, "desktop_sequence", _REPLAY, session=_RECORD_CHAT)
    assert (await task).error == "native_worker_owner_required" and work is None
    assert not native.broker.work


@pytest.mark.parametrize(("name", "args"), [
    ("desktop_sequence", {**_REPLAY, "recording_scope": "b" * 64}),
    ("desktop_sequence", {**_REPLAY, "recording_id": "g" * 32}),
    ("desktop_sequence", {**_REPLAY, "window_ref": "no exacta"}),
    ("desktop_sequence", {**_REPLAY, "target": {**_REPLAY["target"], "launch_id": "sin huella"}}),
    ("desktop_sequence", {**_REPLAY, "plan": []}),
    ("desktop_sequence", {**_REPLAY, "plan": _PLAN * 5}),
    ("desktop_sequence", {**_REPLAY, "plan": [{"action": "focus", "element": "x", "value": "y"}]}),
    ("desktop_sequence", {**_REPLAY, "plan": [{"action": "press", "element": "x"}]}),
    ("desktop_record_action", {**_RECORD_STEP, "action": "click_at"}),
    ("desktop_record_action", {**_RECORD_STEP, "value": "ó" * 513}),
    ("desktop_record_action", {**_RECORD_STEP, "verify_ref": "r1", "expected_value": "y"}),
    ("desktop_record_action", {**_RECORD_STEP, "recording_run": "a" * 32}),
])
async def test_recording_rejects_invalid_actions_before_approval(native, name, args):
    with client():
        task, _, work = await begin(native, name, args, allow=False)
    assert (await task).error == "invalid_tool_arguments"
    assert work is None and not native.authority.list_pending() and not native.broker.work


def _replay_receipt(*, completed=1, failed=1, digest=_PLAN_DIGEST):
    success = completed == len(_PLAN) and failed is None
    return {"succeeded": success, "verified": success, "effect_status": "known",
            "error": None if success else "recording_state_changed", "dispatched": True,
            "recording_id": _RECORDING_ID, "plan_digest": digest,
            "completed_steps": completed, "failed_index": failed,
            "plan": [{"value": "NEVER COPY WORKER TEXT"}]}


@pytest.mark.parametrize("scenario", ["complete", "revoked", "mismatch"])
async def test_replay_checks_current_authority_and_reports_only_confirmed_prefix(native, scenario):
    with client():
        task, _, work = await begin(native, "desktop_sequence", _REPLAY, session=_RECORD_CHAT)
    assert work["arguments"]["plan"] == _PLAN
    await claim(native, work)
    with client():
        assert (await native.broker.check(request(work)))["checked"]
        if scenario == "revoked":
            native.authority.revoke(_RECORD_CHAT)
            with pytest.raises(RpcError):
                await native.broker.check(request(work))
    result = (_replay_receipt(completed=2, failed=None) if scenario == "complete"
              else _replay_receipt(digest="b" * 64 if scenario == "mismatch" else _PLAN_DIGEST))
    await finish(native, work, result)
    receipt = await task
    payload = json.loads(receipt.output)
    assert receipt.succeeded is (scenario == "complete")
    assert receipt.effect_status == ("known" if scenario == "complete" else "unknown")
    assert payload["completed_steps"] == {"complete": 2, "revoked": 1, "mismatch": 0}[scenario]
    assert payload["failed_index"] == (1 if scenario == "revoked" else None)
    assert not payload["permits_replay"] and "NEVER COPY" not in receipt.output
    with client(), pytest.raises(RpcError):
        await native.broker.claim(request(work))


async def test_signed_recording_fresh_approval_and_cancelled_replay_preserve_prefix(
    product_connection,
):
    _, owner, peer, *_ = product_connection
    await owner.call("automation.attach", {"host_id": HOST, "capabilities": ["desktop"]})
    ref = await new_session(owner)
    try:
        for name, arguments in (("desktop_record_action", _RECORD_STEP),
                                ("desktop_sequence", _REPLAY)):
            peer.scoped_calls[name] = [(name, arguments)]
            run = (await owner.call("runs.start", {**ref, "message": name}))["run_id"]
            approval = await pending_approval(owner, ref, run)
            assert approval["tool_name"] == name and approval["arguments"] == arguments
            decision = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
            for remember in ("session", "always"):
                with pytest.raises(RpcError, match="exige una aprobación nueva"):
                    await owner.call("approvals.decide", {**decision, "allow": True,
                                                           "remember": remember})
            replay = name == "desktop_sequence"
            assert (await owner.call("approvals.decide", {**decision, "allow": replay}))["accepted"]
            if not replay:
                assert (await settle(owner, ref, run))["status"] == "failed"
                continue
            host = {"host_id": HOST}
            async with asyncio.timeout(4):
                while not (items := (await owner.call("automation.poll", host))["tasks"]):
                    await asyncio.sleep(0.005)
            [work] = items
            assert work["command"] == "desktop.sequence"
            params = request(work)
            assert (await owner.call("automation.claim", params))["claimed"]
            assert (await owner.call("automation.check", params))["checked"]
            assert (await owner.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
            with pytest.raises(RpcError):
                await owner.call("automation.check", params)
            assert (await owner.call("automation.complete", {
                **params, "result": _replay_receipt(),
            }))["accepted"]
            final = await settle(owner, ref, run)
            assert final["status"] == "cancelled"
            [action] = final["action_receipts"]
            assert action["effect_status"] == "unknown" and action["error"] == "native_cancelled"
            prefix = json.loads(action["output"])
            assert prefix["completed_steps"] == 1 and prefix["failed_index"] == 1
            assert not prefix["permits_replay"] and "plan" not in prefix
    finally:
        await owner.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})


@pytest.mark.parametrize("name,args", [
    ("browser_navigate", _BROWSER_DESTINATION),
    ("browser_download", {**_BROWSER_DESTINATION, "path": "next.txt"}),
])
async def test_browser_destinations_require_worker_owner_even_after_approval(native, name, args):
    with client("different-client"):
        task, _, work = await begin(native, name, args)
    assert (await task).error == "native_worker_owner_required"
    assert work is None and not native.broker.work


async def test_download_copies_only_original_reviewed_path_and_verifies_workspace_bytes(native):
    args = {"tab_id": "synthetic-tab", "expected_origin": "https://example.com",
            "url": "https://example.com/fixture.bin", "path": "download.bin"}
    with client():
        task, _, work = await begin(native, "browser_download", args)
    assert "path" not in work["arguments"]
    await claim(native, work)
    payload = b"OWN DOWNLOAD 7319"
    await finish(native, work, {"succeeded": True, "verified": False, "effect_status": "known",
        "bytes_base64": base64.b64encode(payload).decode(), "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(), "written_to_workspace": False})
    reply = await task
    assert reply.succeeded and reply.verified
    assert (native.root / "download.bin").read_bytes() == payload
    assert "bytes_base64" not in reply.output
    result = json.loads(reply.output)
    assert result["written_to_workspace"] is True
    assert result["file"] == {"path": "download.bin", "bytes": len(payload),
                              "sha256": hashlib.sha256(payload).hexdigest()}
    assert base64.b64encode(payload).decode() not in reply.output


async def test_failed_native_download_cannot_claim_a_workspace_write_or_preserve_bytes(native):
    args = {"tab_id": "synthetic-tab", "expected_origin": "https://example.com",
            "url": "https://example.com/fixture.bin", "path": "never.bin"}
    with client():
        task, _, work = await begin(native, "browser_download", args)
    await claim(native, work)
    payload = b"OWN FAILED DOWNLOAD 7319"
    await finish(native, work, {"succeeded": False, "verified": False, "effect_status": "known",
        "error": "synthetic_fetch_denied", "written_to_workspace": True,
        "file": {"path": "never.bin"}, "bytes_base64": base64.b64encode(payload).decode()})
    reply = await task
    result = json.loads(reply.output)
    assert not reply.succeeded and not reply.verified
    assert reply.error == "synthetic_fetch_denied" and not (native.root / "never.bin").exists()
    assert result["written_to_workspace"] is False and "file" not in result
    assert "bytes_base64" not in reply.output
    assert base64.b64encode(payload).decode() not in reply.output


async def test_download_publication_failure_preserves_existing_file_without_success_flag(native):
    args = {"tab_id": "synthetic-tab", "expected_origin": "https://example.com",
            "url": "https://example.com/fixture.bin", "path": "existing.bin"}
    original = b"DO NOT REPLACE SYNTHETIC DATA"
    path = native.root / "existing.bin"
    path.write_bytes(original)
    path.chmod(0o600)
    with client():
        task, _, work = await begin(native, "browser_download", args)
    await claim(native, work)
    payload = b"OWN NEW DOWNLOAD 7319"
    await finish(native, work, {"succeeded": True, "verified": False, "effect_status": "known",
        "written_to_workspace": True, "bytes_base64": base64.b64encode(payload).decode(),
        "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
    reply = await task
    assert not reply.succeeded and not reply.verified
    assert reply.error == "download_publication_failed" and reply.effect_status == "known"
    assert reply.output == "" and path.read_bytes() == original
    assert {entry.name for entry in native.root.iterdir()} == {"existing.bin"}


@pytest.mark.parametrize("corruption", ["hash", "size", "bytes"])
async def test_download_corruption_never_publishes_a_file(native, corruption):
    args = {"tab_id": "synthetic-tab", "expected_origin": "https://example.com",
            "url": "https://example.com/fixture.bin", "path": "never.bin"}
    with client():
        task, _, work = await begin(native, "browser_download", args)
    await claim(native, work)
    payload = b"OWN DOWNLOAD 7319"
    result = {"succeeded": True, "verified": False, "effect_status": "known",
        "bytes_base64": base64.b64encode(payload).decode(), "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest()}
    if corruption == "hash":
        result["sha256"] = "0" * 64
    elif corruption == "size":
        result["bytes"] += 1
    else:
        result["bytes_base64"] = "not base64"
    await finish(native, work, result)
    reply = await task
    assert not reply.succeeded and not (native.root / "never.bin").exists()


def _upload_args(payload=_UPLOAD_PAYLOAD):
    return {**_BROWSER_TARGET, "ref": "r1", "expected_form_url": "https://example.com/form",
            "path": "fixture/upload.bin", "sha256": hashlib.sha256(payload).hexdigest()}


def _write_upload(native, payload=_UPLOAD_PAYLOAD):
    source = native.root / _upload_args()["path"]
    source.parent.mkdir(mode=0o700)
    source.write_bytes(payload)
    source.chmod(0o600)
    return source


def _upload_receipt(args, payload=_UPLOAD_PAYLOAD):
    return {"succeeded": True, "verified": True, "effect_status": "known",
            "upload_dispatched": True, "file_selected": True, "filename": "upload.bin",
            "sha256": args["sha256"], "bytes": len(payload)}


@pytest.mark.parametrize("payload", [_UPLOAD_PAYLOAD, b""], ids=["file", "empty"])
async def test_upload_discloses_reviewed_bytes_once_to_the_exact_worker(native, payload):
    source = _write_upload(native, payload)
    args = _upload_args(payload)
    encoded = base64.b64encode(payload).decode()
    with client():
        task, _, work = await begin(native, "browser_upload", args)
    assert work["command"] == "browser_upload"
    assert args["path"] not in work["payload_json"]
    assert "bytes_base64" not in work["payload_json"]
    assert not encoded or encoded not in work["payload_json"]
    assert work["arguments"] == {**{k: v for k, v in args.items() if k != "path"},
                                 "operation_id": work["operation_id"], "filename": source.name,
                                 "bytes": len(payload), "browser_session_id": "native-chat"}
    native.owners.add(OTHER)
    with client(OTHER), pytest.raises(RpcError):
        await native.broker.claim(request(work))
    permit = await claim(native, work)
    assert permit["claimed"] and permit["permits_replay"] is False
    assert base64.b64decode(permit["upload_base64"], validate=True) == payload
    with client(), pytest.raises(RpcError):
        await native.broker.claim(request(work))
    retained = repr(vars(native.broker.work[work["operation_id"]]))
    assert not encoded or encoded not in retained
    assert repr(payload) not in retained

    await finish(native, work, _upload_receipt(args, payload))
    reply = await task
    assert reply.succeeded and reply.verified and reply.effect_status == "known"
    output = json.loads(reply.output)
    assert output["file_selected"] and output["sha256"] == args["sha256"]
    assert output["bytes"] == len(payload) and output["filename"] == source.name
    assert args["path"] not in reply.output and (not encoded or encoded not in reply.output)
    assert source.read_bytes() == payload and not native.broker.blockers


async def test_upload_revocation_before_claim_keeps_payload_out_of_worker(native):
    _write_upload(native)
    with client():
        task, _, work = await begin(native, "browser_upload", _upload_args())
    native.authority.revoke("native-chat")
    with pytest.raises(RpcError):
        await claim(native, work)
    reply = await task
    assert not reply.succeeded and reply.effect_status == "known"
    retained = repr(vars(native.broker.work[work["operation_id"]]))
    assert base64.b64encode(_UPLOAD_PAYLOAD).decode() not in retained
    assert repr(_UPLOAD_PAYLOAD) not in retained and not native.broker.blockers


async def test_upload_rejects_file_changed_while_approval_is_pending(native):
    source = _write_upload(native)
    args = _upload_args()

    def replace_after_review(approval):
        assert json.loads(approval.arguments_json) == args
        source.write_bytes(b"UNREVIEWED REPLACEMENT")

    with client():
        task, _, work = await begin(native, "browser_upload", args,
                                    before_decision=replace_after_review)
    reply = await task
    assert not reply.succeeded and reply.effect_status == "known"
    assert work is None and not native.broker.work


@pytest.mark.parametrize("case", ["symlink", "hardlink", "oversized", "cross_origin", "foreign"])
async def test_upload_denies_unsafe_source_or_destination_before_queue(native, case):
    payload = b"x" * 8193 if case == "oversized" else _UPLOAD_PAYLOAD
    source = _write_upload(native, payload)
    args = _upload_args(payload)
    if case in {"symlink", "hardlink"}:
        moved = source.with_name("original.bin")
        source.rename(moved)
        if case == "symlink":
            source.symlink_to(moved)
        else:
            source.hardlink_to(moved)
    if case == "cross_origin":
        args["expected_form_url"] = "https://example.com.unrelated.test/form"
    actor = OTHER if case == "foreign" else OWNER
    native.owners.add(actor)
    with client(actor):
        task, _, work = await begin(native, "browser_upload", args)
    reply = await task
    assert not reply.succeeded and work is None and not native.broker.work
    if case == "foreign":
        assert reply.error == "native_worker_owner_required"


async def test_upload_rejects_unconfirmed_selection_without_echoing_worker_data(native):
    _write_upload(native)
    args = _upload_args()
    with client():
        task, _, work = await begin(native, "browser_upload", args)
    encoded = (await claim(native, work))["upload_base64"]
    invalid = {**_upload_receipt(args), "sha256": "0" * 64, "upload_base64": encoded}
    await finish(native, work, invalid)
    reply = await task
    assert not reply.succeeded and not reply.verified and reply.effect_status == "unknown"
    assert encoded not in reply.output


@pytest.mark.parametrize("stop", ["stale", "revoked", "postcondition"])
async def test_batch_preserves_only_confirmed_prefix_and_never_repeats(native, stop):
    arguments = {**_BATCH_ARGS, "actions": [
        {"ref": "r1", "action": "fill", "text": "FORM FIXTURE"},
        {"ref": "r2", "action": "click"},
    ]}
    with client():
        task, _, work = await begin(native, "browser_action_batch", arguments)
    await claim(native, work)
    if stop == "revoked":
        native.authority.revoke("native-chat")
        with client(), pytest.raises(RpcError):
            await native.broker.check(request(work))
    failed = 0 if stop == "postcondition" else 1
    error = ("browser_batch_postcondition_mismatch" if stop == "postcondition"
             else "browser_batch_step_rejected")
    step = {"index": 0, "ref": "r1", "action": "fill", "action_dispatched": True,
            "verified": stop != "postcondition"}
    await finish(native, work, {
        "succeeded": False, "verified": False, "effect_status": "known",
        "error": error, "completed_steps": 1, "failed_index": failed,
        "steps": [{**step, "unreviewed_page_data": "DO NOT COPY"}],
    })
    reply = await task
    assert not reply.succeeded
    assert reply.effect_status == ("unknown" if stop == "revoked" else "known")
    value = json.loads(reply.output)
    assert value["steps"] == [step] and value["failed_index"] == failed
    assert value["completed_steps"] == 1 and value["permits_replay"] is False
    assert "DO NOT COPY" not in reply.output and not native.broker.blockers
    with client(), pytest.raises(RpcError):
        await native.broker.claim(request(work))


def _dialog_receipt():
    args = _DIALOG_PROMPT_ARGS
    return {"succeeded": True, "verified": True, "effect_status": "known",
            "tab_id": args["tab_id"], "dialog_type": args["dialog_type"],
            "accepted": args["accept"], "action_dispatched": True, "dialog_resolved": True,
            "message": args["expected_message"], "prompt_text": args["prompt_text"],
            "cdp_event": {"data": "SYNTHETIC EVENT OUTSIDE RECEIPT"}}


async def test_attached_dialog_dispatch_reuses_exact_review_and_never_replays(native):
    args = _DIALOG_PROMPT_ARGS

    def inspect_review(approval):
        assert approval.tool_name == "browser_dialog"
        assert json.loads(approval.arguments_json) == args

    with client():
        task, _, work = await begin(native, "browser_dialog", args, before_decision=inspect_review)
    assert work["command"] == "browser_dialog"
    assert work["arguments"] == {**args, "operation_id": work["operation_id"],
                                 "browser_session_id": "native-chat"}
    with client(), pytest.raises(RpcError):
        await native.broker.claim({**request(work), "digest": "0" * 64})
    assert (await claim(native, work))["claimed"]
    with client():
        for _ in range(2):  # Before the click and before the dialog reply.
            assert (await native.broker.check(request(work)))["checked"]
    ack = await finish(native, work, _dialog_receipt())
    reply = await task
    assert reply.succeeded and reply.verified and reply.effect_status == "known"
    assert json.loads(reply.output) == {
        "schema": "jarvis.browser.v1", "succeeded": True, "verified": True,
        "effect_status": "known", "error": None, "tab_id": args["tab_id"],
        "external_unverified": True, "permits_replay": False, "dialog_type": "prompt",
        "dialog_resolved": True, "action_dispatched": True, "accepted": True,
    }
    assert (await finish(native, work, _dialog_receipt())) == ack
    with client():
        assert not (await native.broker.poll({"host_id": HOST}))["tasks"]
        for method in (native.broker.claim, native.broker.check):
            with pytest.raises(RpcError):
                await method(request(work))


@pytest.mark.parametrize(("field", "value"), [
    ("tab_id", "3" * 32), ("dialog_type", "confirm"), ("accepted", False),
    ("dialog_resolved", False),
])
async def test_dialog_acknowledgement_must_match_reviewed_tab_and_reply(native, field, value):
    with client():
        task, _, work = await begin(native, "browser_dialog", _DIALOG_PROMPT_ARGS)
    await claim(native, work)
    await finish(native, work, {**_dialog_receipt(), field: value})
    reply = await task
    assert not reply.succeeded and not reply.verified and reply.effect_status == "unknown"
    assert reply.error == "browser_dialog_receipt_mismatch"
    receipt = json.loads(reply.output)
    assert receipt["tab_id"] == _DIALOG_PROMPT_ARGS["tab_id"]
    assert not receipt["permits_replay"] and "accepted" not in receipt


async def test_dialog_preserves_uncertainty_after_revocation(native):
    with client():
        task, _, work = await begin(native, "browser_dialog", _DIALOG_PROMPT_ARGS)
    await claim(native, work)
    with client():
        assert (await native.broker.check(request(work)))["checked"]
        native.authority.revoke("native-chat")
        with pytest.raises(RpcError):
            await native.broker.check(request(work))
        assert (await native.broker.poll({"host_id": HOST}))["cancelled"] == [work["operation_id"]]
        with pytest.raises(RpcError):
            await native.broker.claim(request(work))
    assert not task.done() and native.broker.blockers
    # A late native receipt can acknowledge cleanup but cannot confirm the decision.
    await finish(native, work, _dialog_receipt())
    reply = await task
    assert reply.error == "browser_dialog_authority_revoked"
    assert not reply.succeeded and not reply.verified and reply.effect_status == "unknown"
    receipt = json.loads(reply.output)
    assert receipt["action_dispatched"] and not receipt["dialog_resolved"]
    assert receipt["accepted"] is None and not receipt["permits_replay"]
    assert _DIALOG_PROMPT_ARGS["prompt_text"] not in reply.output
    assert not native.broker.blockers


async def test_signed_dialog_cancel_retains_only_click_evidence(product_connection):
    service, owner, peer, *_ = product_connection
    host = {"host_id": HOST}
    await owner.call("automation.attach", {**host, "capabilities": ["browser"]})
    try:
        ref = await new_session(owner)
        peer.scoped_calls["dialog"] = [("browser_dialog", _DIALOG_PROMPT_ARGS)]
        run = (await owner.call("runs.start", {**ref, "message": "dialog"}))["run_id"]
        approval = await pending_approval(owner, ref, run)
        assert approval["arguments"] == _DIALOG_PROMPT_ARGS
        assert (await owner.call("approvals.decide", {**ref, "allow": True,
            "approval_id": approval["approval_id"], "digest": approval["digest"],
        }))["accepted"]
        async with asyncio.timeout(4):
            while not (items := (await owner.call("automation.poll", host))["tasks"]):
                await asyncio.sleep(0.005)
        [work] = items
        params = request(work)
        assert (await owner.call("automation.claim", params))["claimed"]
        assert (await owner.call("automation.check", params))["checked"]
        assert (await owner.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
        with pytest.raises(RpcError):
            await owner.call("automation.check", params)
        assert (await owner.call("automation.poll", host))["cancelled"] == [work["operation_id"]]
        assert service.native_broker.blockers
        assert (await owner.call("automation.complete", {
            **params, "result": _dialog_receipt(),
        }))["accepted"]
        final = await settle(owner, ref, run)
        assert final["status"] == "cancelled"
        [action] = final["action_receipts"]
        assert action["error"] == "native_cancelled" and action["effect_status"] == "unknown"
        receipt = json.loads(action["output"])
        assert receipt["action_dispatched"] and not receipt["dialog_resolved"]
        assert receipt["accepted"] is None and not receipt["permits_replay"]
        assert "prompt_text" not in receipt and "message" not in receipt
        assert not service.native_broker.blockers
    finally:
        await owner.call("automation.detach", {**host, "cleanup_confirmed": True})


@pytest.mark.parametrize(("name", "arguments"), [
    ("browser_upload", _upload_args()),
    ("browser_action_batch", _BATCH_ARGS),
    ("browser_dialog", _DIALOG_ARGS),
])
async def test_browser_form_tools_require_approval_before_queue(native, name, arguments):
    with client():
        task, _, work = await begin(native, name, arguments, allow=False)
    assert (await task).error == "approval_denied" and work is None and not native.broker.work


@pytest.mark.parametrize(("name", "arguments"), [
    ("browser_action_batch", {**_BATCH_ARGS, "actions": []}),
    ("browser_action_batch", {**_BATCH_ARGS, "actions": [{"ref": "r1", "action": "click"}] * 9}),
    ("browser_action_batch", {**_BATCH_ARGS, "actions": [{"ref": "r1", "action": "batch"}]}),
    ("browser_action_batch", {**_BATCH_ARGS, "actions": [{"ref": "r1", "action": "fill"}]}),
    ("browser_action_batch", {**_BATCH_ARGS, "actions": [{"ref": "r1", "action": "click",
                                                         "expected_origin": "https://other.test"}]}),
    ("browser_dialog", {**_DIALOG_ARGS, "dialog_type": "alert"}),
    ("browser_dialog", {**_DIALOG_ARGS, "prompt_text": "sólo para prompt"}),
    ("browser_dialog", {**_DIALOG_ARGS, "dialog_type": "prompt", "accept": True}),
    ("browser_dialog", {**_DIALOG_ARGS, "dialog_type": "prompt", "prompt_text": "rechazado"}),
])
async def test_browser_form_tools_reject_invalid_structures_before_approval(
    native, name, arguments,
):
    with client():
        task, _, work = await begin(native, name, arguments, allow=False)
    reply = await task
    assert reply.error == "invalid_tool_arguments"
    assert work is None and not native.authority.list_pending() and not native.broker.work


async def test_signed_browser_form_approvals_cannot_be_remembered(product_connection):
    _, owner, peer, *_ = product_connection
    await owner.call("automation.attach", {"host_id": HOST, "capabilities": ["browser"]})
    ref = await new_session(owner)
    try:
        for name, arguments in (("browser_attach_relay", _RELAY_TARGET),
                                ("browser_navigate", _BROWSER_DESTINATION),
                                ("browser_download", {**_BROWSER_DESTINATION, "path": "next.txt"}),
                                ("browser_upload", _upload_args()),
                                ("browser_action_batch", _BATCH_ARGS),
                                ("browser_dialog", _DIALOG_ARGS)):
            peer.scoped_calls[name] = [(name, arguments)]
            run = (await owner.call("runs.start", {**ref, "message": name}))["run_id"]
            approval = await pending_approval(owner, ref, run)
            assert approval["tool_name"] == name and approval["arguments"] == arguments
            decision = {**ref, "approval_id": approval["approval_id"],
                        "digest": approval["digest"]}
            for scope in ("session", "always"):
                with pytest.raises(RpcError, match="exige una aprobación nueva"):
                    await owner.call("approvals.decide", {**decision, "allow": True,
                                                           "remember": scope})
            assert await owner.call("approvals.decide", {**decision, "allow": False}) == {
                "accepted": True,
            }
            assert (await settle(owner, ref, run))["status"] == "failed"
            assert not (await owner.call("automation.poll", {"host_id": HOST}))["tasks"]
    finally:
        await owner.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})


async def test_signed_unix_worker_reconnects_after_lost_acks_without_repeating_effects():
    """Real signatures/sockets and dropped ACKs; the effect is a local synthetic counter."""
    import sys
    import tempfile
    from pathlib import Path

    from jarvis_core.client_identity import ClientAuthority, ClientIdentity, ClientIdentityError
    from jarvis_core.protocol import LocalRpcClient, LocalRpcServer

    base = "/private/tmp" if sys.platform == "darwin" else tempfile.gettempdir()
    with tempfile.TemporaryDirectory(prefix="jnwire-", dir=base) as name:
        root = Path(name).resolve()
        profile, workspace = root / "profile", root / "workspace"
        profile.mkdir(mode=0o700)
        workspace.mkdir(mode=0o700)
        admin, worker, reader = (ClientIdentity.generate() for _ in range(3))
        registry = ClientAuthority(profile, bootstrap_public_key=admin.public_key)
        for identity, scope in [(worker, "owner"), (reader, "read")]:
            review = registry.review(admin.client_id, {"public_key": identity.public_key,
                "scope": scope, "expected_revision": registry.status(admin.client_id)["revision"]})
            registry.admit(admin.client_id, {k: review[k] for k in ("review_id", "review_digest")})
        def owner(identity):
            try:
                registry.lookup(identity, scope="owner")
            except ClientIdentityError:
                raise RpcError(-32003, "synthetic worker scope denied") from None
        broker = NativeAutomationBroker(assert_owner=owner)
        permissions = AutomationPermissions(profile)
        tools = NativeAutomationTools(broker, scope=lambda: (
            current_tool_operation().session_id, current_tool_operation().run_id,
        ), guard=lambda _: registry.lookup(admin.client_id, scope="owner"),
            permissions=permissions, workspace=lambda: WorkspaceTools(workspace))
        authority = ApprovalAuthority(ttl=4)
        catalog = ToolCatalog(tools.definitions(), tools.specs(), authority=authority)
        claim_seen, release_claim = asyncio.Event(), asyncio.Event()
        complete_seen, release_complete = asyncio.Event(), asyncio.Event()
        effects, tasks = [], []
        async def lost_claim(value):
            result = await broker.claim(value)
            claim_seen.set()
            await release_claim.wait()
            return result
        async def lost_complete(value):
            result = await broker.complete(value)
            complete_seen.set()
            await release_complete.wait()
            return result
        handlers = {**broker.handlers(), "automation.claim_lost": lost_claim,
                    "automation.complete_lost": lost_complete}
        try:
            async with LocalRpcServer(profile, handlers, client_authority=registry,
                                      read_methods=frozenset({"automation.status"})):
                async with LocalRpcClient(profile, identity=reader) as connection:
                    assert not (await connection.call("automation.status"))["connected"]
                    with pytest.raises(RpcError) as denied:
                        await connection.call("automation.attach", {
                            "host_id": HOST, "capabilities": ["browser"],
                        })
                    assert denied.value.code == -32003
                async with LocalRpcClient(profile, identity=worker) as connection:
                    await connection.call("automation.attach", {
                        "host_id": HOST, "capabilities": ["browser"],
                    })
                    task = asyncio.create_task(catalog.execute("browser_open", BROWSER,
                        session_id="wire-session", run_id=uuid4().hex))
                    tasks.append(task)
                    async with asyncio.timeout(3):
                        while not authority.list_pending():
                            await asyncio.sleep(0)
                        authority.decide(authority.list_pending()[0].approval_id, True)
                        while not broker.work:
                            await asyncio.sleep(0)
                    work = (await connection.call("automation.poll", {"host_id": HOST}))["tasks"][0]
                    body = request(work)
                    lost = asyncio.create_task(connection.call("automation.claim_lost", body))
                    await asyncio.wait_for(claim_seen.wait(), 2)
                    lost.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await lost
                    release_claim.set()
                async with LocalRpcClient(profile, identity=admin) as connection:
                    with pytest.raises(RpcError):
                        await connection.call("automation.poll", {"host_id": HOST})
                async with LocalRpcClient(profile, identity=worker) as connection:
                    with pytest.raises(RpcError):
                        await connection.call("automation.claim", body)
                    assert (await connection.call("automation.check", body))["checked"]
                    effects.append("SYNTHETIC EFFECT 7319")
                    payload = {**body, "result": {"succeeded": True, "verified": False,
                        "effect_status": "known", "tab_id": "synthetic-wire-tab"}}
                    lost = asyncio.create_task(connection.call("automation.complete_lost", payload))
                    await asyncio.wait_for(complete_seen.wait(), 2)
                    lost.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await lost
                    release_complete.set()
                result = await asyncio.wait_for(task, 2)
                assert result.succeeded and result.operation_id == work["operation_id"]
                async with LocalRpcClient(profile, identity=worker) as connection:
                    assert (await connection.call("automation.complete", payload))["accepted"]
                    observed = await connection.call("automation.poll", {"host_id": HOST})
                    assert observed["tasks"] == []
                    with pytest.raises(RpcError):
                        await connection.call("automation.claim", body)
                    assert (await connection.call("automation.detach", {
                        "host_id": HOST, "cleanup_confirmed": True,
                    }))["detached"]
                assert effects == ["SYNTHETIC EFFECT 7319"]
                assert not broker.blockers
        finally:
            release_claim.set()
            release_complete.set()
            for row in broker.work.values():
                row.unresolved = False
                if not row.future.done():
                    row.future.set_result(broker._unknown("fixture_cleanup"))
            await asyncio.gather(*tasks, return_exceptions=True)
            await broker.aclose()
            await authority.close()
