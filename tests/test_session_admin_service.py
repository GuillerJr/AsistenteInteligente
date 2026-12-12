"""Exercise session administration through signed IPC and the provider tool loop."""

import hashlib
import json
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
    product_connection,
    settle,
)

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef

__all__ = ["product_connection"]


async def _start(client, peer, origin, arguments):
    message = "administrar sesiones " + uuid4().hex
    peer.scoped_calls[message] = [("sessions", arguments)]
    run = (await client.call("runs.start", {**origin, "message": message}))["run_id"]
    return message, run


async def _review(client, peer, origin, arguments):
    message, run = await _start(client, peer, origin, arguments)
    approval = await pending_approval(client, origin, run)
    assert approval["tool_name"] == "sessions"
    assert approval["arguments"] == arguments
    return message, run, approval


async def _apply(client, peer, origin, arguments):
    message, run, approval = await _review(client, peer, origin, arguments)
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


async def test_signed_catalog_preferences_join_and_order_require_distinct_approvals(
        product_connection):
    _, owner, peer, _, _, _ = product_connection
    await initialize(owner)
    origin = await new_session(owner, title="Organización")
    a = await new_session(owner, title="Chat A")
    b = await new_session(owner, title="Chat B")
    snapshot = model_tool_output((await _apply(owner, peer, origin, {"action": "list"}))[0])
    scope = _scope(snapshot)
    rows = {row["session_id"]: row for row in snapshot["sessions"]}
    group = model_tool_output((await _apply(owner, peer, origin, {
        "action": "group_create", "name": "Cola", **scope,
    }))[0])["group"]
    entry = {"name": "Cola", "group_id": group["group_id"],
             "expected_group_revision": group["revision"]}
    result, _ = await _apply(owner, peer, origin,
                             {"action": "group_order", "groups": [entry], **scope})
    ordered, = model_tool_output(result)["groups"]
    assert ordered["position"] == 0
    settings = {**scope, **entry, "expected_group_revision": ordered["revision"],
                "default_pinned": True}
    result, _ = await _apply(owner, peer, origin, {"action": "group_defaults", **settings})
    updated = model_tool_output(result)["group"]
    assert updated["default_pinned"] and updated["position"] == 0
    join = {"action": "group_join", **settings, "expected_group_revision": updated["revision"],
            "targets": [_target(rows[ref["session_id"]]) for ref in (a, b)]}
    _, run, card = await _review(owner, peer, origin, join)
    await owner.call("approvals.decide", {**origin, "approval_id": card["approval_id"],
                                          "digest": card["digest"], "allow": False})
    assert (await settle(owner, origin, run))["error"] == "approval_denied"
    for ref in (a, b):
        before = (await owner.call("product.snapshot", ref))["binding"]
        assert before["group"] is None and not before["pinned"]
    joined = model_tool_output((await _apply(owner, peer, origin, join))[0])["sessions"]
    assert all(row["group"] == "Cola" and row["pinned"] for row in joined)
    order = {"action": "order", **scope, "targets": [_target(row) for row in reversed(joined)]}
    _, receipt = await _apply(owner, peer, origin, order)
    assert json.loads(receipt["output"]) == {"action": "order", "session_count": 2}
    visible = (await owner.call("product.snapshot", origin))["sessions"]
    assert [row["session_id"] for row in visible] == [ref["session_id"] for ref in (b, a, origin)]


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


async def test_signed_session_batch_and_assignment_survive_restart_and_reject_stale_revisions(
        product_connection):
    service, owner, peer, _, identity, clients = product_connection
    await initialize(owner)
    origin = await new_session(owner, title="Organización de QA")
    a = await new_session(owner, title="Chat sintético A")
    b = await new_session(owner, title="Chat sintético B")
    marker = "Historial de prueba exclusivo de A"
    transcript_run = (await owner.call("runs.start", {**a, "message": marker}))["run_id"]
    assert (await settle(owner, a, transcript_run))["status"] == "completed"
    assignee_id, assignee = await _admit(service, owner, clients)
    assignment = {"kind": "client", "id": assignee_id, "assigned_by": identity.client_id}
    snapshot = model_tool_output((await _apply(owner, peer, origin, {"action": "list"}))[0])
    scope = _scope(snapshot)
    rows = {row["session_id"]: row for row in snapshot["sessions"]}
    group = model_tool_output((await _apply(owner, peer, origin, {
        "action": "group_create", **scope, "name": "Seguimiento de QA",
    }))[0])["group"]
    receipts = {}

    async def record_change(arguments, count):
        message, run, approval = await _review(owner, peer, origin, arguments)
        assert (await decide(owner, origin, approval))["accepted"]
        [receipt] = (await settle(owner, origin, run))["action_receipts"]
        [reply] = peer.scoped_outputs[message]
        full_output = reply["contentItems"][1]["text"].split(":\n", 1)[1].encode()
        assert receipt["succeeded"] and receipt["verified"] and receipt["effect_status"] == "known"
        assert receipt["output_sha256"] == hashlib.sha256(full_output).hexdigest()
        assert json.loads(receipt["output"]) == {
            "action": arguments["action"], "session_count": count,
        }
        receipts[run] = receipt
        return model_tool_output(reply)["sessions"]

    patched_a, patched_b = await record_change({
        "action": "patch_many", **scope, "group_id": group["group_id"],
        "targets": [_target(rows[ref["session_id"]]) for ref in (a, b)],
        "changes": {"pinned": True, "group": group["name"]},
    }, 2)
    for before, after in zip((rows[a["session_id"]], rows[b["session_id"]]),
                             (patched_a, patched_b), strict=True):
        assert after == {**before, "revision": before["revision"] + 1,
                         "pinned": True, "group": group["name"]}
    [assigned_a] = await record_change({
        "action": "assign_owner", **scope, "target": _target(patched_a),
        "assignee": {"kind": "client", "id": assignee_id},
    }, 1)
    assert assigned_a == {**patched_a, "revision": patched_a["revision"] + 1,
                          "assignment": assignment}
    profile = service.directory
    physical = profile.stat()
    await assignee.aclose()
    await owner.aclose()
    await service.aclose()
    assert peer.closed

    restarted_peer = ProductPeer()
    restarted = JarvisService(profile, restarted_peer, bootstrap_public_key=identity.public_key)
    restarted_peer.service = restarted
    await restarted.start()
    try:
        reopened = restarted.directory.stat()
        assert (reopened.st_dev, reopened.st_ino) == (physical.st_dev, physical.st_ino)
        async with (
            LocalRpcClient(profile, identity=identity) as reopened_owner,
            LocalRpcClient(profile, identity=identity) as second_connection,
            LocalRpcClient(profile, identity=assignee.identity) as reopened_assignee,
        ):
            await initialize(reopened_owner)
            for run, receipt in receipts.items():
                assert (await settle(reopened_owner, origin, run))["action_receipts"] == [receipt]

            listed = model_tool_output((await _apply(reopened_owner, restarted_peer, origin, {
                "action": "list", "group_name": group["name"],
            }))[0])
            assert _scope(listed) == scope
            assert {row["session_id"]: row for row in listed["sessions"]} == {
                a["session_id"]: assigned_a, b["session_id"]: patched_b,
            }
            [retained_group] = listed["groups"]
            expected_targets = sorted(
                [_target(assigned_a), _target(patched_b)], key=lambda row: row["session_id"],
            )
            assert retained_group == {**group, "member_count": 2, "targets": expected_targets}
            binding_a = (await reopened_owner.call("product.snapshot", a))["binding"]
            assert binding_a["owner_id"] == identity.client_id and binding_a["members"] == []
            messages = (await reopened_owner.call("sessions.messages", a))["messages"]
            assert any(row["role"] == "user" and row["text"] == marker for row in messages)
            assignee_catalog = await reopened_assignee.call("sessions.list", {"temporary": False})
            assert assignee_catalog["sessions"] == []
            with pytest.raises(RpcError):
                await reopened_assignee.call("sessions.messages", a)

            stale_batch = {"action": "patch_many", **scope,
                           "targets": [_target(assigned_a), _target(patched_b)],
                           "changes": {"pinned": False}}
            message, run, approval = await _review(
                reopened_owner, restarted_peer, origin, stale_batch,
            )
            changed_b = await coordinate(second_connection, b, "session.bind", {
                "workspace_id": scope["workspace_id"], "expected_revision": patched_b["revision"],
                "pinned": True, "group": None,
            })
            assert changed_b["revision"] == patched_b["revision"] + 1
            assert (await decide(reopened_owner, origin, approval))["accepted"]
            [refused] = (await settle(reopened_owner, origin, run))["action_receipts"]
            assert not restarted_peer.scoped_outputs[message][0]["success"]
            assert not refused["succeeded"] and refused["effect_status"] == "known"
            assert refused["error"] == "coordination_revision_changed"
            assert (await second_connection.call("product.snapshot", a))["binding"] == binding_a
            assert (await second_connection.call("product.snapshot", b))["binding"] == changed_b

            reply, refused = await _apply(reopened_owner, restarted_peer, origin, {
                "action": "assign_owner", **scope, "target": _target(patched_b),
                "assignee": {"kind": "client", "id": assignee_id},
            })
            assert not reply["success"] and not refused["succeeded"]
            assert refused["error"] == "coordination_revision_changed"
            assert refused["effect_status"] == "known"
            final = model_tool_output((await _apply(reopened_owner, restarted_peer, origin, {
                "action": "list",
            }))[0])
            final_rows = {row["session_id"]: row for row in final["sessions"]}
            assert final_rows[a["session_id"]] == assigned_a
            assert final_rows[b["session_id"]] == {**patched_b, "group": None,
                                                    "revision": changed_b["revision"]}
    finally:
        await restarted.aclose()
