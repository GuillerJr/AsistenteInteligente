"""Real signed registry and runtime gates with synthetic device effects."""

import asyncio
import json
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


def start(service, authority, name, arguments, *, owner, automation=False):
    class Provider:
        async def next_step(self, context):
            if context.tool_results:
                return FinalAnswer("Final sintético")
            return ToolProposal(name, arguments)

    runtime = AgentRuntime(
        Provider(), DeviceModelTools(service).definitions(),
        approval_gate=authority, execution_scope=authority.execution_scope,
    )
    handle = runtime.start("chat", "Prueba sintética")
    service._refs[handle.run_id] = SimpleNamespace(session_id="chat")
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


async def approve(authority, allow=True):
    pending = await eventually(lambda: authority.list_pending("chat"))
    assert len(pending) == 1 and pending[0].tool_name == "node_notify"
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


async def test_signed_service_offers_tools_but_requires_fresh_notification_approval(
        product_connection):
    _, client, peer, *_ = product_connection
    original_chat = peer.chat
    offered = set()

    async def notify(message, **options):
        offered.update(spec["name"] for spec in options["tool_specs"])
        await options["on_tool_call"]("node_notify", {
            "node_id": "a" * 64, "node_session_id": "desktop", "target": "b" * 64,
            "title": "Aviso sintético", "body": "Cuerpo sintético",
        })
        return await original_chat(message, **options)

    peer.chat = notify
    ref = await new_session(client)
    run_id = (await client.call("runs.start", {**ref, "message": "Aviso"}))["run_id"]
    approval = await pending_approval(client, ref, run_id)
    assert DEVICE_MODEL_TOOL_NAMES <= offered
    assert offered.isdisjoint({"nodes.review", "nodes.decide", "gateway.review", "gateway.decide"})
    assert approval["tool_name"] == "node_notify"
    decision = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    for scope in ("session", "always"):
        with pytest.raises(RpcError, match="exige una aprobación nueva"):
            await client.call("approvals.decide", {**decision, "allow": True, "remember": scope})
    assert await client.call("approvals.decide", {**decision, "allow": False}) == {"accepted": True}
    assert (await settle(client, ref, run_id))["action_receipts"] == []
