"""Versioned group folder bindings are history only in portable profile backups."""

import sqlite3
from contextlib import closing

import pytest
from test_session_coordination import OWNER, Harness

from jarvis_core.product_recovery import (
    SIDECAR,
    ProductRecoveryError,
    _digest,
    decode_product_document,
    export_product_state,
    import_product_state,
    validate_product_document,
)
from jarvis_core.session_coordination import SessionCoordinationStore

GROUP, SECOND_GROUP = "a" * 32, "b" * 32
DIGEST = "d3" * 32


@pytest.fixture
def profile(tmp_path):
    host = Harness(tmp_path)
    host.store.close()
    host.database = host.directory / "session-coordination.sqlite3"
    try:
        yield host
    finally:
        host.close()


def _group(connection, host, group_id, name):
    connection.execute("INSERT INTO session_groups VALUES(?,?,?,?,5)",
                       (group_id, host.workspace_id, OWNER, name))


def _legacy_database(host, version):
    with closing(sqlite3.connect(host.database, isolation_level=None)) as connection:
        SessionCoordinationStore._initialize(connection, version=version)
        info = host.workspace_path.stat()
        connection.execute("INSERT INTO workspaces VALUES(?,?,?,?,?,2,?,1)",
                           (host.workspace_id, "Trabajo", str(host.workspace_path),
                            info.st_dev, info.st_ino, OWNER))
        if version >= 2:
            _group(connection, host, GROUP, "Primero")
        if version >= 3:
            connection.execute("INSERT INTO group_preferences VALUES(?,3,1)", (GROUP,))
    host.database.chmod(0o600)


@pytest.mark.parametrize("version", [1, 2, 3])
def test_group_workspaces_migrate_without_implicit_bindings_and_restore_inert(profile, version):
    host = profile
    _legacy_database(host, version)
    legacy = decode_product_document(export_product_state(host.directory))
    old, = legacy["archives"]
    assert "group_workspaces" not in old["source"]["coordination"]
    import_product_state(legacy, host.directory, authorize=lambda: None)

    host.store = host.open_store()
    with host.store._transaction(False) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        assert connection.execute("SELECT * FROM group_workspaces").fetchall() == []
        if version == 1:
            _group(connection, host, GROUP, "Primero")
        assert connection.execute("SELECT revision FROM session_groups").fetchone()[0] == 5
        if version == 3:
            row = connection.execute("SELECT * FROM group_preferences").fetchone()
            assert tuple(row) == (GROUP, 3, 1)
        _group(connection, host, SECOND_GROUP, "Segundo")
        connection.executemany("INSERT INTO group_workspaces VALUES(?,?,2,'Trabajo',?,?)",
                               [(GROUP, host.workspace_id, 0, None),
                                (SECOND_GROUP, host.workspace_id, 1, DIGEST)])
        connection.execute("UPDATE workspaces SET revision=3,name='Nombre actual'")
    host.store.close()

    host.store = host.open_store()
    with host.store._transaction(False) as connection:
        rows = connection.execute("SELECT * FROM group_workspaces ORDER BY group_id")
        persisted = [dict(row) for row in rows]
        assert [row["checkout_sha256"] for row in persisted] == [None, DIGEST]
        assert all(row["workspace_name"] == "Trabajo" and row["workspace_revision"] == 2
                   for row in persisted)
    host.store.close()
    mixed = decode_product_document(export_product_state(host.directory))
    assert len(mixed["archives"]) == 2 and old in mixed["archives"]
    current, = [archive for archive in mixed["archives"] if archive != old]
    assert current["source"]["coordination"]["group_workspaces"] == persisted
    restored = host.directory.parent / "restored"
    restored.mkdir(mode=0o700)
    receipt = import_product_state(mixed, restored, authorize=lambda: None)
    assert receipt["history_only"] and not receipt["live_objects_created"]
    assert {path.name for path in restored.iterdir()} == {SIDECAR}
    document = decode_product_document((restored / SIDECAR).read_bytes())
    assert document["archives"] == mixed["archives"]
    assert document["disarms"]["external_paths_active"] is False


def test_fresh_group_workspace_constraints_and_cascade(profile):
    host = profile
    host.store = host.open_store()
    host.workspace()
    with host.store._transaction(False) as connection:
        _group(connection, host, GROUP, "Primero")
        insert = "INSERT INTO group_workspaces VALUES(?,?,1,'Trabajo',?,?)"
        for flag, digest in [(0, DIGEST), (1, None), (1, "f"), (1, DIGEST.upper()),
                             (1, DIGEST + "\x00"), (2, None)]:
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(insert, (GROUP, host.workspace_id, flag, digest))
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(insert, (GROUP, "f" * 32, 0, None))
        connection.execute(insert, (GROUP, host.workspace_id, 1, DIGEST))
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(insert, (GROUP, host.workspace_id, 0, None))
        connection.execute("DELETE FROM session_groups WHERE group_id=?", (GROUP,))
        assert connection.execute("SELECT * FROM group_workspaces").fetchone() is None
        assert connection.execute("SELECT count(*) FROM workspaces").fetchone()[0] == 1


@pytest.mark.parametrize("change", [
    {"checkout_sha256": DIGEST}, {"worktree": 1}, {"worktree": 1, "checkout_sha256": "bad"},
    {"workspace_id": "f" * 32}, {"group_id": SECOND_GROUP}, {"workspace_revision": 0},
])
def test_recovery_rejects_invalid_group_workspace_even_with_recomputed_digest(profile, change):
    host = profile
    host.store = host.open_store()
    host.workspace()
    with host.store._transaction(False) as connection:
        _group(connection, host, GROUP, "Primero")
        connection.execute("INSERT INTO group_workspaces VALUES(?,?,1,'Trabajo',0,NULL)",
                           (GROUP, host.workspace_id))
    host.store.close()
    value = decode_product_document(export_product_state(host.directory))
    archive, = value["archives"]
    archive["source"]["coordination"]["group_workspaces"][0].update(change)
    archive["archive_id"] = _digest(archive["source"])
    with pytest.raises(ProductRecoveryError, match="product_recovery_group_workspace_invalid"):
        validate_product_document(value)
