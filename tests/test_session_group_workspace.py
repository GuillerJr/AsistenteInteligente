"""Start a blank chat in an independently approved, existing group directory."""

from uuid import uuid4

import pytest
from test_product_service import (
    initialize,
    model_tool_output,
    new_session,
    product_connection,
    settle,
)
from test_session_admin_service import _apply, _review, _scope

from jarvis_core.product_projects import RepositoryPin
from jarvis_core.session_admin_tools import _validate
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.state import SessionRef

__all__ = ["product_connection"]


async def _setup(connection, *, agent_id=None):
    service, owner, peer, root, identity, _ = connection
    await initialize(owner)
    if agent_id is None:
        origin = await new_session(owner)
    else:
        chat = (await owner.call("sessions.create", {"agent_id": agent_id}))["session"]
        origin = {"session_id": chat["session_id"]}
    ctx = owner, peer, origin
    folder = root / "equipo"
    folder.mkdir(mode=0o700)
    target = service.product.coordination.register_workspace(
        identity.client_id, workspace_id=uuid4().hex, name="Trabajo", path=folder)
    listing, receipt = await _apply(*ctx, {"action": "group_folders"})
    assert str(folder) not in str(listing) and str(folder) not in str(receipt)
    entries = model_tool_output(listing)["directories"]
    assert all(set(item) == {"workspace_id", "name", "revision"} for item in entries)
    directory, = [item for item in entries if item["workspace_id"] == target["workspace_id"]]
    scope = _scope(model_tool_output((await _apply(*ctx, {"action": "list"}))[0]))
    group = model_tool_output((await _apply(*ctx, {
        "action": "group_create", "name": "Cola", **scope}))[0])["group"]
    args = {**scope, "group_id": group["group_id"], "name": "Cola",
            "expected_group_revision": group["revision"]}
    updated = model_tool_output((await _apply(*ctx, {
        **args, "action": "group_defaults", "default_pinned": True}))[0])["group"]
    return ctx, folder, {**args, "action": "group_workspace",
                          "directory": {**directory, "worktree": False},
                          "expected_group_revision": updated["revision"]}


async def _save(ctx, args):
    group = model_tool_output((await _apply(*ctx, args))[0])["group"]
    assert group["directory"] == args["directory"]
    assert group["revision"] == args["expected_group_revision"] + 1
    return {**args, "action": "group_start", "title": "Sesión nueva", "default_pinned": True,
            "expected_group_revision": group["revision"]}


async def test_group_start_keeps_the_agent_without_inheriting_the_original_chat(product_connection):
    service, owner, *_ = product_connection
    agent = (await owner.call("agents.create", {
        "name": "Agente del grupo", "instructions": "Usa la carpeta del grupo.",
    }))["agent"]
    ctx, _, args = await _setup(product_connection, agent_id=agent["agent_id"])
    start = await _save(ctx, args)
    result, _ = await _apply(*ctx, start)
    [row] = model_tool_output(result)["sessions"]
    ref = SessionRef(row["session_id"])
    assert service.store.get_session(ref).agent_id == agent["agent_id"]
    assert service.store.latest_session_run(ref) is None
    assert service.store.get_session(ref).parent_session_id is None


async def test_save_deny_then_start_in_separate_folder_without_inheriting(product_connection):
    service, owner, _, _, identity, _ = product_connection
    ctx, _, args = await _setup(product_connection)
    start = await _save(ctx, args)
    origin = ctx[2]
    snapshot = model_tool_output((await _apply(*ctx, {"action": "list"}))[0])
    assert any(group.get("directory") == args["directory"] for group in snapshot["groups"])
    _, run, card = await _review(*ctx, start)
    await owner.call("approvals.decide", {**origin, "approval_id": card["approval_id"],
                                          "digest": card["digest"], "allow": False})
    assert (await settle(owner, origin, run))["error"] == "approval_denied"
    for stale in [args, {**start, "default_pinned": False}]:
        _, receipt = await _apply(*ctx, stale)
        assert receipt["error"] == "session_admin_group_changed"
    assert len(service.store.list_sessions()) == 1
    result, _ = await _apply(*ctx, start)
    row, = model_tool_output(result)["sessions"]
    ref = SessionRef(row["session_id"])
    binding = service.product.coordination.get_session(identity.client_id, ref)
    assert binding["workspace_id"] == args["directory"]["workspace_id"] != args["workspace_id"]
    assert binding["pinned"] and binding["group"] == "Cola"
    assert not binding["members"] and not binding["permissions_inherited"]
    assert not binding["parent_session_id"] and service.store.latest_session_run(ref) is None
    assert service.store.get_session(ref).title == start["title"]
    clear = {**args, "directory": None,
             "expected_group_revision": start["expected_group_revision"]}
    assert "directory" not in model_tool_output((await _apply(*ctx, clear))[0])["group"]
    assert (await _apply(*ctx, start))[1]["error"] == "session_admin_group_changed"
    assert service.product.coordination.get_session(identity.client_id, ref) == binding


async def test_checkout_requires_registered_metadata_and_unchanged_head(product_connection):
    service = product_connection[0]
    ctx, folder, args = await _setup(product_connection)
    args["directory"]["worktree"] = True
    assert (await _apply(*ctx, args))[1]["error"] == "session_admin_checkout_unavailable"
    git = folder / ".git"
    (git / "refs/heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    head = git / "refs/heads/main"
    head.write_text("a" * 40 + "\n")
    service.product.projects.store.register("QA", RepositoryPin.capture(folder))
    (git / "HEAD").write_bytes(b"")
    assert (await _apply(*ctx, args))[1]["error"] == "session_admin_checkout_unavailable"
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    start = await _save(ctx, args)
    head.write_text("b" * 40 + "\n")
    assert (await _apply(*ctx, start))[1]["error"] == "session_admin_group_changed"
    assert len(service.store.list_sessions()) == 1


@pytest.mark.parametrize("packed", [False, True])
async def test_valid_detached_or_packed_head_can_be_used_for_a_new_chat(product_connection, packed):
    service = product_connection[0]
    ctx, folder, args = await _setup(product_connection)
    args["directory"]["worktree"] = True
    git = folder / ".git"
    git.mkdir(mode=0o700)
    if packed:
        (git / "packed-refs").write_text("c" * 40 + " refs/heads/main\n")
        (git / "HEAD").write_text("ref: refs/heads/main\n")
    else:
        (git / "HEAD").write_text("b" * 64 + "\n")
    service.product.projects.store.register("QA", RepositoryPin.capture(folder))
    start = await _save(ctx, args)
    result, _ = await _apply(*ctx, start)
    assert model_tool_output(result)["sessions"][0]["title"] == "Sesión nueva"


async def test_replaced_directory_or_forged_path_cannot_create_chat(product_connection):
    ctx, folder, args = await _setup(product_connection)
    start = await _save(ctx, args)
    with pytest.raises(CoordinationError):
        _validate({**start, "directory": {**start["directory"], "path": "../otro"}})
    folder.rename(folder.with_name("previo"))
    folder.mkdir(mode=0o700)
    assert (await _apply(*ctx, start))[1]["error"] == "coordination_workspace_identity_changed"
    assert len(product_connection[0].store.list_sessions()) == 1


async def test_revocation_during_bind_does_not_leave_a_private_title_unbound(
        product_connection, monkeypatch):
    from jarvis_core.client_identity import ClientIdentityError

    service = product_connection[0]
    ctx, _, args = await _setup(product_connection)
    start = await _save(ctx, args)
    original = [row.ref for row in service.store.list_sessions()]
    coordination = service.product.coordination
    authorize = coordination.authorize_change
    admitted = coordination.assert_client
    attempts = []

    def revoke_at_bind(owner, operation, ref, arguments):
        authorize(owner, operation, ref, arguments)
        if operation == "session.bind":
            attempts.append(ref)

    def check_client(owner, *, write=False):
        # Simulate access being lost after the state commit, including for reads.
        if attempts and any(row.ref == attempts[0] for row in service.store.list_sessions()):
            raise ClientIdentityError("client_not_admitted")
        return admitted(owner, write=write)

    monkeypatch.setattr(coordination, "authorize_change", revoke_at_bind)
    monkeypatch.setattr(coordination, "assert_client", check_client)
    _, receipt = await _apply(*ctx, start)
    assert len(attempts) == 1
    assert receipt["error"] == "session_admin_scope_unavailable"
    assert receipt["effect_status"] == "known"
    assert [row.ref for row in service.store.list_sessions()] == original


async def test_failure_after_bind_commit_preserves_chat_and_marks_unknown(
        product_connection, monkeypatch):
    service, owner, _, _, identity, _ = product_connection
    ctx, _, args = await _setup(product_connection)
    start = await _save(ctx, args)
    coordination = service.product.coordination
    apply = coordination.admin_apply

    def fail_after_commit(*args, **kwargs):
        apply(*args, **kwargs)
        raise CoordinationError("receipt_interrupted")

    monkeypatch.setattr(coordination, "admin_apply", fail_after_commit)
    _, run, card = await _review(*ctx, start)
    await owner.call("approvals.decide", {**ctx[2], "approval_id": card["approval_id"],
                                          "digest": card["digest"], "allow": True})
    result = await settle(owner, ctx[2], run)
    receipt, = result["action_receipts"]
    assert receipt["error"] == "coordination_unavailable"
    assert receipt["effect_status"] == "unknown"
    chat, = [row for row in service.store.list_sessions() if row.title == start["title"]]
    binding = coordination.get_session(identity.client_id, chat.ref)
    assert binding["workspace_id"] == start["directory"]["workspace_id"]
