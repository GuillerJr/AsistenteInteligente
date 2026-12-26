"""Real signed registry and runtime gates with synthetic device effects."""

import asyncio
import json
import secrets
from types import SimpleNamespace

import pytest
from test_device_nodes import Scenario
from test_product_service import model_tool_output, new_session, pending_approval, settle
from test_product_service import product_connection as product_connection

from jarvis_core.device_model_tools import (
    DEVICE_MODEL_TOOL_NAMES,
    DeviceModelTools,
    device_model_tools_allowed,
)
from jarvis_core.device_node_contract import DeviceNodeError
from jarvis_core.node_gateway import LIMIT, METHODS, PROTOCOL, NodeGatewayError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import AgentRuntime, FinalAnswer, ToolProposal
from jarvis_core.tools import ApprovalAuthority


@pytest.fixture
def setup(tmp_path):
    app = Scenario(tmp_path / "nodes")
    app.admit()
    app.online(session_label="PRIVATE SESSION LABEL")

    def restart_generation(owner):
        assert owner == app.owner
        return "a" * 32

    def cleanup_generation(owner):
        assert owner == app.owner
        return None

    device = SimpleNamespace(
        store=app.store,
        _assert_owner=app.assert_owner,
        _canvas_key=secrets.token_bytes(32),
        restart_generation=restart_generation,
        cleanup_generation=cleanup_generation,
        gateway=SimpleNamespace(status=lambda: {
            "running": True, "endpoint": {
                "address": "PRIVATE ADDRESS", "port": 54321, "peers": "PRIVATE NETWORK",
                "certificate_sha256": "PRIVATE FINGERPRINT", "advertised": True,
                "private_key": "PRIVATE KEY",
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
    [target] = app.store.model_notification_targets(app.owner, app.node.client_id, "chat")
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


async def gateway_query(app, service, arguments):
    authority = ApprovalAuthority()
    handle = start(service, authority, "gateway_config", arguments, owner=app.owner)
    outcome = await result(handle)
    assert not authority.list_pending("chat")
    return outcome


async def test_gateway_restart_requires_fresh_approval_and_exact_listener(product_connection):
    service, client, peer, *_ = product_connection
    review = await client.call("gateway.review", {"action": "start", "arguments": {
        "address": "127.0.0.1", "port": 0, "peers": "127.0.0.1/32", "advertise": False,
    }})
    active = await client.call("gateway.decide", {"review_id": review["review_id"],
        "review_digest": review["review_digest"], "approve": True})
    original = active["endpoint"]
    ref = await new_session(client)
    peer.scoped_calls["Consulta sintética"] = [("gateway_config", {
        "action": "config.get", "path": "maintenance.restart_generation",
    })]
    query = await client.call("runs.start", {**ref, "message": "Consulta sintética"})
    await settle(client, ref, query["run_id"])
    generation = model_tool_output(peer.scoped_outputs["Consulta sintética"][0])["value"]
    args = {"action": "restart", "expected_generation": generation}

    async def propose(message):
        peer.scoped_calls[message] = [("gateway", args)]
        run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
        row = await pending_approval(client, ref, run)
        assert row["tool_name"] == "gateway" and row["arguments"] == args
        return run, {**ref, "approval_id": row["approval_id"], "digest": row["digest"]}

    run, params = await propose("Reinicio denegado")
    with pytest.raises(RpcError, match="exige una aprobación nueva"):
        await client.call("approvals.decide", {**params, "allow": True, "remember": "always"})
    assert (await client.call("approvals.decide", {**params, "allow": False}))["accepted"]
    assert (await settle(client, ref, run))["action_receipts"] == []
    assert service.device_management._gateway_generation == generation

    run, params = await propose("Reinicio admitido")
    assert (await client.call("approvals.decide", {**params, "allow": True}))["accepted"]
    assert (await settle(client, ref, run))["status"] == "completed"
    result = model_tool_output(peer.scoped_outputs["Reinicio admitido"][0])
    assert result == {"running": True, "restarted": True,
                      "generation": service.device_management._gateway_generation}
    assert result["generation"] != generation
    assert (await client.call("gateway.status"))["endpoint"] == original

    run, params = await propose("Reinicio con revisión anterior")
    assert (await client.call("approvals.decide", {**params, "allow": True}))["accepted"]
    [receipt] = (await settle(client, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["error"] == "gateway_review_stale"
    assert service.device_management._gateway_generation == result["generation"]


async def test_gateway_cleanup_preserves_an_uncertain_effect_in_the_runtime_receipt(setup):
    app, service = setup
    observed = []

    async def clean(owner, generation, guard):
        guard()
        observed.append((owner, generation))
        raise NodeGatewayError("gateway_cleanup_incomplete", effect_status="unknown")

    service.device_management.restart_for_model = None
    service.device_management.cleanup_for_model = clean
    authority = ApprovalAuthority()
    handle = start(service, authority, "gateway", {"action": "cleanup",
                   "expected_generation": "a" * 32}, owner=app.owner)
    await approve(authority, name="gateway")
    [receipt] = (await result(handle)).tool_results
    assert not receipt.succeeded and receipt.effect_status == "unknown"
    assert receipt.error == "gateway_cleanup_incomplete"
    assert observed == [(app.owner, "a" * 32)]


async def test_gateway_config_get_projects_public_root_section_and_leaf(setup):
    app, service = setup
    expected = {
        "listener": {"running": True, "scope": "private_ipv4"},
        "discovery": {"advertised": True},
        "protocol": {"name": PROTOCOL, "transport": "tls", "signed_requests": True,
                     "max_frame_bytes": LIMIT},
        "peer_access": {"methods": sorted(METHODS), "certificate_pin_required": True},
        "maintenance": {"restart_generation": "a" * 32, "cleanup_generation": None,
                        "service_restart_generation": None, "local_update_generation": None,
                        "local_rollback_generation": None},
    }
    for selector, value in (({}, expected), ({"path": "protocol"}, expected["protocol"]),
                            ({"path": "discovery.advertised"}, True),
                            ({"path": "peer_access.methods"}, sorted(METHODS)),
                            ({"path": "maintenance"}, expected["maintenance"]),
                            ({"path": "maintenance.cleanup_generation"}, None),
                            ({"path": "maintenance.service_restart_generation"}, None),
                            ({"path": "maintenance.local_update_generation"}, None),
                            ({"path": "maintenance.local_rollback_generation"}, None)):
        outcome = await gateway_query(app, service, {"action": "config.get", **selector})
        [receipt] = outcome.tool_results
        assert receipt.succeeded and receipt.verified
        assert json.loads(receipt.output) == {**selector, "value": value, "owner_controlled": True}

    service.device_management.gateway.status = lambda: {"running": False, "endpoint": None}
    outcome = await gateway_query(app, service, {"action": "config.get", "path": "discovery"})
    assert json.loads(outcome.tool_results[0].output)["value"] == {"advertised": False}


async def test_gateway_schema_lookup_describes_only_public_contract_without_reading_status(setup):
    app, service = setup

    def unavailable_status():
        raise AssertionError("Schema lookup does not need the listener state")

    service.device_management.gateway.status = unavailable_status
    outcome = await gateway_query(app, service, {"action": "config.schema.lookup",
                                                 "path": "protocol"})
    [receipt] = outcome.tool_results
    payload = json.loads(receipt.output)
    assert receipt.succeeded and receipt.verified
    assert payload["path"] == "protocol" and payload["owner_controlled"]
    schema = payload["schema"]
    assert schema["type"] == "object" and not schema["additionalProperties"]
    assert set(schema["properties"]) == set(schema["required"]) == {
        "name", "transport", "signed_requests", "max_frame_bytes",
    }
    outcome = await gateway_query(app, service, {"action": "config.schema.lookup",
                                                 "path": "protocol.max_frame_bytes"})
    leaf = json.loads(outcome.tool_results[0].output)["schema"]
    assert leaf == schema["properties"]["max_frame_bytes"]
    assert leaf["type"] == "integer" and leaf["minimum"] == 1 and leaf["description"]
    outcome = await gateway_query(app, service, {"action": "config.schema.lookup",
                                                 "path": "maintenance.restart_generation"})
    leaf = json.loads(outcome.tool_results[0].output)["schema"]
    assert leaf["type"] == ["string", "null"] and "value" not in leaf
    for field in ("service_restart_generation", "local_update_generation",
                  "local_rollback_generation"):
        outcome = await gateway_query(app, service, {"action": "config.schema.lookup",
                                                     "path": "maintenance." + field})
        leaf = json.loads(outcome.tool_results[0].output)["schema"]
        assert leaf["type"] == ["string", "null"] and "value" not in leaf


@pytest.mark.parametrize("action", ["update_local", "rollback_local"])
@pytest.mark.parametrize("key", ["artifact_path", "install_root", "verification_id", "url"])
async def test_gateway_proposal_never_accepts_a_model_selection(setup, action, key):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "gateway", {
        "action": action, "expected_generation": "a" * 32, key: "untrusted",
    }, owner=app.owner)
    outcome = await result(handle)
    assert outcome.status == "failed" and outcome.error == "invalid_arguments"
    assert not outcome.tool_results and not authority.list_pending("chat")


@pytest.mark.parametrize(("action", "path", "code"), [
    ("config.get", "listener.address", "gateway_config_path_not_found"),
    ("config.get", "listener.port", "gateway_config_path_not_found"),
    ("config.get", "listener.certificate_sha256", "gateway_config_path_not_found"),
    ("config.schema.lookup", "authentication.private_key", "gateway_schema_path_not_found"),
    ("config.schema.lookup", "discovery.hostname", "gateway_schema_path_not_found"),
])
async def test_gateway_query_rejects_unknown_or_sensitive_paths(setup, action, path, code):
    app, service = setup
    outcome = await gateway_query(app, service, {"action": action, "path": path})
    [receipt] = outcome.tool_results
    assert not receipt.succeeded and receipt.error == code and not receipt.output


@pytest.mark.parametrize("arguments", [
    {},
    {"action": "config.schema.lookup"},
    {"action": "config.get", "section": "listener"},
    {"action": "config.get", "path": "listener..running"},
    {"action": "config.get", "path": "peer_access.methods[0]"},
    {"action": "config.get", "path": "listener.running\n"},
    {"action": "config.get", "path": "x" * 65},
    {"action": "config.get", "path": []},
    {"action": "config.get", "url": "https://example.com/"},
    {"section": "protocol", "path": "protocol.name"},
])
async def test_gateway_query_validates_exact_public_argument_shapes(setup, arguments):
    app, service = setup
    outcome = await gateway_query(app, service, arguments)
    assert outcome.status == "failed" and outcome.error == "invalid_arguments"
    assert outcome.tool_results == ()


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
    assert app.claim_request("check", claimed)["checked"] is True
    assert app.claim_request("finish", claimed, status="reported",
                             result={"delivered": True})["accepted"]
    settled = await result(handle)
    receipt = settled.tool_results[0]
    assert settled.status == "completed" and receipt.succeeded and not receipt.verified
    payload = json.loads(receipt.output)
    assert payload["work_id"] == claimed["work_id"] and payload["node_reported_delivery"]
    assert payload["effect"] == "reported_unverified" and args["body"] not in receipt.output
    assert app.claim_request("finish", claimed, status="reported",
                             result={"delivered": True})["duplicate"]
    assert app.poll() == []


@pytest.mark.parametrize("change", ["chat", "owner", "capability", "session"])
async def test_notification_target_is_private_to_its_chat_and_generation(setup, change):
    app, service = setup
    args = notification_args(app)
    authority = ApprovalAuthority()
    session = "chat-b" if change == "chat" else "chat"
    owner = app.second_owner if change == "owner" else app.owner
    handle = start(service, authority, "node_notify", args, owner=owner, session_id=session)
    await eventually(lambda: authority.list_pending(session))
    if change in {"capability", "session"}:
        if change == "capability":
            app.peer("presence", {"status": "ready", "capabilities": []})
        else:
            app.peer("sessions", {"sessions": []})
        app.online(session_label="PRIVATE SESSION LABEL")
    [target] = app.store.model_notification_targets(owner, app.node.client_id, session)
    assert target["target"] != args["target"]
    await approve(authority, session_id=session)
    receipt = (await result(handle)).tool_results[0]
    assert not receipt.succeeded and receipt.error == "node_model_target_changed"
    assert app.poll() == []


async def test_notification_revocation_after_authorize_blocks_check_and_late_success(setup):
    app, service = setup
    authority = ApprovalAuthority()
    handle = start(service, authority, "node_notify", notification_args(app), owner=app.owner)
    await approve(authority)
    [claim] = await eventually(app.poll)
    assert app.claim_request("authorize", claim)["authorized"]
    assert app.claim_request("check", claim)["checked"]
    authority.revoke("chat")
    with pytest.raises(DeviceNodeError, match="node_model_authority_stale"):
        app.claim_request("check", claim)
    with pytest.raises(DeviceNodeError, match="node_model_authority_stale"):
        app.claim_request("finish", claim, status="reported", result={"delivered": True})
    receipt = (await result(handle)).tool_results[0]
    assert not receipt.succeeded and receipt.effect_status == "unknown"
    assert app.status(claim)["status"] == "unknown"
    assert app.poll() == []


@pytest.mark.parametrize("status", ["failed", "unknown"])
async def test_notification_without_delivery_confirmation_does_not_replay(setup, status):
    app, service = setup
    authority = ApprovalAuthority()
    args = notification_args(app)
    handle = start(service, authority, "node_notify", args, owner=app.owner)
    await approve(authority)
    [claim] = await eventually(app.poll)
    assert app.claim_request("authorize", claim)["authorized"]
    assert app.claim_request("check", claim)["checked"]
    assert app.claim_request("finish", claim, status=status, result={})["accepted"]
    receipt = (await result(handle)).tool_results[0]
    assert not receipt.succeeded and not receipt.verified and receipt.effect_status == "unknown"
    payload = json.loads(receipt.output)
    assert payload["status"] == status and payload["node_reported_delivery"] is False
    assert payload["work_id"] == claim["work_id"]
    assert args["body"] not in receipt.output and args["title"] not in receipt.output
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("finish", claim, status="reported", result={"delivered": True})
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
        app.claim_request("check", claimed)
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
