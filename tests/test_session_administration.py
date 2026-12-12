"""Synthetic scope, review and recovery regressions for session administration."""

import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from test_session_coordination import OTHER, OWNER, READER, Harness

from jarvis_core.product_recovery import (
    SIDECAR,
    decode_product_document,
    export_product_state,
    import_product_state,
)
from jarvis_core.session_administration import ADMIN_BATCH_LIMIT, validate_admin_action
from jarvis_core.session_coordination import SessionCoordinationStore
from jarvis_core.session_coordination_types import CoordinationError


@pytest.fixture
def scope(tmp_path):
    host = Harness(tmp_path)
    try:
        host.workspace()
        yield host, host.session()
    finally:
        host.close()


def target(host, ref):
    return {"session_id": ref.session_id,
            "expected_revision": host.store.get_session(OWNER, ref)["revision"],
            "expected_title": host.state.get_session(ref).title}


def apply(host, origin, action, *, expected=None, guard=lambda: None, assert_assignee=None):
    if expected is None:
        expected = {key: value for key, value in host.store.admin_list(OWNER, origin).items()
                    if key in {"workspace_id", "security_generation"}}
    return host.store.admin_apply(OWNER, origin, action, guard=guard,
                                  expected_origin=expected, assert_assignee=assert_assignee)


def group_change(host, origin, action, name, **extra):
    group, = host.store.admin_list(OWNER, origin, group_name=name)["groups"]
    return {"action": action, "name": name, "group_id": group["group_id"],
            "expected_group_revision": group["revision"], "targets": group["targets"], **extra}


def reviewed_group(group):
    return {"name": group["name"], "group_id": group["group_id"],
            "expected_group_revision": group["revision"]}


def test_reviewed_catalog_order_and_session_order_survive_restart(scope):
    host, origin = scope
    first, second, third = host.session(), host.session(), host.session()
    groups = [apply(host, origin, {"action": "group_create", "name": name})["group"]
              for name in ("Beta", "Alfa")]
    entries = [reviewed_group(group) for group in groups]
    replaced = [entries[0], {**entries[1], "group_id": uuid4().hex}]
    for invalid, reason in [([entries[0]], "group_changed"), (entries * 2, "groups_invalid"),
                            (replaced, "group_changed")]:
        with pytest.raises(CoordinationError, match=reason):
            apply(host, origin, {"action": "group_order", "groups": invalid})
    operation = {"action": "group_order", "groups": entries}
    ordered = apply(host, origin, operation)["groups"]
    assert [(g["name"], g["revision"], g["position"]) for g in ordered] == [
        ("Beta", 2, 0), ("Alfa", 2, 1)]
    with pytest.raises(CoordinationError, match="group_changed"):
        apply(host, origin, operation)
    apply(host, origin, {"action": "group_join", **reviewed_group(ordered[0]),
                         "default_pinned": None, "targets": [target(host, ref)
                                                           for ref in (first, second, third)]})
    reorder = {"action": "order", "targets": [target(host, third), target(host, first)]}
    apply(host, origin, reorder)
    with pytest.raises(CoordinationError, match="revision_changed"):
        apply(host, origin, reorder)
    host.store.close()
    host.store = host.open_store()
    assert host.store.admin_list(OWNER, origin, limit=1)["groups"][0]["name"] == "Beta"
    assert host.store.admin_list(OWNER, origin, offset=1)["groups"][0]["name"] == "Alfa"
    for rows in (host.store.list_sessions(OWNER, group="Beta"),
                 host.store.admin_list(OWNER, origin, group_name="Beta")["sessions"]):
        assert [row["session_id"] for row in rows] == [third.session_id, first.session_id,
                                                       second.session_id]


@pytest.mark.parametrize("default", [False, True, None])
def test_group_preference_requires_exact_review_and_separate_join(scope, default):
    host, origin = scope
    first, second = host.session(), host.session()
    group = apply(host, origin, {"action": "group_create", "name": "Trabajo"})["group"]
    host.store.bind_session(OWNER, first, workspace_id=host.workspace_id, expected_revision=1,
                            group="Trabajo", pinned=not default)
    host.store.bind_session(OWNER, second, workspace_id=host.workspace_id,
                            expected_revision=1, pinned=not default)
    change = {"action": "group_defaults", **reviewed_group(group), "default_pinned": default}
    with pytest.raises(CoordinationError, match="pin_invalid"):
        apply(host, origin, {**change, "default_pinned": 1})
    updated = apply(host, origin, change)["group"]
    assert updated.get("default_pinned") is default
    assert host.store.get_session(OWNER, first)["pinned"] is (not default)
    with pytest.raises(CoordinationError, match="group_changed"):
        apply(host, origin, change)
    join = {"action": "group_join", **reviewed_group(updated), "default_pinned": default,
            "targets": [target(host, second)]}
    with pytest.raises(CoordinationError, match="group_changed"):
        apply(host, origin, {**join, "default_pinned": not default})
    assert host.store.get_session(OWNER, second)["group"] is None
    host.store.close()
    host.store = host.open_store()
    joined = apply(host, origin, join)["sessions"][0]
    assert joined["group"] == "Trabajo" and joined["pinned"] is (default is not False)
    renamed = apply(host, origin, group_change(host, origin, "group_rename", "Trabajo",
                                               new_name="Final"))["group"]
    assert renamed.get("default_pinned") is default
    apply(host, origin, group_change(host, origin, "group_delete", "Final"))
    recreated = apply(host, origin, {"action": "group_create", "name": "Final"})["group"]
    assert recreated["group_id"] != group["group_id"] and "default_pinned" not in recreated


def test_revocation_rolls_back_catalog_positions_and_revisions(scope):
    host, origin = scope
    groups = [apply(host, origin, {"action": "group_create", "name": name})["group"]
              for name in ("Alfa", "Beta")]
    calls = 0

    def guard():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise CoordinationError("cancelled")

    with pytest.raises(CoordinationError, match="cancelled"):
        apply(host, origin, {"action": "group_order",
                             "groups": [reviewed_group(g) for g in reversed(groups)]}, guard=guard)
    assert host.store.admin_list(OWNER, origin)["groups"] == groups


def test_batch_updates_exact_sessions_and_reports_revisions(scope):
    host, origin = scope
    first, second, outside = host.session(), host.session(), host.session()
    group = apply(host, origin, {"action": "group_create", "name": "Producción"})["group"]
    result = apply(host, origin, {"action": "patch_many", "targets": [target(host, second),
                   target(host, first)], "changes": {"group": "Producción", "pinned": True},
                   "group_id": group["group_id"]})
    assert [(row["session_id"], row["group"], row["revision"], row["pinned"])
            for row in result["sessions"]] == [(ref.session_id, "Producción", 2, True)
                                                for ref in (second, first)]
    for ref in (origin, outside):
        assert host.store.get_session(OWNER, ref)["revision"] == 1
    overview = host.store.admin_list(OWNER, origin, limit=1)
    assert overview["next_offset"] == 1 and overview["has_more"]
    assert overview["groups"] == [{**group, "member_count": 2}]
    observed = host.store.admin_list(OWNER, origin, group_name="Producción")
    assert observed["groups"][0]["targets"] == sorted(
        [target(host, first), target(host, second)], key=lambda row: row["session_id"])


@pytest.mark.parametrize("failure,error", [
    ("stale", "revision_changed"), ("title", "title_changed"), ("busy", "session_busy"),
    ("duplicate", "duplicate_target"), ("cancel", "cancelled"),
])
def test_batch_rollback_including_revocation_at_commit_cut(scope, failure, error):
    host, origin = scope
    first, second = host.session(), host.session()
    reviewed = [target(host, first), target(host, second)]
    if failure == "stale":
        reviewed[1]["expected_revision"] += 1
    elif failure == "title":
        host.state.update_session(second, title="Otro título")
    elif failure == "busy":
        host.busy.add(second)
    elif failure == "duplicate":
        reviewed[1] = reviewed[0]
    calls = 0

    def guard():
        nonlocal calls
        calls += 1
        if failure == "cancel" and calls == 2:
            raise CoordinationError("cancelled")

    with pytest.raises(CoordinationError, match=error):
        apply(host, origin, {"action": "patch_many", "targets": reviewed,
                             "changes": {"pinned": True}}, guard=guard)
    for ref in (first, second):
        row = host.store.get_session(OWNER, ref)
        assert not row["pinned"] and row["revision"] == 1


def test_management_excludes_collaborations_foreign_workspace_and_unknown_ids(scope, tmp_path):
    host, origin = scope
    workspace = tmp_path.resolve() / "other"
    workspace.mkdir(mode=0o700)
    owner_workspace = uuid4().hex
    host.store.register_workspace(OTHER, workspace_id=owner_workspace, name="Otro", path=workspace)
    foreign = host.state.create_session(title="Sólo de otro cliente").ref
    host.store.bind_session(OTHER, foreign, workspace_id=owner_workspace)
    host.store.set_member(OTHER, foreign, member_id=OWNER, role="collaborate", expected_revision=1)
    assert host.store.admin_list(OWNER, origin)["sessions"][0]["session_id"] == origin.session_id
    for session_id in (foreign.session_id, uuid4().hex):
        with pytest.raises(CoordinationError, match="access_denied"):
            apply(host, origin, {"action": "patch_many", "targets": [{"session_id": session_id,
                  "expected_revision": 2, "expected_title": "Sólo de otro cliente"}],
                  "changes": {"pinned": True}})
    with pytest.raises(CoordinationError, match="access_denied"):
        host.store.admin_list(OWNER, foreign)
    owner_directory = tmp_path.resolve() / "owner-second"
    owner_directory.mkdir(mode=0o700)
    second_id = uuid4().hex
    host.store.register_workspace(OWNER, workspace_id=second_id, name="Segundo",
                                  path=owner_directory)
    owned = host.state.create_session(title="Fuera de esta carpeta").ref
    host.store.bind_session(OWNER, owned, workspace_id=second_id)
    with pytest.raises(CoordinationError, match="access_denied"):
        apply(host, origin, {"action": "patch_many", "targets": [target(host, owned)],
                             "changes": {"pinned": True}})
    with pytest.raises(CoordinationError, match="origin_changed"):
        apply(host, origin, {"action": "group_create", "name": "Otro"},
              expected={"workspace_id": second_id, "security_generation": 0})


@pytest.mark.parametrize("reason", ["shared", "archived"])
def test_scope_requires_active_private_origin(scope, reason):
    host, origin = scope
    if reason == "shared":
        host.store.set_member(OWNER, origin, member_id=READER, role="read", expected_revision=1)
    else:
        host.state.update_session(origin, archived=True)
    with pytest.raises(CoordinationError, match="private_origin_required"):
        host.store.admin_list(OWNER, origin)


def test_temporary_management_does_not_initialize_disk(tmp_path):
    host = Harness(tmp_path)
    try:
        host.workspace(temporary=True)
        origin = host.session(temporary=True)
        with pytest.raises(CoordinationError, match="durable_required"):
            host.store.admin_list(OWNER, origin)
        with pytest.raises(CoordinationError, match="durable_required"):
            host.store.admin_apply(OWNER, origin, {"action": "group_create", "name": "Local"},
                guard=lambda: None, expected_origin={"workspace_id": host.workspace_id,
                                                     "security_generation": 0})
        assert not host.database.exists()
    finally:
        host.close()


def test_group_rename_delete_require_current_members_and_unique_incarnation(scope):
    host, origin = scope
    first, second = host.session(), host.session()
    group = apply(host, origin, {"action": "group_create", "name": "Cola"})["group"]
    rename = group_change(host, origin, "group_rename", "Cola", new_name="Activos")
    host.store.bind_session(OWNER, first, workspace_id=host.workspace_id,
                            expected_revision=1, group="Cola", pinned=True)
    with pytest.raises(CoordinationError, match="group_changed"):
        apply(host, origin, rename)
    rename = group_change(host, origin, "group_rename", "Cola", new_name="Activos")
    renamed = apply(host, origin, rename)
    assert renamed["group"] == {"name": "Activos", "group_id": group["group_id"],
                                "revision": 2, "member_count": 1}
    assert renamed["sessions"][0]["pinned"]
    delete = group_change(host, origin, "group_delete", "Activos")
    result = apply(host, origin, delete)
    assert result["group"] is None and result["sessions"][0]["group"] is None
    recreated = apply(host, origin, {"action": "group_create", "name": "Activos"})["group"]
    assert recreated["group_id"] != group["group_id"]
    with pytest.raises(CoordinationError, match="revision_changed"):
        apply(host, origin, delete)
    for action in [{**delete, "targets": []},
                   {"action": "patch_many", "targets": [target(host, second)],
                    "changes": {"group": "Activos"}, "group_id": group["group_id"]}]:
        with pytest.raises(CoordinationError, match="group_changed"):
            apply(host, origin, action)


def test_legacy_overfull_group_can_move_members_in_reviewed_chunks(scope):
    host, origin = scope
    members = [host.session() for _ in range(ADMIN_BATCH_LIMIT + 1)]
    for ref in members:
        host.store.bind_session(OWNER, ref, workspace_id=host.workspace_id,
                                expected_revision=1, group="Legado")
    selected, = host.store.admin_list(OWNER, origin, group_name="Legado")["groups"]
    assert selected == {"name": "Legado", "group_id": None, "revision": 0,
                        "member_count": ADMIN_BATCH_LIMIT + 1, "targets": None}
    with pytest.raises(CoordinationError, match="group_targets_unavailable"):
        apply(host, origin, {"action": "group_delete", "name": "Legado", "group_id": None,
                             "expected_group_revision": 0, "targets": []})
    apply(host, origin, {"action": "patch_many", "targets": [target(host, members[-1])],
                         "changes": {"group": None}})
    renamed = apply(host, origin, group_change(host, origin, "group_rename", "Legado",
                                              new_name="Vigente"))
    assert renamed["group"]["group_id"] is not None
    assert len(renamed["sessions"]) == ADMIN_BATCH_LIMIT


def test_assignments_are_durable_responsibility_without_acl_or_provider_changes(scope):
    host, origin = scope
    ref = host.session()
    before = host.store.get_session(OWNER, ref)
    assigned = apply(host, origin, {"action": "assign_owner", "target": target(host, ref),
                                    "assignee": {"kind": "client", "id": READER}})["sessions"][0]
    assert assigned["assignment"] == {"kind": "client", "id": READER, "assigned_by": OWNER}
    assert host.store.get_session(OWNER, ref) == {**before, "revision": before["revision"] + 1}
    assert host.state.get_session(ref).agent_id == "jarvis"
    with pytest.raises(CoordinationError, match="access_denied"):
        host.store.get_session(READER, ref)
    host.store.close()
    host.store = host.open_store()
    rows = host.store.admin_list(OWNER, origin)["sessions"]
    assert next(row for row in rows if row["session_id"] == ref.session_id) == assigned
    candidate = {"kind": "agent", "id": "agent_revision"}
    operation = {"action": "assign_owner", "target": target(host, ref), "assignee": candidate}
    with pytest.raises(CoordinationError, match="assignee_unavailable"):
        apply(host, origin, operation)
    observed = []
    changed = apply(host, origin, operation, assert_assignee=observed.append)
    assert changed["sessions"][0]["assignment"] == {**candidate, "assigned_by": OWNER}
    assert observed and all(assignee == candidate for assignee in observed)
    cleared = apply(host, origin, {"action": "assign_owner", "target": target(host, ref),
                                    "assignee": None})["sessions"][0]
    assert cleared["assignment"] is None and cleared["revision"] == 4


def test_assignee_that_becomes_unavailable_does_not_commit(scope):
    host, origin = scope
    ref = host.session()
    calls = 0

    def assignee_check(_):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise CoordinationError("assignee_revoked")

    with pytest.raises(CoordinationError, match="assignee_revoked"):
        apply(host, origin, {"action": "assign_owner", "target": target(host, ref),
                             "assignee": {"kind": "client", "id": OTHER}},
              assert_assignee=assignee_check)
    assert host.store.get_session(OWNER, ref)["revision"] == 1


@pytest.mark.parametrize("action", [
    {"action": "patch_many", "targets": [], "changes": {"pinned": True}},
    {"action": "patch_many", "targets": [], "changes": {"pinned": 1}},
    {"action": "patch_many", "targets": [], "changes": {"group": None}, "group_id": None},
    {"action": "group_create", "name": "é" * 65},
    {"action": "group_create", "name": "\ud800"},
    {"action": "group_create", "name": "Grupo", "workspace_id": "a" * 32},
])
def test_admin_validation_rejects_invalid_shapes_and_utf8(action):
    with pytest.raises(CoordinationError):
        validate_admin_action(action)


@pytest.mark.parametrize("version", [1, 2])
def test_migrated_legacy_catalog_and_new_metadata_stay_inert_in_mixed_backups(tmp_path, version):
    host = Harness(tmp_path)
    try:
        host.store.close()
        host.database = host.directory / "session-coordination.sqlite3"
        ref = host.state.create_session(title="Del formato anterior").ref
        with closing(sqlite3.connect(host.database, isolation_level=None)) as connection:
            SessionCoordinationStore._initialize(connection, version=version)
            info = host.workspace_path.stat()
            connection.execute("INSERT INTO workspaces VALUES(?,?,?,?,?,1,?,1)",
                               (host.workspace_id, "Legado", str(host.workspace_path),
                                info.st_dev, info.st_ino, OWNER))
            connection.execute("INSERT INTO session_links VALUES(?,?,?,'Legado',1,NULL,0,4,1,0)",
                               (ref.session_id, host.workspace_id, OWNER))
        host.database.chmod(0o600)
        legacy = decode_product_document(export_product_state(host.directory))
        old_archive, = legacy["archives"]
        assert ("session_groups" in old_archive["source"]["coordination"]) == (version == 2)
        assert "group_preferences" not in old_archive["source"]["coordination"]
        import_product_state(legacy, host.directory, authorize=lambda: None)

        host.store = host.open_store()
        observed = host.store.admin_list(OWNER, ref, group_name="Legado")
        assert observed["sessions"][0]["revision"] == 4 and observed["sessions"][0]["pinned"]
        assert observed["groups"][0]["group_id"] is None
        group = apply(host, ref, group_change(host, ref, "group_rename", "Legado",
                                               new_name="Migrado"))["group"]
        apply(host, ref, {"action": "group_defaults", **reviewed_group(group),
                          "default_pinned": False})
        apply(host, ref, {"action": "order", "targets": [target(host, ref)]})
        apply(host, ref, {"action": "assign_owner", "target": target(host, ref),
                          "assignee": {"kind": "client", "id": OTHER}})
        host.store.close()

        mixed = decode_product_document(export_product_state(host.directory))
        assert len(mixed["archives"]) == 2 and old_archive in mixed["archives"]
        current_archive = next(row for row in mixed["archives"] if row != old_archive)
        current = current_archive["source"]["coordination"]
        assert current["session_groups"][0]["name"] == "Migrado"
        assert current["session_assignments"][0]["assignee_id"] == OTHER
        assert current["group_preferences"][0]["default_pinned"] == 0
        assert current["session_positions"][0]["session_id"] == ref.session_id
        restored = tmp_path.resolve() / "restored"
        restored.mkdir(mode=0o700)
        receipt = import_product_state(mixed, restored, authorize=lambda: None)
        assert receipt["history_only"] and not receipt["live_objects_created"]
        assert {path.name for path in restored.iterdir()} == {SIDECAR}
        restored_document = decode_product_document((restored / SIDECAR).read_bytes())
        assert restored_document["archives"] == mixed["archives"]
    finally:
        host.close()
