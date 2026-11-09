"""Real signed registry and runtime gates with synthetic device effects."""

import asyncio
import json
import secrets
from types import SimpleNamespace

import pytest
from test_device_nodes import Scenario
from test_product_service import new_session, pending_approval, settle
from test_product_service import product_connection as product_connection

from jarvis_core.device_model_tools import (
    DEVICE_MODEL_TOOL_NAMES,
    DeviceModelTools,
    device_model_tools_allowed,
)
from jarvis_core.device_node_contract import DeviceNodeError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import AgentRuntime, FinalAnswer, ToolProposal
from jarvis_core.tools import ApprovalAuthority


@pytest.fixture
def setup(tmp_path):
    app = Scenario(tmp_path / "nodes")
    app.admit()
    app.online(session_label="PRIVATE SESSION LABEL")
    device = SimpleNamespace(
        store=app.store,
        _assert_owner=app.assert_owner,
        _canvas_key=secrets.token_bytes(32),
        gateway=SimpleNamespace(status=lambda: {
            "running": True, "endpoint": {
                "address": "PRIVATE ADDRESS", "certificate_sha256": "PRIVATE FINGERPRINT",
                "advertised": True,
            },
        }),
    )
    service = SimpleNamespace(
        device_management=device, _refs={}, _run_clients={}, _automation_run_guards={},
        _delegated_child_runs=set(), _telegram_run_context={},
        _native_guard=lambda _: None,
    )
    return app, service


async def eventually(action):
    async with asyncio.timeout(5):
        while not (value := action()):
            await asyncio.sleep(0.01)
        return value


def start(service, authority, name, arguments, *, owner, automation=False, session_id="chat"):
    class Provider:
        async def next_step(self, context):
            if context.tool_results:
                return FinalAnswer("Final sintético")
            return ToolProposal(name, arguments)

    runtime = AgentRuntime(
        Provider(), DeviceModelTools(service).definitions(),
        approval_gate=authority, execution_scope=authority.execution_scope,
    )
    handle = runtime.start(session_id, "Prueba sintética")
    service._refs[handle.run_id] = SimpleNamespace(session_id=session_id)
    service._run_clients[handle.run_id] = owner
    if automation:
        service._automation_run_guards[handle.run_id] = lambda: None
    return handle


async def result(handle):
    return await asyncio.wait_for(handle.await_settled(), 5)


def notification_args(app):
    target = app.store.model_notification_targets(app.owner, app.node.client_id)[0]
    return {
        "node_id": app.node.client_id, **target,
        "title": "Título sintético", "body": "Contenido sintético",
    }


async def approve(authority, allow=True, *, name="node_notify", session_id="chat"):
    pending = await eventually(lambda: authority.list_pending(session_id))
    assert len(pending) == 1 and pending[0].tool_name == name
    assert authority.decide(pending[0].approval_id, allow)


async def test_model_node_and_gateway_metadata_is_scoped_and_sanitized(setup):
    app, service = setup
    for name, args in (
        ("nodes_status", {}),
        ("node_describe", {"node_id": app.node.client_id}),
        ("gateway_status", {}),
        ("gateway_config", {"section": "discovery"}),
    ):
        authority = ApprovalAuthority()
        handle = start(service, authority, name, args, owner=app.owner)
        receipt = (await result(handle)).tool_results[0]
        assert receipt.succeeded and receipt.verified
        assert "PRIVATE" not in receipt.output and "Nodo sint" not in receipt.output
        if name == "node_describe":
            view = json.loads(receipt.output)
            assert view["notification_targets"] == [
                {key: notification_args(app)[key] for key in ("node_session_id", "target")},
            ]
        if name == "gateway_status":
            assert json.loads(receipt.output) == {"running": True, "transport": "tls"}
        if name == "gateway_config":
            assert json.loads(receipt.output)["values"] == {"advertised": True}

    handle = start(service, ApprovalAuthority(), "gateway_config", {"section": "private_key"},
                   owner=app.owner)
    rejected = await result(handle)
    assert rejected.status == "failed" and rejected.error == "invalid_arguments"
    assert rejected.tool_results == ()

    for owner, automation in ((None, False), (app.owner, True), ("f" * 64, False)):
        handle = start(service, ApprovalAuthority(), "nodes_status", {}, owner=owner,
                       automation=automation)
        assert not device_model_tools_allowed(service, handle.run_id)
        receipt = (await result(handle)).tool_results[0]
        assert not receipt.succeeded and receipt.error == "device_model_owner_required"


async def test_notify_waits_for_both_approvals_and_returns_only_peer_report(setup):
    app, service = setup
    authority = ApprovalAuthority()
    args = notification_args(app)
    handle = start(service, authority, "node_notify", args, owner=app.owner)
    pending = await eventually(lambda: authority.list_pending("chat"))
    assert json.loads(pending[0].arguments_json) == args
    assert app.poll() == []
    await approve(authority)
    [claimed] = await eventually(app.poll)
    assert claimed["node_id"] == args["node_id"] and claimed["session_id"] == "desktop"
    assert claimed["arguments"] == {"title": args["title"], "body": args["body"]}
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("finish", claimed, status="reported", result={"delivered": True})
    assert app.claim_request("authorize", claimed)["authorized"] is True
    assert app.claim_request("finish", claimed, status="reported",
                             result={"delivered": True})["accepted"]
    settled = await result(handle)
    receipt = settled.tool_results[0]
    assert settled.status == "completed" and receipt.succeeded and not receipt.verified
    payload = json.loads(receipt.output)
    assert payload["work_id"] == claimed["work_id"] and payload["node_reported_delivery"]
    assert payload["effect"] == "reported_unverified" and args["body"] not in receipt.output
    assert app.poll() == []


async def test_stale_destination_and_denied_approval_never_publish_work(setup):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "node_notify", notification_args(app), owner=app.owner)
    await eventually(lambda: authority.list_pending("chat"))
    app.peer("presence", {"status": "offline", "capabilities": []})
    app.online()
    await approve(authority)
    assert (await result(handle)).tool_results[0].error == "node_model_target_changed"
    assert app.poll() == []

    authority = ApprovalAuthority()
    handle = start(service, authority, "node_notify", notification_args(app), owner=app.owner)
    await approve(authority, False)
    assert (await result(handle)).status != "completed"
    assert app.poll() == []


async def test_revocation_after_claim_blocks_peer_effect(setup):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "node_notify", notification_args(app), owner=app.owner)
    await approve(authority)
    [claimed] = await eventually(app.poll)
    authority.revoke("chat")
    with pytest.raises(DeviceNodeError, match="node_model_authority_stale"):
        app.claim_request("authorize", claimed)
    receipt = (await result(handle)).tool_results[0]
    assert not receipt.succeeded and receipt.effect_status == "known"
    assert app.status(claimed)["status"] == "cancelled"


async def test_cancelled_after_dispatch_preserves_uncertainty_and_forbids_replay(setup):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "node_notify", notification_args(app), owner=app.owner)
    await approve(authority)
    [claimed] = await eventually(app.poll)
    app.claim_request("authorize", claimed)
    assert handle.cancel().accepted
    settled = await result(handle)
    assert settled.status == "cancelled"
    receipt = settled.tool_results[0]
    assert receipt.effect_status == "unknown" and not receipt.succeeded
    assert json.loads(receipt.output)["work_id"] == claimed["work_id"]
    assert app.status(claimed)["status"] == "unknown"
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("finish", claimed, status="reported", result={"delivered": True})
    assert app.poll() == []


async def canvas_destination(app, service):
    handle = start(service, ApprovalAuthority(), "node_describe",
                   {"node_id": app.node.client_id}, owner=app.owner)
    receipt = (await result(handle)).tool_results[0]
    [target] = json.loads(receipt.output)["canvas_targets"]
    return {"node_id": app.node.client_id, **target}


async def canvas_claim(app, service, arguments):
    authority = ApprovalAuthority()
    handle = start(service, authority, "canvas", arguments, owner=app.owner)
    pending = await eventually(lambda: authority.list_pending("chat"))
    assert json.loads(pending[0].arguments_json) == arguments
    assert app.poll() == []
    await approve(authority, name="canvas")
    [claimed] = await eventually(app.poll)
    return authority, handle, claimed


async def report_canvas(app, handle, claimed, *, revision, visible, url):
    assert app.claim_request("authorize", claimed)["authorized"]
    assert app.claim_request("check", claimed)["checked"]
    response = {"canvas_id": claimed["arguments"]["canvas_id"], "revision": revision,
                "visible": visible, "url": url}
    assert app.claim_request("finish", claimed, status="reported", result=response)["accepted"]
    receipt = (await result(handle)).tool_results[0]
    assert receipt.succeeded and not receipt.verified
    payload = json.loads(receipt.output)
    assert payload["effect"] == "reported_unverified" and payload["revision"] == revision
    assert payload["url"] == url and payload["visible"] == visible
    return payload["canvas_ref"]


async def test_canvas_discover_present_navigate_and_hide_with_exact_approvals(setup):
    app, service = setup
    destination = await canvas_destination(app, service)
    first_url = "https://example.com/one"
    _, handle, claimed = await canvas_claim(app, service, {
        **destination, "action": "present", "url": first_url,
    })
    assert claimed["command"] == "canvas.present"
    canvas_id = claimed["arguments"]["canvas_id"]
    assert claimed["arguments"] == {"canvas_id": canvas_id, "url": first_url}
    canvas_ref = await report_canvas(app, handle, claimed, revision=1, visible=True, url=first_url)
    assert len(canvas_ref) == 96 and canvas_ref.startswith(canvas_id)

    second_url = "https://example.com/two"
    _, handle, claimed = await canvas_claim(app, service, {
        **destination, "action": "navigate", "canvas_ref": canvas_ref,
        "expected_revision": 1, "url": second_url,
    })
    assert claimed["command"] == "canvas.navigate"
    assert claimed["arguments"] == {"canvas_id": canvas_id, "expected_revision": 1,
                                    "url": second_url}
    assert await report_canvas(app, handle, claimed, revision=2, visible=True,
                               url=second_url) == canvas_ref

    _, handle, claimed = await canvas_claim(app, service, {
        **destination, "action": "hide", "canvas_ref": canvas_ref, "expected_revision": 2,
    })
    assert claimed["command"] == "canvas.hide"
    assert claimed["arguments"] == {"canvas_id": canvas_id, "expected_revision": 2}
    assert await report_canvas(app, handle, claimed, revision=3, visible=False,
                               url=None) == canvas_ref
    assert app.poll() == []


async def test_canvas_rejects_other_chats_and_reconnected_destinations(setup):
    app, service = setup
    destination = await canvas_destination(app, service)
    url = "https://example.com/"
    _, handle, claimed = await canvas_claim(app, service, {
        **destination, "action": "present", "url": url,
    })
    reference = await report_canvas(app, handle, claimed, revision=1, visible=True, url=url)
    hide = {**destination, "action": "hide", "canvas_ref": reference, "expected_revision": 1}
    authority = ApprovalAuthority()
    handle = start(service, authority, "canvas", hide, owner=app.owner, session_id="chat-b")
    await approve(authority, name="canvas", session_id="chat-b")
    assert (await result(handle)).tool_results[0].error == "canvas_reference_changed"
    assert app.poll() == []

    app.peer("presence", {"status": "offline", "capabilities": []})
    app.online()
    current = await canvas_destination(app, service)
    assert current["target"] != destination["target"]
    for arguments, code in ((hide, "node_model_target_changed"),
                            ({**hide, **current}, "canvas_reference_changed")):
        authority = ApprovalAuthority()
        handle = start(service, authority, "canvas", arguments, owner=app.owner)
        await approve(authority, name="canvas")
        assert (await result(handle)).tool_results[0].error == code
        assert app.poll() == []


async def test_canvas_denial_and_live_revocation_prevent_effect(setup):
    app, service = setup
    arguments = {**await canvas_destination(app, service), "action": "present",
                 "url": "https://example.com/"}
    authority = ApprovalAuthority()
    handle = start(service, authority, "canvas", arguments, owner=app.owner)
    await approve(authority, False, name="canvas")
    assert (await result(handle)).status != "completed"
    assert app.poll() == []

    authority, handle, claimed = await canvas_claim(app, service, arguments)
    assert app.claim_request("authorize", claimed)["authorized"]
    authority.revoke("chat")
    with pytest.raises(DeviceNodeError, match="node_model_authority_stale"):
        app.claim_request("check", claimed)
    receipt = (await result(handle)).tool_results[0]
    assert not receipt.succeeded and receipt.effect_status == "unknown"
    assert "canvas_ref" not in json.loads(receipt.output)
    assert app.poll() == []


@pytest.mark.parametrize("arguments", [
    {"url": "file:///tmp/fixture"},
    {"url": "https://127.0.0.1/"},
    {"url": "https://owner:secret@example.com/"},
    {"url": "https://example.com/#fragment"},
    {"url": "https://example.com/", "canvas_ref": "c" * 96},
    {"url": "https://example.com/", "action": ["present"]},
])
async def test_canvas_rejects_invalid_actions_before_approval(setup, arguments):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "canvas", {
        **await canvas_destination(app, service), "action": "present", **arguments,
    }, owner=app.owner)
    rejected = await result(handle)
    assert rejected.status == "failed" and rejected.error == "invalid_arguments"
    assert not authority.list_pending("chat") and app.poll() == []


@pytest.mark.parametrize("tool_name", ["node_notify", "canvas"])
async def test_signed_service_offers_tools_but_requires_fresh_node_approval(
        product_connection, tool_name):
    _, client, peer, *_ = product_connection
    original_chat = peer.chat
    offered = set()

    async def request_node_work(message, **options):
        offered.update(spec["name"] for spec in options["tool_specs"])
        args = {
            "node_id": "a" * 64, "node_session_id": "desktop", "target": "b" * 64,
        }
        if tool_name == "canvas":
            args.update(action="present", url="https://example.com/")
        else:
            args.update(title="Aviso sintético", body="Cuerpo sintético")
        await options["on_tool_call"](tool_name, args)
        return await original_chat(message, **options)

    peer.chat = request_node_work
    ref = await new_session(client)
    run_id = (await client.call("runs.start", {**ref, "message": "Aviso"}))["run_id"]
    approval = await pending_approval(client, ref, run_id)
    assert DEVICE_MODEL_TOOL_NAMES <= offered
    assert offered.isdisjoint({"nodes.review", "nodes.decide", "gateway.review", "gateway.decide"})
    assert approval["tool_name"] == tool_name
    decision = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    for scope in ("session", "always"):
        with pytest.raises(RpcError, match="exige una aprobación nueva"):
            await client.call("approvals.decide", {**decision, "allow": True, "remember": scope})
    assert await client.call("approvals.decide", {**decision, "allow": False}) == {"accepted": True}
    assert (await settle(client, ref, run_id))["action_receipts"] == []
