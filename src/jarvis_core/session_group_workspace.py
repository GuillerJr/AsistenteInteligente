"""Reviewed group defaults reference existing private roots, never model-supplied paths."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from jarvis_core.product_projects import _OID, ProjectError, RepositoryPin, _directory, _read_at
from jarvis_core.session_coordination_types import CoordinationError, identity, integer, text
from jarvis_core.workspace import WorkspaceError, WorkspaceTools


def validate_directory(value, *, nullable):
    if value is None and nullable:
        return
    if (type(value) is not dict or set(value) != {"workspace_id", "name", "revision", "worktree"}
            or type(value["worktree"]) is not bool):
        raise CoordinationError("session_admin_directory_invalid")
    identity(value["workspace_id"])
    text(value["name"], 128)
    integer(value["revision"], minimum=1)


def saved_directory(connection, group_id):
    row = connection.execute(
        "SELECT * FROM group_workspaces WHERE group_id=?", (group_id,)).fetchone()
    if row is None:
        return None, None
    return ({"workspace_id": row["workspace_id"], "name": row["workspace_name"],
             "revision": row["workspace_revision"], "worktree": bool(row["worktree"])},
            row["checkout_sha256"])


def _valid_head(pin, metadata):
    """Check a detached ID or a local branch, including packed Git refs."""
    with _directory(pin.git_dir, pin.git_identity) as (descriptor, _):
        raw, _ = _read_at(descriptor, "HEAD", 4096)
    if hashlib.sha256(raw).hexdigest() != metadata["head"]:
        return False
    head = raw.removesuffix(b"\n")
    if not head.startswith(b"ref: "):
        target = head
    else:
        ref = head[5:]
        if (not re.fullmatch(rb"refs/heads/[A-Za-z0-9_][A-Za-z0-9_./-]*", ref)
                or b".." in ref
                or any(not part or part.startswith(b".") or part.endswith((b".lock", b"."))
                       for part in ref.split(b"/"))):
            return False
        if metadata["head_ref"]:
            path = Path(pin.common_dir, ref.decode("ascii"))
            with _directory(path.parent) as (descriptor, _):
                raw, _ = _read_at(descriptor, path.name, 1024)
            if hashlib.sha256(raw).hexdigest() != metadata["head_ref"]:
                return False
            target = raw.removesuffix(b"\n")
        elif metadata["packed_refs"]:
            with _directory(pin.common_dir, pin.common_identity) as (descriptor, _):
                raw, _ = _read_at(descriptor, "packed-refs", 262144)
            if hashlib.sha256(raw).hexdigest() != metadata["packed_refs"]:
                return False
            matches = [line.partition(b" ")[0] for line in raw.splitlines()
                       if line.partition(b" ")[2] == ref]
            if len(matches) != 1:
                return False
            target = matches[0]
        else:
            return False
    return target.isascii() and bool(_OID.fullmatch(target.decode())) and target.strip(b"0") != b""


def _checkout(projects, root, physical):
    # Consult only the project already registered for this physical root.
    # Never discover repositories, invoke Git, create a branch, or follow a new pointer.
    project = next((p for p in projects.store.list() if not p["temporary"]
                    and not p["archived"] and p["pin"]["root"] == str(root)), None)
    if not project or any(op["phase"] != "completed" for op in
                          projects.store.operations(project["project_id"])):
        raise CoordinationError("session_admin_checkout_unavailable")
    pin = RepositoryPin.from_json(project["pin"])
    if pin.root_identity != physical:
        raise CoordinationError("session_admin_checkout_changed")
    pin.assert_current()
    metadata = projects._metadata(pin)
    if not metadata["head"] or not _valid_head(pin, metadata):
        raise CoordinationError("session_admin_checkout_unavailable")
    state = [project["project_id"], project["revision"], project["pin"], metadata]
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def _verify(store, connection, owner, directory, projects):
    if directory is None:
        return None
    row = store._workspace_row(connection, directory["workspace_id"])
    if (row["owner_id"] != owner or row["revision"] != directory["revision"]
            or row["name"] != directory["name"]):
        raise CoordinationError("session_admin_directory_changed")
    try:
        root = Path(row["path"])
        physical = WorkspaceTools(root).identity
        if physical != (row["device"], row["inode"]):
            raise CoordinationError("coordination_workspace_identity_changed")
        return _checkout(projects, root, physical) if directory["worktree"] else None
    except (WorkspaceError, ProjectError, OSError):
        raise CoordinationError("session_admin_directory_unavailable") from None


def change_directory(store, connection, scope, args, *, projects, create, guard):
    owner, _ = scope
    group = store._admin_group(connection, scope, args["name"])
    if (not group or group["group_id"] != args["group_id"]
            or group["revision"] != args["expected_group_revision"]):
        raise CoordinationError("session_admin_group_changed")
    key = group["group_id"]
    directory = args["directory"]
    checkout = _verify(store, connection, owner, directory, projects)
    guard()
    created = None
    if args["action"] == "group_workspace":
        connection.execute("DELETE FROM group_workspaces WHERE group_id=?", (key,))
        if directory:
            connection.execute(
                "INSERT INTO group_workspaces(group_id,workspace_id,workspace_revision,"
                "workspace_name,worktree,checkout_sha256) VALUES(?,?,?,?,?,?)",
                (key, directory["workspace_id"], directory["revision"], directory["name"],
                 directory["worktree"], checkout))
        connection.execute("UPDATE session_groups SET revision=revision+1 WHERE group_id=?", (key,))
    else:
        if (saved_directory(connection, key) != (directory, checkout)
                or group.get("default_pinned") != args["default_pinned"]):
            raise CoordinationError("session_admin_group_changed")
        if connection.execute("SELECT count(*) FROM session_links").fetchone()[0] >= (
                store.limits.max_sessions):
            raise CoordinationError("coordination_capacity_exceeded")
        target = directory["workspace_id"]
        if target != scope[1] and not store._admin_group(
                connection, (owner, target), group["name"]):
            store._admin_require_group_capacity(connection, (owner, target))
        # The caller owns cleanup of an unbound, empty session if this transaction fails.
        created = create(args["title"])
        store.assert_idle(created)
        store._authorize(owner, "session.bind", created, {
            "workspace_id": target, "session_id": created.session_id, "temporary": False,
            "group": group["name"], "pinned": bool(args["default_pinned"]),
            "expected_revision": 0, "parent": None,
        })
        guard()
        connection.execute(
            "INSERT INTO session_links VALUES(?,?,?,?,?,NULL,0,1,?,0)",
            (created.session_id, target, owner, group["name"],
             bool(args["default_pinned"]), store.clock_ns()))
    if _verify(store, connection, owner, directory, projects) != checkout:
        raise CoordinationError("session_admin_checkout_changed")
    return store._admin_group(connection, scope, group["name"]), created
