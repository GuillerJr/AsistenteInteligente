"""Reviewable metadata changes within one durable owner/workspace scope."""

from pathlib import Path
from uuid import uuid4

from jarvis_core.profiles import ProfileError, agent_identity
from jarvis_core.session_coordination_types import (
    CoordinationError,
    identity,
    integer,
    ref_value,
    text,
)
from jarvis_core.session_group_workspace import (
    change_directory,
    saved_directory,
    validate_directory,
)
from jarvis_core.state import SessionRef, StateError
from jarvis_core.workspace import WorkspaceError, WorkspaceTools

ADMIN_BATCH_LIMIT = 8
ADMIN_GROUP_LIMIT = 24
ADMIN_TITLE_BYTES = 512
ADMIN_GROUP_NAME_BYTES = 128
ADMIN_OFFSET_LIMIT = 20_000

_ACTIONS = {
    "patch_many": {"targets", "changes"},
    "order": {"targets"},
    "group_order": {"groups"},
    "group_defaults": {"name", "group_id", "expected_group_revision", "default_pinned"},
    "group_workspace": {"name", "group_id", "expected_group_revision", "directory"},
    "group_start": {"name", "group_id", "expected_group_revision", "directory", "title",
                    "default_pinned"},
    "group_join": {"name", "group_id", "expected_group_revision", "default_pinned", "targets"},
    "group_create": {"name"},
    "group_rename": {"name", "group_id", "expected_group_revision", "targets", "new_name"},
    "group_delete": {"name", "group_id", "expected_group_revision", "targets"},
    "assign_owner": {"target", "assignee"},
}


def _exact(value, keys):
    if type(value) is not dict or value.keys() != keys:
        raise CoordinationError("session_admin_arguments_invalid")


def _target(value):
    _exact(value, {"session_id", "expected_revision", "expected_title"})
    identity(value["session_id"])
    integer(value["expected_revision"], minimum=1)
    text(value["expected_title"], ADMIN_TITLE_BYTES)


def _targets(values, *, allow_empty=False):
    minimum = 0 if allow_empty else 1
    if type(values) is not list or not minimum <= len(values) <= ADMIN_BATCH_LIMIT:
        raise CoordinationError("session_admin_targets_invalid")
    for value in values:
        _target(value)
    if len({value["session_id"] for value in values}) != len(values):
        raise CoordinationError("session_admin_duplicate_target")


def _assignee(value):
    if value is None:
        return
    _exact(value, {"kind", "id"})
    if value["kind"] == "client":
        identity(value["id"], client=True)
    elif value["kind"] == "agent":
        try:
            agent_identity(value["id"])
        except ProfileError:
            raise CoordinationError("session_admin_assignee_invalid") from None
    else:
        raise CoordinationError("session_admin_assignee_invalid")


def validate_admin_action(arguments):
    if type(arguments) is not dict or type(arguments.get("action")) is not str:
        raise CoordinationError("session_admin_arguments_invalid")
    action = arguments["action"]
    fields = _ACTIONS.get(action)
    if fields is None:
        raise CoordinationError("session_admin_arguments_invalid")
    required = {"action", *fields}
    if action == "patch_many":
        changes = arguments.get("changes")
        if type(changes) is not dict or not changes or changes.keys() - {"group", "pinned"}:
            raise CoordinationError("session_admin_changes_invalid")
        if "pinned" in changes and type(changes["pinned"]) is not bool:
            raise CoordinationError("coordination_pin_invalid")
        if changes.get("group") is not None:
            text(changes["group"], ADMIN_GROUP_NAME_BYTES)
            required.add("group_id")
        _exact(arguments, required)
        if arguments.get("group_id") is not None:
            identity(arguments["group_id"])
        _targets(arguments["targets"])
        return
    _exact(arguments, required)
    if action == "order":
        _targets(arguments["targets"])
        return
    if action == "group_order":
        groups = arguments["groups"]
        if type(groups) is not list or not 1 <= len(groups) <= ADMIN_GROUP_LIMIT:
            raise CoordinationError("session_admin_groups_invalid")
        for entry in groups:
            _exact(entry, {"name", "group_id", "expected_group_revision"})
            identity(entry["group_id"])
            text(entry["name"], ADMIN_GROUP_NAME_BYTES)
            integer(entry["expected_group_revision"], minimum=1)
        if len({entry["group_id"] for entry in groups}) != len(groups):
            raise CoordinationError("session_admin_groups_invalid")
        return
    if action == "assign_owner":
        _target(arguments["target"])
        _assignee(arguments["assignee"])
        return
    text(arguments["name"], ADMIN_GROUP_NAME_BYTES)
    if action == "group_create":
        return
    group_id = arguments["group_id"]
    if action in {"group_defaults", "group_join", "group_start", "group_workspace"}:
        identity(group_id)
        integer(arguments["expected_group_revision"], minimum=1)
        if action in {"group_workspace", "group_start"}:
            validate_directory(arguments["directory"], nullable=action == "group_workspace")
            if action == "group_workspace":
                return
            text(arguments["title"], 128)
        pinned = arguments["default_pinned"]
        if type(pinned) is not bool and pinned is not None:
            raise CoordinationError("coordination_pin_invalid")
        if action == "group_join":
            _targets(arguments["targets"])
        return
    if group_id is not None:
        identity(group_id)
    integer(arguments["expected_group_revision"], minimum=int(group_id is not None))
    if group_id is None and arguments["expected_group_revision"] != 0:
        raise CoordinationError("session_admin_group_changed")
    if action == "group_rename":
        text(arguments["new_name"], ADMIN_GROUP_NAME_BYTES)
        if arguments["new_name"] == arguments["name"]:
            raise CoordinationError("session_admin_group_exists")
    _targets(arguments["targets"], allow_empty=True)


class CoordinationAdministration:
    # Preserve the legacy creation order until the owner chooses a catalog or chat order.
    _order_joins = (
        "LEFT JOIN session_groups g ON g.owner_id=s.owner_id AND g.workspace_id=s.workspace_id "
        "AND g.name=s.group_name LEFT JOIN group_preferences gp ON gp.group_id=g.group_id "
        "LEFT JOIN session_positions sp ON sp.session_id=s.session_id "
    )
    _session_order = ("gp.position IS NULL,gp.position,coalesce(sp.position,0),"
                      "s.created_ns,s.session_id")

    def _admin_scope(self, connection, client_id, ref, expected_origin=None):
        row = self._access(connection, client_id, ref, write=True, owner=True)
        shared = connection.execute("SELECT 1 FROM members WHERE session_id=?",
                                    (ref.session_id,)).fetchone() is not None
        if shared or self.assert_session(ref).archived:
            raise CoordinationError("session_admin_private_origin_required")
        workspace = self._workspace_row(connection, row["workspace_id"])
        try:
            physical = WorkspaceTools(Path(workspace["path"])).identity
        except WorkspaceError:
            raise CoordinationError("coordination_workspace_identity_changed") from None
        if physical != (workspace["device"], workspace["inode"]):
            raise CoordinationError("coordination_workspace_identity_changed")
        current = {key: row[key] for key in ("workspace_id", "security_generation")}
        if expected_origin is not None and current != expected_origin:
            raise CoordinationError("session_admin_origin_changed")
        return current

    @staticmethod
    def _admin_title(record):
        try:
            return text(record.title, ADMIN_TITLE_BYTES)
        except CoordinationError:
            return None

    def _catalog_record(self, ref):
        # State deletion commits before link cleanup in a different database.
        # Only skip confirmed orphans on reads. A storage failure must surface.
        try:
            return self.assert_session(ref)
        except StateError as exc:
            if exc.code != "session_not_found":
                raise
            return None

    def _admin_session(self, connection, row, *, record=None):
        if record is None:
            record = self.assert_session(SessionRef(row["session_id"]))
        assignment = connection.execute(
            "SELECT kind,assignee_id AS id,assigned_by FROM session_assignments WHERE session_id=?",
            (row["session_id"],)).fetchone()
        return {"session_id": row["session_id"], "title": self._admin_title(record),
                "revision": row["revision"], "pinned": bool(row["pinned"]),
                "group": row["group_name"], "archived": record.archived,
                "assignment": None if assignment is None else dict(assignment)}

    def _admin_group(self, connection, scope, name, *, with_targets=False, catalog=False):
        group = connection.execute(
            "SELECT g.group_id,g.revision,p.position,p.default_pinned FROM session_groups g "
            "LEFT JOIN group_preferences p ON g.group_id=p.group_id "
            "WHERE g.owner_id=? AND g.workspace_id=? AND g.name=?", (*scope, name)).fetchone()
        members = " FROM session_links WHERE owner_id=? AND workspace_id=? AND group_name=?"
        if catalog or with_targets:
            rows = connection.execute("SELECT session_id,revision" + members +
                                      " ORDER BY session_id", (*scope, name)).fetchall()
            lookup = self._catalog_record if catalog else self.assert_session
            records = [lookup(SessionRef(row["session_id"])) for row in rows]
            count = sum(record is not None for record in records)
        else:
            count = connection.execute("SELECT count(*)" + members, (*scope, name)).fetchone()[0]
        if group is None and not count:
            return None
        summary = {"name": name, "group_id": group["group_id"] if group else None,
                   "revision": group["revision"] if group else 0, "member_count": count}
        if group and group["position"] is not None:
            summary["position"] = group["position"]
        if group and group["default_pinned"] is not None:
            summary["default_pinned"] = bool(group["default_pinned"])
        if group:
            directory, _ = saved_directory(connection, group["group_id"])
            if directory:
                summary["directory"] = directory
        if not with_targets:
            return summary
        targets = None
        # Never offer a group operation on a partial set of its stored links.
        if count <= ADMIN_BATCH_LIMIT and count == len(rows):
            targets = [{"session_id": row["session_id"], "expected_revision": row["revision"],
                        "expected_title": self._admin_title(record)}
                       for row, record in zip(rows, records, strict=True)]
            if any(target["expected_title"] is None for target in targets):
                targets = None
        return {**summary, "targets": targets}

    def admin_list(self, client_id, ref, *, offset=0, limit=ADMIN_BATCH_LIMIT, group_name=None,
                   guard=None):
        ref_value(ref)
        if ref.temporary:
            raise CoordinationError("session_admin_durable_required")
        integer(offset, maximum=ADMIN_OFFSET_LIMIT)
        integer(limit, minimum=1, maximum=ADMIN_BATCH_LIMIT)
        text(group_name, ADMIN_GROUP_NAME_BYTES, nullable=True)
        with self._transaction(False) as connection:
            origin = self._admin_scope(connection, client_id, ref)
            if guard is not None:
                guard()
            scope = (client_id, origin["workspace_id"])
            rows = connection.execute(
                "SELECT s.* FROM session_links s " + self._order_joins +
                "WHERE s.owner_id=? AND s.workspace_id=? AND (? IS NULL OR s.group_name=?) "
                "ORDER BY " + self._session_order + " LIMIT ? OFFSET ?",
                (*scope, group_name, group_name, limit + 1, offset)).fetchall()
            if group_name is None:
                names = connection.execute(
                    "SELECT catalog.name FROM (SELECT name FROM session_groups WHERE owner_id=? "
                    "AND workspace_id=? UNION SELECT group_name FROM session_links "
                    "WHERE owner_id=? AND workspace_id=? AND group_name IS NOT NULL) catalog "
                    "LEFT JOIN session_groups g ON g.name=catalog.name AND g.owner_id=? "
                    "AND g.workspace_id=? LEFT JOIN group_preferences p ON p.group_id=g.group_id "
                    "ORDER BY p.position IS NULL,p.position,catalog.name LIMIT ? OFFSET ?",
                    (*scope, *scope, *scope, limit + 1, offset)).fetchall()
                groups = [group for row in names[:limit]
                          if (group := self._admin_group(connection, scope, row[0], catalog=True))]
                more_groups = len(names) > limit
            else:
                selected = self._admin_group(connection, scope, group_name, with_targets=True,
                                             catalog=True)
                groups = [] if selected is None else [selected]
                more_groups = False
            sessions = []
            for row in rows[:limit]:
                record = self._catalog_record(SessionRef(row["session_id"]))
                if record is not None:
                    sessions.append(self._admin_session(connection, row, record=record))
            result = {**origin, "sessions": sessions, "groups": groups,
                      "next_offset": offset + limit, "has_more": len(rows) > limit or more_groups}
            if guard is not None:
                guard()
            self._admin_scope(connection, client_id, ref, origin)
            return result

    def _admin_check_targets(self, connection, scope, targets):
        rows = []
        for target in targets:
            ref = SessionRef(target["session_id"])
            row = connection.execute(
                "SELECT * FROM session_links WHERE session_id=? AND owner_id=? AND workspace_id=?",
                (ref.session_id, *scope)).fetchone()
            if row is None:
                raise CoordinationError("coordination_access_denied")
            self._cas(row, target["expected_revision"])
            self._admin_target_state(ref, target)
            rows.append(row)
        return rows

    def _admin_target_state(self, ref, target):
        if self.assert_session(ref).title != target["expected_title"]:
            raise CoordinationError("session_admin_title_changed")
        self.assert_idle(ref)

    def _admin_check_assignee(self, assignee, assert_assignee):
        if assignee is None:
            return
        if assignee["kind"] == "client":
            self._client(assignee["id"])
        elif assert_assignee is None:
            raise CoordinationError("session_admin_assignee_unavailable")
        if assert_assignee is not None:
            assert_assignee(assignee)

    def _admin_require_group_capacity(self, connection, scope):
        if connection.execute(
            "SELECT count(*) FROM session_groups WHERE owner_id=? AND workspace_id=?",
            scope).fetchone()[0] >= ADMIN_GROUP_LIMIT:
            raise CoordinationError("session_admin_group_limit")

    def _admin_group_review(self, connection, scope, arguments):
        group = self._admin_group(connection, scope, arguments["name"], with_targets=True)
        if (group is None or group["group_id"] != arguments["group_id"]
                or group["revision"] != arguments["expected_group_revision"]):
            raise CoordinationError("session_admin_group_changed")
        actual = group["targets"]
        if actual is None:
            raise CoordinationError("session_admin_group_targets_unavailable")
        if {target["session_id"]: target for target in actual} != {
                target["session_id"]: target for target in arguments["targets"]}:
            raise CoordinationError("session_admin_group_changed")
        return group

    def admin_apply(self, client_id, ref, arguments, *, guard, expected_origin,
                    assert_assignee=None, projects=None, create=None):
        ref_value(ref)
        if ref.temporary:
            raise CoordinationError("session_admin_durable_required")
        if not callable(guard):
            raise CoordinationError("coordination_authority_required")
        _exact(expected_origin, {"workspace_id", "security_generation"})
        identity(expected_origin["workspace_id"])
        integer(expected_origin["security_generation"])
        validate_admin_action(arguments)
        action = arguments["action"]
        targets = ([arguments["target"]] if action == "assign_owner"
                   else arguments.get("targets", []))
        assignee = arguments.get("assignee")
        with self._transaction(False) as connection:
            origin = self._admin_scope(connection, client_id, ref, expected_origin)
            scope = (client_id, origin["workspace_id"])
            self._admin_check_targets(connection, scope, targets)
            self._admin_check_assignee(assignee, assert_assignee)
            self._authorize(client_id, f"session.admin.{action}", ref,
                            {**expected_origin, **arguments})
            guard()
            self._admin_scope(connection, client_id, ref, expected_origin)
            rows = self._admin_check_targets(connection, scope, targets)
            self._admin_check_assignee(assignee, assert_assignee)
            if action in {"group_workspace", "group_start"}:
                if projects is None or (action == "group_start" and not callable(create)):
                    raise CoordinationError("session_admin_directory_unavailable")
                group, created = change_directory(self, connection, scope, arguments,
                                                  projects=projects, create=create, guard=guard)
                if created:
                    rows = [self._access(connection, client_id, created, write=True, owner=True)]
            else:
                group = self._admin_apply(connection, scope, action, arguments, rows)
            result = {"action": action, "sessions": [self._admin_session(connection,
                      connection.execute("SELECT * FROM session_links WHERE session_id=?",
                                         (row["session_id"],)).fetchone()) for row in rows]}
            if action == "group_order":
                result["groups"] = group
            elif action.startswith("group_"):
                result["group"] = group
            self._admin_scope(connection, client_id, ref, expected_origin)
            self._admin_check_assignee(assignee, assert_assignee)
            for target in targets:
                self._admin_target_state(SessionRef(target["session_id"]), target)
            self._check_disk()
            guard()
            return result

    def _admin_order_groups(self, connection, scope, groups):
        actual = {row["group_id"]: (row["name"], row["revision"]) for row in connection.execute(
            "SELECT group_id,name,revision FROM session_groups WHERE owner_id=? AND workspace_id=?",
            scope)}
        reviewed = {row["group_id"]: (row["name"], row["expected_group_revision"])
                    for row in groups}
        if actual != reviewed:
            raise CoordinationError("session_admin_group_changed")
        for index, group in enumerate(groups):
            connection.execute(
                "INSERT INTO group_preferences(group_id,position) VALUES(?,?) "
                "ON CONFLICT(group_id) DO UPDATE SET position=excluded.position",
                (group["group_id"], index))
            connection.execute("UPDATE session_groups SET revision=revision+1 WHERE group_id=?",
                               (group["group_id"],))
        return [self._admin_group(connection, scope, row["name"]) for row in groups]

    def _admin_apply(self, connection, scope, action, arguments, rows):
        if action == "group_order":
            return self._admin_order_groups(connection, scope, arguments["groups"])
        if action == "order":
            first = connection.execute(
                "SELECT coalesce(min(p.position),0) FROM session_positions p "
                "JOIN session_links s ON s.session_id=p.session_id "
                "WHERE s.owner_id=? AND s.workspace_id=?", scope).fetchone()[0] - len(rows)
            for index, row in enumerate(rows):
                connection.execute(
                    "INSERT INTO session_positions VALUES(?,?) "
                    "ON CONFLICT(session_id) DO UPDATE SET position=excluded.position",
                    (row["session_id"], first + index))
                connection.execute(
                    "UPDATE session_links SET revision=revision+1 WHERE session_id=?",
                    (row["session_id"],))
            return None
        if action in {"group_defaults", "group_join"}:
            group = self._admin_group(connection, scope, arguments["name"])
            if (group is None or group["group_id"] != arguments["group_id"]
                    or group["revision"] != arguments["expected_group_revision"]):
                raise CoordinationError("session_admin_group_changed")
            pinned = arguments["default_pinned"]
            if action == "group_defaults":
                connection.execute(
                    "INSERT INTO group_preferences(group_id,default_pinned) VALUES(?,?) "
                    "ON CONFLICT(group_id) DO UPDATE SET default_pinned=excluded.default_pinned",
                    (group["group_id"], pinned))
                connection.execute("UPDATE session_groups SET revision=revision+1 WHERE group_id=?",
                                   (group["group_id"],))
            else:
                if group.get("default_pinned") != pinned:
                    raise CoordinationError("session_admin_group_changed")
                for row in rows:
                    connection.execute(
                        "UPDATE session_links SET group_name=?,pinned=coalesce(?,pinned),"
                        "revision=revision+1 WHERE session_id=?",
                        (group["name"], pinned, row["session_id"]))
            return self._admin_group(connection, scope, group["name"])
        if action == "patch_many":
            changes = arguments["changes"]
            name = changes.get("group")
            if name is not None:
                group = self._admin_group(connection, scope, name)
                if group is None or group["group_id"] != arguments["group_id"]:
                    raise CoordinationError("session_admin_group_changed")
            for row in rows:
                connection.execute("UPDATE session_links SET group_name=?,pinned=?,"
                                   "revision=revision+1 WHERE session_id=?",
                                   (changes.get("group", row["group_name"]),
                                    int(changes.get("pinned", row["pinned"])), row["session_id"]))
            return None
        if action == "assign_owner":
            session_id = rows[0]["session_id"]
            assignee = arguments["assignee"]
            if assignee is None:
                connection.execute("DELETE FROM session_assignments WHERE session_id=?",
                                   (session_id,))
            else:
                connection.execute("INSERT INTO session_assignments VALUES(?,?,?,?) ON CONFLICT "
                                   "(session_id) DO UPDATE SET kind=excluded.kind,"
                                   "assignee_id=excluded.assignee_id,assigned_by=excluded.assigned_by",
                                   (session_id, assignee["kind"], assignee["id"], scope[0]))
            connection.execute("UPDATE session_links SET revision=revision+1 WHERE session_id=?",
                               (session_id,))
            return None
        name = arguments["name"]
        if action == "group_create":
            return self._admin_add_group(connection, scope, name)
        group = self._admin_group_review(connection, scope, arguments)
        group_id = group["group_id"]
        new_name = arguments.get("new_name")
        if action == "group_delete":
            if group_id is not None:
                connection.execute("DELETE FROM session_groups WHERE group_id=?", (group_id,))
        elif group_id is None:
            self._admin_add_group(connection, scope, new_name)
        else:
            if self._admin_group(connection, scope, new_name) is not None:
                raise CoordinationError("session_admin_group_exists")
            connection.execute("UPDATE session_groups SET name=?,revision=revision+1 "
                               "WHERE group_id=?", (new_name, group_id))
        connection.execute("UPDATE session_links SET group_name=?,revision=revision+1 "
                           "WHERE owner_id=? AND workspace_id=? AND group_name=?",
                           (new_name, *scope, name))
        return None if new_name is None else self._admin_group(connection, scope, new_name)

    def _admin_add_group(self, connection, scope, name):
        if self._admin_group(connection, scope, name) is not None:
            raise CoordinationError("session_admin_group_exists")
        self._admin_require_group_capacity(connection, scope)
        connection.execute("INSERT INTO session_groups VALUES(?,?,?,?,1)",
                           (uuid4().hex, scope[1], scope[0], name))
        return self._admin_group(connection, scope, name)
