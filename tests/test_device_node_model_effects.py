"""Signed owner IPC and pinned TLS node transport with synthetic effects."""

import asyncio
import base64
import hashlib
import json
from dataclasses import replace

import pytest
from test_product_service import model_tool_output, new_session, pending_approval, settle
from test_product_service import product_connection as product_connection
from test_service_media import admit, imported

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.media_documents import MediaError
from jarvis_core.node_client import DeviceClient
from jarvis_core.node_gateway import NodeGatewayClient
from jarvis_core.protocol import LocalRpcClient, RpcError

COMMANDS = {
    "camera.snapshot", "screen.snapshot", "location.current", "file.read", "file.write",
}
SESSION = {"id": "desk" + "a" * 76, "label": "ETIQUETA PRIVADA SINTÉTICA"}
NODE_LABEL = "NODO PRIVADO SINTÉTICO"
LOCATION = {"latitude": 12.5, "longitude": -78.25, "accuracy_m": 31.0}
FILE = b"CONTENIDO DE ARCHIVO SINTETICO 751"
JPEG = b"\xff\xd8\xffFOTO SINTETICA\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\nPANTALLA SINTETICA"


async def _control(owner, prefix, action, arguments):
    review = await owner.call(prefix + ".review", {"action": action, "arguments": arguments})
    return await owner.call(prefix + ".decide", {
        "review_id": review["review_id"], "review_digest": review["review_digest"],
        "approve": True,
    })


async def _online(node, commands=COMMANDS, *, model_checks=True):
    presence = {"status": "ready", "capabilities": sorted(commands)}
    if model_checks:
        presence["model_effect_checks"] = True
    await node.request("presence", presence)
    await node.request("sessions", {"sessions": [SESSION]})


@pytest.fixture
async def paired_node(product_connection):
    service, owner, peer, *_ = product_connection
    await owner.call("product.initialize")
    gateway = await _control(owner, "gateway", "start", {
        "address": "127.0.0.1", "port": 0, "peers": "127.0.0.1/32", "advertise": False,
    })
    endpoint = gateway["endpoint"]
    transport = NodeGatewayClient(
        endpoint["address"], endpoint["port"], endpoint["certificate_sha256"],
    )
    node = DeviceClient(transport, ClientIdentity.generate())
    pair = await node.request("pair", {
        "label": NODE_LABEL, "platform": "macos",
        "capabilities": sorted(COMMANDS | {"notification.show"}),
    })
    assert pair["status"] == "pending"
    assert pair["node_id"] == node.identity.client_id
    admitted = await _control(owner, "nodes", "pair", {"node_id": pair["node_id"]})
    assert admitted["status"] == "paired"
    await _online(node)
    return service, owner, peer, node, await new_session(owner)


async def _pending(owner, peer, ref, request, arguments):
    peer.scoped_calls[request] = [("nodes", arguments)]
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    review = await pending_approval(owner, ref, run)
    assert review["tool_name"] == "nodes" and review["arguments"] == arguments
    decision = {**ref, "approval_id": review["approval_id"], "digest": review["digest"]}
    return run, review, decision


async def _poll(node):
    return (await node.request("poll", {"limit": 1}))["work"]


async def _claim(node):
    async with asyncio.timeout(5):
        while not (work := await _poll(node)):
            await asyncio.sleep(0.01)
    [claim] = work
    return claim


async def _node_action(node, method, claim, **extra):
    return await node.request(method, {
        **{key: claim[key] for key in ("work_id", "claim")}, **extra,
    })


async def _targets(owner, peer, ref, node, request="Destinos de prueba"):
    node_id = node.identity.client_id
    peer.scoped_calls[request] = [("node_describe", {"node_id": node_id})]
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    assert (await settle(owner, ref, run))["status"] == "completed"
    data = model_tool_output(peer.scoped_outputs[request][0])
    assert NODE_LABEL not in json.dumps(data, ensure_ascii=False)
    assert SESSION["label"] not in json.dumps(data, ensure_ascii=False)
    return {row["command"]: {**row, "node_id": node_id} for row in data["device_targets"]}


def _binary(data):
    return {"data_base64": base64.b64encode(data).decode(),
            "sha256": hashlib.sha256(data).hexdigest()}


def _identity(attachment):
    return {key: attachment[key] for key in ("attachment_id", "sha256")}


def _destination(arguments, review):
    row = review["node_destination"]
    assert {key: row[key] for key in ("command", "node_id", "node_session_id", "target")} == {
        key: arguments[key] for key in ("command", "node_id", "node_session_id", "target")
    }
    assert row["node_label"] == NODE_LABEL and row["session_label"] == SESSION["label"]
    return row


async def _allow(owner, review, decision):
    proof = {"destination_digest": review["node_destination"]["digest"]}
    assert (await owner.call("approvals.decide", {**decision, **proof, "allow": True}))["accepted"]


async def _read_attachment(owner, ref, attachment):
    return await owner.call("media.read", {**ref, **_identity(attachment), "offset": 0})


@pytest.mark.parametrize(("command", "extra", "reported"), [
    ("camera.snapshot", {"camera_id": "a" * 64},
     {**_binary(JPEG), "mime_type": "image/jpeg"}),
    ("screen.snapshot", {"surface_id": "b" * 32},
     {**_binary(PNG), "mime_type": "image/png"}),
    ("location.current", {}, LOCATION),
    ("file.read", {"selection_id": "c" * 32}, _binary(FILE)),
    ("file.write", {"selection_id": "d" * 32},
     {"sha256": _binary(FILE)["sha256"], "bytes": len(FILE)}),
])
async def test_five_effects_require_exact_host_and_node_approval(
    paired_node, monkeypatch, command, extra, reported,
):
    service, owner, peer, node, ref = paired_node
    targets = await _targets(owner, peer, ref, node)
    assert set(targets) == COMMANDS
    assert len({row["target"] for row in targets.values()}) == len(COMMANDS)
    assert all(row["node_session_id"] == SESSION["id"] for row in targets.values())
    source = await imported(owner, ref, FILE, "seleccion.txt") if command == "file.write" else None
    arguments = {**targets[command], **extra, **(_identity(source) if source else {})}
    request = "Efecto sintético"
    run, review, decision = await _pending(owner, peer, ref, request, arguments)
    destination = _destination(arguments, review)
    if source:
        assert destination["attachment"] == {
            **_identity(source), "name": "seleccion.txt", "mime": "text/plain", "bytes": len(FILE),
        }
    else:
        assert destination["attachment"] is None
    for overrides in (
        {},
        {"destination_digest": "0" * 64},
        {"destination_digest": destination["digest"], "remember": "session"},
        {"destination_digest": destination["digest"], "remember": "always"},
    ):
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {**decision, **overrides, "allow": True})
    assert await _poll(node) == []
    await _allow(owner, review, decision)
    assert await owner.call("approvals.decide", {
        **decision, "destination_digest": destination["digest"], "allow": True,
    }) == {"accepted": False}
    if source:
        registry = service.device_management.store.document
        async with asyncio.timeout(5):
            while not (queued := list(registry.read()["work"].values())):
                await asyncio.sleep(0.01)
        [staged] = queued
        assert staged["status"] == "queued"
        assert staged["arguments"] == {
            **extra, "sha256": source["sha256"], "bytes": len(FILE),
        }
        assert _binary(FILE)["data_base64"] not in registry.path.read_text()
    claim = await _claim(node)
    assert claim["node_id"] == node.identity.client_id and claim["session_id"] == SESSION["id"]
    assert claim["command"] == command and claim["recheck_before_effect"] is True
    write_meta = {"sha256": _binary(FILE)["sha256"], "bytes": len(FILE)} if source else {}
    assert claim["arguments"] == {**extra, **write_meta}
    if source:
        # The claim only carries reviewed metadata. A preauthorization check
        # cannot release the bytes the node will eventually write.
        stored_state = service.device_management.store.document.path.read_text()
        assert _binary(FILE)["data_base64"] not in stored_state
        assert _binary(FILE)["data_base64"] not in json.dumps(claim)
        with pytest.raises(RpcError, match="node_claim_invalid"):
            await _node_action(node, "check", claim)
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "finish", claim, status="reported", result=reported)
    assert (await _node_action(node, "authorize", claim))["authorized"] is True
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "authorize", claim)
    checked = await _node_action(node, "check", claim)
    assert checked["checked"] is True
    if source:
        assert checked["payload"] == _binary(FILE)
    else:
        assert "payload" not in checked
    assert (await _node_action(node, "finish", claim, status="reported", result=reported))[
        "accepted"
    ] is True

    settled = await settle(owner, ref, run)
    [receipt] = settled["action_receipts"]
    assert settled["status"] == "completed" and receipt["succeeded"] and not receipt["verified"]
    payload = model_tool_output(peer.scoped_outputs[request][0])
    assert payload == json.loads(receipt["output"])
    assert {key: payload[key] for key in (
        "work_id", "node_id", "node_session_id", "status", "effect", "command",
    )} == {
        "work_id": claim["work_id"], "node_id": node.identity.client_id,
        "node_session_id": SESSION["id"], "status": "reported",
        "effect": "reported_unverified", "command": command,
    }
    assert "data_base64" not in receipt["output"]
    assert "claim" not in payload and "arguments" not in payload
    assert NODE_LABEL not in receipt["output"] and SESSION["label"] not in receipt["output"]
    if command in {"camera.snapshot", "screen.snapshot"}:
        attachment = payload["attachment"]
        assert attachment["sha256"] == reported["sha256"]
        assert attachment["mime"] == reported["mime_type"]
        assert (await _read_attachment(owner, ref, attachment))["data_base64"] == (
            reported["data_base64"]
        )
        other = await new_session(owner)
        with pytest.raises(RpcError):
            await _read_attachment(owner, other, attachment)
    elif command == "location.current":
        assert payload["location"] == LOCATION
    elif command == "file.read":
        assert payload["transfer"] == {"sha256": reported["sha256"], "bytes": len(FILE)}
        assert (await owner.call("media.list", ref))["attachments"] == []
    else:
        assert payload["transfer"] == reported
    stored = await owner.call("nodes.work.get", {"work_id": claim["work_id"]})
    assert stored["result"] == reported
    if command == "file.read":
        store = service.device_management.store
        expire = stored["settled_at"] + 3_600
        with monkeypatch.context() as patch:
            patch.setattr(store, "clock", lambda: expire)
            expired = await owner.call("nodes.work.get", {"work_id": claim["work_id"]})
            assert expired["status"] == "reported" and expired["result"] is None
            assert await _poll(node) == []
            assert reported["data_base64"] not in store.document.path.read_text()
    assert await _poll(node) == []


async def test_target_references_do_not_cross_chats_connections_or_commands(paired_node):
    _, owner, peer, node, ref = paired_node
    targets = await _targets(owner, peer, ref, node)
    origin = targets["location.current"]
    other = await new_session(owner)
    other_targets = await _targets(owner, peer, other, node, "Destinos del otro chat")
    assert other_targets["location.current"]["target"] != origin["target"]

    async def refuse(scope, request, args):
        run, review, decision = await _pending(owner, peer, scope, request, args)
        assert "node_destination" not in review
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {
                **decision, "allow": True, "destination_digest": "1" * 64,
            })
        assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
        assert (await settle(owner, scope, run))["action_receipts"] == []
        assert await _poll(node) == []

    await refuse(other, "Destino de otra conversación", origin)
    await refuse(ref, "Destino de otro comando",
                 {**origin, "target": targets["file.read"]["target"]})
    run, review, decision = await _pending(owner, peer, ref, "Destino pendiente", origin)
    old = _destination(origin, review)
    await node.request("presence", {"status": "offline", "capabilities": []})
    await _online(node)
    assert "node_destination" not in await pending_approval(owner, ref, run)
    with pytest.raises(RpcError):
        await owner.call("approvals.decide", {
            **decision, "allow": True, "destination_digest": old["digest"],
        })
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    await settle(owner, ref, run)
    reconnected = await _targets(owner, peer, ref, node, "Destinos tras reconectar")
    assert reconnected["location.current"]["target"] != origin["target"]
    assert await _poll(node) == []


async def test_legacy_node_without_recheck_retains_owner_control_only(paired_node):
    _, owner, peer, node, ref = paired_node
    await _online(node, model_checks=False)
    assert await _targets(owner, peer, ref, node) == {}
    direct = await _control(owner, "nodes", "invoke", {
        "node_id": node.identity.client_id, "session_id": SESSION["id"],
        "request_id": "owner-direct-synthetic", "command": "location.current",
        "arguments": {}, "ttl_seconds": 60,
    })
    claim = await _claim(node)
    assert claim["work_id"] == direct["work_id"] and "recheck_before_effect" not in claim
    assert (await _node_action(node, "authorize", claim))["authorized"] is True
    assert (await _node_action(node, "finish", claim, status="reported", result=LOCATION))[
        "accepted"
    ] is True
    assert (await owner.call("nodes.work.get", {"work_id": claim["work_id"]}))["result"] == LOCATION


async def test_notification_crosses_signed_chat_and_tls_with_exact_receipt(paired_node):
    _, owner, peer, node, ref = paired_node
    await _online(node, {"notification.show"})
    node_id = node.identity.client_id
    lookup = "Localizar la mesa de avisos"
    await _targets(owner, peer, ref, node, lookup)
    [target] = model_tool_output(peer.scoped_outputs[lookup][0])["notification_targets"]
    request = "Mostrar aviso sintético"
    content = {"title": "TÍTULO LOCAL 7162", "body": "MENSAJE LOCAL 2391"}
    arguments = {"node_id": node_id, **target, **content}
    peer.scoped_calls[request] = [("node_notify", arguments)]
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    approval = await pending_approval(owner, ref, run)
    assert approval["tool_name"] == "node_notify" and approval["arguments"] == arguments
    assert await _poll(node) == []
    assert (await owner.call("approvals.decide", {
        **ref, "approval_id": approval["approval_id"], "digest": approval["digest"], "allow": True,
    }))["accepted"]
    claim = await _claim(node)
    assert claim["command"] == "notification.show" and claim["arguments"] == content
    assert claim["session_id"] == SESSION["id"] and claim["node_id"] == node_id
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "check", claim)
    assert (await _node_action(node, "authorize", claim))["authorized"]
    assert await _node_action(node, "check", claim) == {
        "checked": True, "expires_at": claim["expires_at"],
    }
    with pytest.raises(RpcError, match="node_params_invalid"):
        await _node_action(node, "finish", claim, status="reported", result={"accepted": True})
    completed = {"status": "reported", "result": {"delivered": True}}
    assert (await _node_action(node, "finish", claim, **completed))["accepted"]
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    payload = model_tool_output(peer.scoped_outputs[request][0])
    assert receipt["succeeded"] and not receipt["verified"]
    assert payload == json.loads(receipt["output"]) == {
        "work_id": claim["work_id"], "node_id": node_id, "node_session_id": SESSION["id"],
        "node_reported_delivery": True, "status": "reported", "effect": "reported_unverified",
    }
    assert (await _node_action(node, "finish", claim, **completed))["duplicate"]
    assert await _poll(node) == []


async def test_failed_location_keeps_diagnostics_local_and_cannot_be_replaced(paired_node):
    service, owner, peer, node, ref = paired_node
    request = "Ubicación con diagnóstico reservado al Mac"
    arguments = (await _targets(owner, peer, ref, node))["location.current"]
    run, review, decision = await _pending(owner, peer, ref, request, arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    assert (await _node_action(node, "authorize", claim))["authorized"]
    assert (await _node_action(node, "check", claim))["checked"]
    diagnostic = "ERROR PRIVADO SIMULADO 9821"
    for leaked in (LOCATION, {"detail": diagnostic}):
        with pytest.raises(RpcError, match="node_params_invalid"):
            await _node_action(node, "finish", claim, status="failed", result=leaked)
    assert (await _node_action(node, "finish", claim, status="failed", result={}))["accepted"]
    assert (await _node_action(node, "finish", claim, status="failed", result={}))["duplicate"]
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "finish", claim, status="reported", result=LOCATION)
    work = await owner.call("nodes.work.get", {"work_id": claim["work_id"]})
    assert work["status"] == "failed" and work["result"] is None
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert json.loads(receipt["output"]) == {
        "work_id": claim["work_id"], "node_id": node.identity.client_id,
        "node_session_id": SESSION["id"], "command": "location.current",
        "status": "failed", "effect": "reported_unverified",
    }
    registry = service.device_management.store.document.path.read_text()
    # An uncertain effect stops the turn before the provider gets an output.
    assert request not in peer.scoped_outputs
    for marker in (diagnostic, "latitude", "longitude", "accuracy_m"):
        assert marker not in registry and marker not in json.dumps(receipt)
    assert await _poll(node) == []


async def test_decline_on_either_mac_keeps_the_effect_absent(paired_node):
    _, owner, peer, node, ref = paired_node
    arguments = (await _targets(owner, peer, ref, node))["location.current"]
    run, _, decision = await _pending(owner, peer, ref, "Denegación del dueño", arguments)
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert not (await settle(owner, ref, run))["action_receipts"]
    assert await _poll(node) == []

    run, review, decision = await _pending(owner, peer, ref, "Denegación en el nodo", arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    assert (await _node_action(node, "finish", claim, status="denied", result={}))["accepted"]
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    payload = json.loads(receipt["output"])
    assert payload["status"] == "denied" and payload["effect"] == "none"
    assert "location" not in payload
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "authorize", claim)
    assert await _poll(node) == []


async def test_node_rejects_changed_file_selection_after_host_approval(paired_node):
    service, owner, peer, node, ref = paired_node
    source = await imported(owner, ref, FILE, "seleccion.txt")
    target = (await _targets(owner, peer, ref, node))["file.write"]
    arguments = {**target, "selection_id": "a" * 32, **_identity(source)}
    run, review, decision = await _pending(owner, peer, ref, "Selección alterada", arguments)
    await _allow(owner, review, decision)
    registry = service.device_management.store.document
    async with asyncio.timeout(5):
        while not (queued := list(registry.read()["work"])):
            await asyncio.sleep(0.01)
    [work_id] = queued

    def change_selection(state):
        row = state["work"][work_id]
        assert row["status"] == "queued" and row["arguments"]["selection_id"] == "a" * 32
        row["arguments"]["selection_id"] = "b" * 32
        return state

    registry.update(change_selection)
    assert await _poll(node) == []
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    payload = json.loads(receipt["output"])
    assert payload["work_id"] == work_id
    assert payload["status"] == "cancelled" and payload["effect"] == "none"
    assert "transfer" not in payload
    assert _binary(FILE)["data_base64"] not in registry.path.read_text()
    assert await _poll(node) == []


async def test_node_can_decline_file_write_before_receiving_its_payload(paired_node):
    service, owner, peer, node, ref = paired_node
    source = await imported(owner, ref, FILE, "seleccion.txt")
    target = (await _targets(owner, peer, ref, node))["file.write"]
    arguments = {**target, "selection_id": "a" * 32, **_identity(source)}
    run, review, decision = await _pending(owner, peer, ref, "No enviar archivo", arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    assert claim["arguments"] == {
        "selection_id": "a" * 32, "sha256": source["sha256"], "bytes": len(FILE),
    }
    assert "data_base64" not in json.dumps(claim)
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "check", claim)
    assert (await _node_action(node, "finish", claim, status="denied", result={}))["accepted"]
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "check", claim)
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    assert "transfer" not in json.loads(receipt["output"])
    registry = service.device_management.store.document.path.read_text()
    assert _binary(FILE)["data_base64"] not in registry
    assert await _poll(node) == []


async def test_file_transfer_revalidates_source_at_the_final_node_check(paired_node, monkeypatch):
    service, owner, peer, node, ref = paired_node
    source = await imported(owner, ref, FILE, "seleccion.txt")
    target = (await _targets(owner, peer, ref, node))["file.write"]
    args = {**target, "selection_id": "a" * 32, **_identity(source)}
    run, review, decision = await _pending(owner, peer, ref, "Fuente revocada", args)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    assert (await _node_action(node, "authorize", claim))["authorized"] is True

    def revoked(*args, **kwargs):
        raise MediaError("media_attachment_revoked")

    monkeypatch.setattr(service._media_store(), "read", revoked)
    with pytest.raises(RpcError, match="node_source_attachment_changed"):
        await _node_action(node, "check", claim)
    assert (await owner.call("runs.cancel", {**ref, "run_id": run}))["accepted"]
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert "transfer" not in json.loads(receipt["output"])
    assert await _poll(node) == []


@pytest.mark.parametrize("dispatched", [False, True])
async def test_revoking_an_approved_node_claim_blocks_the_next_effect(paired_node, dispatched):
    _, owner, peer, node, ref = paired_node
    arguments = (await _targets(owner, peer, ref, node))["location.current"]
    run, review, decision = await _pending(owner, peer, ref, "Revocación sintética", arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    if dispatched:
        assert (await _node_action(node, "authorize", claim))["authorized"] is True
    await owner.call("approvals.revoke", ref)
    with pytest.raises(RpcError, match=r"node_model_authority_stale|node_claim_invalid"):
        await _node_action(node, "check" if dispatched else "authorize", claim)
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and not receipt["verified"]
    assert receipt["effect_status"] == ("unknown" if dispatched else "known")
    payload = json.loads(receipt["output"])
    assert payload["status"] == ("unknown" if dispatched else "cancelled")
    assert "location" not in payload
    with pytest.raises(RpcError, match="node_claim_invalid"):
        await _node_action(node, "finish", claim, status="reported", result=LOCATION)
    assert await _poll(node) == []


async def test_node_deadline_expires_an_authorized_capture_without_retaining_late_data(
    paired_node, monkeypatch,
):
    service, owner, peer, node, ref = paired_node
    store = service.device_management.store
    now = store._now()
    monkeypatch.setattr(store, "clock", lambda: now)
    target = (await _targets(owner, peer, ref, node))["camera.snapshot"]
    arguments = {**target, "camera_id": "a" * 64}
    run, review, decision = await _pending(owner, peer, ref, "Foto con plazo", arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    assert (await _node_action(node, "authorize", claim))["authorized"] is True
    now = claim["expires_at"] - 1
    assert (await _node_action(node, "check", claim))["checked"] is True
    now = claim["expires_at"]
    with pytest.raises(RpcError, match=r"node_claim_invalid|node_claim_expired"):
        await _node_action(node, "finish", claim, status="reported", result={
            **_binary(JPEG), "mime_type": "image/jpeg",
        })
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert (await owner.call("nodes.work.get", {"work_id": claim["work_id"]}))["result"] is None
    assert (await owner.call("media.list", ref))["attachments"] == []
    assert await _poll(node) == []


async def test_uncertain_local_capture_import_retains_effect_uncertainty(paired_node, monkeypatch):
    service, owner, peer, node, ref = paired_node
    target = (await _targets(owner, peer, ref, node))["screen.snapshot"]
    arguments = {**target, "surface_id": "a" * 32}
    run, review, decision = await _pending(owner, peer, ref, "Pantalla incierta", arguments)
    await _allow(owner, review, decision)
    claim = await _claim(node)
    await _node_action(node, "authorize", claim)
    await _node_action(node, "check", claim)

    def uncertain(*args, **kwargs):
        raise MediaError("media_publication_unknown", effect_status="unknown")

    monkeypatch.setattr(service._media_store(), "ingest_bytes", uncertain)
    result = {**_binary(PNG), "mime_type": "image/png"}
    assert (await _node_action(node, "finish", claim, status="reported", result=result))["accepted"]
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    payload = json.loads(receipt["output"])
    assert payload["work_id"] == claim["work_id"] and "attachment" not in payload
    assert await _poll(node) == []


async def test_file_write_source_is_exact_after_approval(paired_node, monkeypatch):
    service, owner, peer, node, ref = paired_node
    source = await imported(owner, ref, FILE, "seleccion.txt")
    target = (await _targets(owner, peer, ref, node))["file.write"]
    arguments = {**target, "selection_id": "a" * 32, **_identity(source)}
    run, review, decision = await _pending(owner, peer, ref, "Traslado exacto", arguments)
    assert review["node_destination"]["attachment"]["name"] == "seleccion.txt"
    store = service._media_store()
    original_list, original_read = store.list, store.read
    original_decide = service.authority.decide

    def renamed(*args, **kwargs):
        return [replace(row, name="otro.txt") for row in original_list(*args, **kwargs)]

    def read_renamed(*args, **kwargs):
        source = original_read(*args, **kwargs)
        return replace(source, manifest=replace(source.manifest, name="otro.txt"))

    def decide_then_rename(*args, **kwargs):
        accepted = original_decide(*args, **kwargs)
        assert accepted and kwargs["review_digest"] == review["node_destination"]["digest"]
        monkeypatch.setattr(store, "list", renamed)
        monkeypatch.setattr(store, "read", read_renamed)
        return accepted

    monkeypatch.setattr(service.authority, "decide", decide_then_rename)
    await _allow(owner, review, decision)
    [receipt] = (await settle(owner, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    assert await _poll(node) == []


async def test_other_owner_cannot_reuse_a_node_approval_or_read_its_result(paired_node):
    service, owner, peer, node, ref = paired_node
    arguments = (await _targets(owner, peer, ref, node))["location.current"]
    identity = ClientIdentity.generate()
    await admit(owner, identity)
    async with LocalRpcClient(service.directory, identity=identity) as other:
        run, review, decision = await _pending(owner, peer, ref, "Identidad del dueño", arguments)
        with pytest.raises(RpcError):
            await other.call("approvals.decide", {
                **decision, "allow": True,
                "destination_digest": review["node_destination"]["digest"],
            })
        assert await _poll(node) == []
        await _allow(owner, review, decision)
        claim = await _claim(node)
        await _node_action(node, "authorize", claim)
        await _node_action(node, "check", claim)
        await _node_action(node, "finish", claim, status="reported", result=LOCATION)
        assert (await settle(owner, ref, run))["status"] == "completed"
        with pytest.raises(RpcError, match="node_work_not_found"):
            await other.call("nodes.work.get", {"work_id": claim["work_id"]})


async def test_file_write_refuses_cross_chat_and_oversized_sources(paired_node):
    _, owner, peer, node, ref = paired_node
    target = (await _targets(owner, peer, ref, node))["file.write"]
    other = await new_session(owner)
    foreign = await imported(owner, other, FILE, "otro-chat.txt")
    oversized = await imported(owner, ref, b"a" * (96 * 1024 + 1), "demasiado.txt")
    for source, prompt in (
        (foreign, "Adjunto de otro chat"),
        (oversized, "Adjunto fuera del límite"),
    ):
        args = {**target, "selection_id": "a" * 32, **_identity(source)}
        run, review, decision = await _pending(owner, peer, ref, prompt, args)
        assert "node_destination" not in review
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {
                **decision, "allow": True, "destination_digest": "f" * 64,
            })
        assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
        assert (await settle(owner, ref, run))["action_receipts"] == []
        assert await _poll(node) == []


async def test_temporary_chat_does_not_offer_model_device_effects(paired_node, monkeypatch):
    _, owner, peer, node, _ = paired_node
    offered = set()
    original_chat = peer.chat

    async def observe(message, **kwargs):
        offered.update(spec["name"] for spec in kwargs["tool_specs"])
        return await original_chat(message, **kwargs)

    monkeypatch.setattr(peer, "chat", observe)
    ref = await new_session(owner, temporary=True)
    run = (await owner.call("runs.start", {**ref, "message": "Chat temporal"}))["run_id"]
    assert (await settle(owner, ref, run))["status"] == "completed"
    assert "nodes" not in offered
    assert await _poll(node) == []


@pytest.mark.parametrize(("command", "overrides"), [
    ("camera.snapshot", {"camera_id": "../camera"}),
    ("screen.snapshot", {"surface_id": "id de ventana"}),
    ("location.current", {"include_address": True}),
    ("file.read", {"selection_id": "/private/tmp/synthetic.txt"}),
    ("file.write", {"selection_id": "f" * 32, **_binary(FILE)}),
])
async def test_model_never_approves_native_paths_or_raw_bytes(paired_node, command, overrides):
    _, owner, peer, node, ref = paired_node
    targets = await _targets(owner, peer, ref, node)
    request = "Parámetros inválidos"
    peer.scoped_calls[request] = [("nodes", {**targets[command], **overrides})]
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    rejected = await settle(owner, ref, run)
    assert rejected["status"] == "failed" and rejected["error"] == "invalid_arguments"
    assert rejected["action_receipts"] == []
    assert not (await owner.call("approvals.list", {**ref, "run_id": run}))["approvals"]
    assert await _poll(node) == []
