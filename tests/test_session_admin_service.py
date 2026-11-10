"""Exercise session administration through signed IPC and the provider tool loop."""

import json
from uuid import uuid4

import pytest
from test_product_service import (
    coordinate,
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    product_connection,
    settle,
)

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.state import SessionRef

__all__ = ["product_connection"]


async def _start(client, peer, origin, arguments):
    message = "administrar sesiones " + uuid4().hex
    peer.scoped_calls[message] = [("sessions", arguments)]
    run = (await client.call("runs.start", {**origin, "message": message}))["run_id"]
    return message, run


async def _apply(client, peer, origin, arguments):
    message, run = await _start(client, peer, origin, arguments)
    approval = await pending_approval(client, origin, run)
    assert approval["tool_name"] == "sessions"
    assert approval["arguments"] == arguments
    assert (await decide(client, origin, approval))["accepted"]
    receipt = await settle(client, origin, run)
    assert receipt["status"] == "completed"
    return peer.scoped_outputs[message][0], receipt["action_receipts"][0]


def _scope(snapshot):
    return {key: snapshot[key] for key in ("workspace_id", "security_generation")}


def _target(row):
    return {"session_id": row["session_id"], "expected_revision": row["revision"],
            "expected_title": row["title"]}


async def _admit(service, owner, clients):
    identity = ClientIdentity.generate()
    review = await owner.call("clients.review", {"public_key": identity.public_key,
                                                 "scope": "owner", "expected_revision": 1})
    await owner.call("clients.admit", {key: review[key] for key in ("review_id", "review_digest")})
    other = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    clients.append(other)
    await other.connect()
    return identity.client_id, other


async def test_signed_session_admin_groups_batch_and_responsibility_do_not_share_history(
        product_connection):
    service, owner, peer, root, identity, clients = product_connection
    await initialize(owner)
    origin = await new_session(owner, title="Organización")
    a = await new_session(owner, title="Chat sintético A")
    b = await new_session(owner, title="Chat sintético B")
    service.store.append_message(SessionRef(a["session_id"]), "user", "HISTORIAL_SINTETICO_A_062")
    private_path = root / "otra-carpeta"
    private_path.mkdir(mode=0o700)
    workspace = await coordinate(owner, origin, "workspace.register", {
        "path": str(private_path), "name": "Carpeta aparte",
    })
    elsewhere = await new_session(owner, title="Chat de otro espacio",
                                  workspace_id=workspace["workspace_id"])
    other_id, other = await _admit(service, owner, clients)
    result, receipt = await _apply(owner, peer, origin, {"action": "list"})
    snapshot = model_tool_output(result)
    rows = {row["session_id"]: row for row in snapshot["sessions"]}
    assert set(rows) == {origin["session_id"], a["session_id"], b["session_id"]}
    assert "HISTORIAL_SINTETICO" not in json.dumps(result)
    assert json.loads(receipt["output"]) == {"action": "list", "session_count": 3}
    assert receipt["output_truncated"]
    scope = _scope(snapshot)
    group = model_tool_output((await _apply(owner, peer, origin, {
        "action": "group_create", "name": "Investigación", **scope,
    }))[0])["group"]
    assert group["member_count"] == 0
    patch = {"action": "patch_many", **scope, "group_id": group["group_id"],
             "targets": [_target(rows[ref["session_id"]]) for ref in (a, b)],
             "changes": {"pinned": True, "group": "Investigación"}}
    patched = model_tool_output((await _apply(owner, peer, origin, patch))[0])["sessions"]
    assert [(row["revision"], row["pinned"], row["group"]) for row in patched] == [
        (2, True, "Investigación"), (2, True, "Investigación"),
    ]
    current_group = model_tool_output((await _apply(owner, peer, origin, {
        "action": "list", "group_name": "Investigación", "limit": 1,
    }))[0])["groups"][0]
    assert len(current_group["targets"]) == 2
    renamed = model_tool_output((await _apply(owner, peer, origin, {
        "action": "group_rename", **scope, "name": current_group["name"], "new_name": "Pruebas",
        "group_id": current_group["group_id"], "expected_group_revision": current_group["revision"],
        "targets": current_group["targets"],
    }))[0])
    assert renamed["group"]["name"] == "Pruebas"
    assert renamed["group"]["group_id"] == group["group_id"]
    row_a = next(row for row in renamed["sessions"] if row["session_id"] == a["session_id"])
    assigned, assignment_receipt = await _apply(owner, peer, origin, {
        "action": "assign_owner", **scope, "target": _target(row_a),
        "assignee": {"kind": "client", "id": other_id},
    })
    assert model_tool_output(assigned)["sessions"][0]["assignment"] == {
        "kind": "client", "id": other_id, "assigned_by": identity.client_id,
    }
    assert other_id not in assignment_receipt["output"]
    binding = (await owner.call("product.snapshot", a))["binding"]
    assert binding["owner_id"] == identity.client_id and binding["members"] == []
    assert (await other.call("sessions.list", {"temporary": False}))["sessions"] == []
    with pytest.raises(RpcError):
        await other.call("sessions.messages", a)
    selected_group = model_tool_output((await _apply(owner, peer, origin, {
        "action": "list", "group_name": "Pruebas",
    }))[0])["groups"][0]
    deleted = model_tool_output((await _apply(owner, peer, origin, {
        "action": "group_delete", **scope, "name": selected_group["name"],
        "group_id": selected_group["group_id"],
        "expected_group_revision": selected_group["revision"],
        "targets": selected_group["targets"],
    }))[0])
    assert all(row["group"] is None and row["pinned"] for row in deleted["sessions"])
    assert not (await owner.call("product.snapshot", elsewhere))["binding"]["pinned"]


async def test_signed_session_admin_denial_cancellation_and_title_race_leave_batch_unchanged(
        product_connection):
    _, owner, peer, _, _, _ = product_connection
    await initialize(owner)
    origin = await new_session(owner)
    a = await new_session(owner, title="A antes")
    b = await new_session(owner, title="B antes")
    snapshot = model_tool_output((await _apply(owner, peer, origin, {"action": "list"}))[0])
    targets = [_target(row) for row in snapshot["sessions"]
               if row["session_id"] != origin["session_id"]]
    patch = {"action": "patch_many", **_scope(snapshot), "targets": targets,
             "changes": {"pinned": True}}

    _, run = await _start(owner, peer, origin, patch)
    approval = await pending_approval(owner, origin, run)
    decision = {**origin, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    with pytest.raises(RpcError, match="aprobación nueva"):
        await owner.call("approvals.decide", {**decision, "allow": True, "remember": "session"})
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    denial = await settle(owner, origin, run)
    assert denial["error"] == "approval_denied" and denial["outcome"] == "known"

    _, run = await _start(owner, peer, origin, patch)
    approval = await pending_approval(owner, origin, run)
    await owner.call("runs.cancel", {**origin, "run_id": run})
    assert (await settle(owner, origin, run))["status"] == "cancelled"
    assert not (await decide(owner, origin, approval))["accepted"]

    message, run = await _start(owner, peer, origin, patch)
    approval = await pending_approval(owner, origin, run)
    await owner.call("sessions.update", {**b, "title": "B después"})
    assert (await decide(owner, origin, approval))["accepted"]
    receipt = await settle(owner, origin, run)
    assert not peer.scoped_outputs[message][0]["success"]
    assert receipt["action_receipts"][0]["error"] == "session_admin_title_changed"
    for ref in (a, b):
        binding = (await owner.call("product.snapshot", ref))["binding"]
        assert not binding["pinned"] and binding["revision"] == 1


async def test_signed_session_admin_tool_is_absent_from_shared_and_temporary_runs(
        product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    shared = await new_session(owner)
    temporary = await new_session(owner, temporary=True)
    other_id, _ = await _admit(service, owner, clients)
    await coordinate(owner, shared, "session.member", {
        "member_id": other_id, "role": "read", "expected_revision": 1,
    })
    for ref in (shared, temporary):
        _, run = await _start(owner, peer, ref, {"action": "list"})
        result = await settle(owner, ref, run)
        assert result["error"] == "tool_not_offered"
        assert (await owner.call("approvals.list", {**ref, "run_id": run}))["approvals"] == []
