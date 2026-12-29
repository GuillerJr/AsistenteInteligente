"""A-14. Real SQLite faults and a fresh signed service over the same synthetic profile."""

import sqlite3
import tempfile
from contextlib import asynccontextmanager, closing, contextmanager
from pathlib import Path

import pytest
from test_product_service import ProductPeer, coordinate, initialize, new_session

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef, StateError


@pytest.fixture
def catalog():
    with tempfile.TemporaryDirectory(prefix="j14-") as root:
        profile = Path(root).resolve() / "p"
        profile.mkdir(mode=0o700)
        yield profile, ClientIdentity.generate()


@asynccontextmanager
async def opened(profile, identity):
    peer = ProductPeer()
    service = JarvisService(profile, peer, bootstrap_public_key=identity.public_key)
    peer.service = service
    try:
        await service.start()
        async with LocalRpcClient(profile, identity=identity) as client:
            await initialize(client)
            yield service, client
    finally:
        await service.aclose()


@contextmanager
def abort_write(database, event):
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        db.execute(f"CREATE TRIGGER synthetic_abort AFTER {event} "
                   "BEGIN SELECT RAISE(ABORT, 'private_sql_diagnostic'); END")
        try:
            yield
        finally:
            db.execute("DROP TRIGGER synthetic_abort")


async def listed(client, *, include_archived=False):
    value = await client.call("sessions.list", {"include_archived": include_archived})
    return {row["session_id"]: row for row in value["sessions"]}


async def test_archive_and_title_are_atomic_after_sqlite_abort_and_restart(catalog):
    profile, _ = catalog
    async with opened(*catalog) as (_, client):
        ref = await new_session(client, title="Inicial")
        other = await new_session(client, title="Conservado")
        temporary = await new_session(client, title="Volátil", temporary=True)
        updated = await client.call("sessions.update", {
            **ref, "title": "Revisión guardada", "archived": True,
        })
        assert updated["session"]["title"] == "Revisión guardada"
        assert updated["session"]["archived"] is True
        with abort_write(profile / "jarvis.sqlite3", "UPDATE ON sessions"):
            with pytest.raises(RpcError) as failure:
                await client.call("sessions.update", {
                    **ref, "title": "No confirmado", "archived": False,
                })
        assert (failure.value.code, failure.value.message) == (-32010, "state_unavailable")
        assert set(await listed(client)) == {other["session_id"], temporary["session_id"]}
        all_saved = await listed(client, include_archived=True)
        assert all_saved[ref["session_id"]] == updated["session"]
        for filename, table in (("jarvis.sqlite3", "sessions"),
                                ("session-coordination.sqlite3", "session_links")):
            with closing(sqlite3.connect(profile / filename)) as db:
                assert db.execute(f"SELECT 1 FROM {table} WHERE session_id=?",
                                  (temporary["session_id"],)).fetchone() is None

    async with opened(*catalog) as (_, client):
        assert set(await listed(client)) == {other["session_id"]}
        all_saved = await listed(client, include_archived=True)
        assert set(all_saved) == {ref["session_id"], other["session_id"]}
        assert all_saved[ref["session_id"]] == updated["session"]
        assert all_saved[other["session_id"]]["title"] == "Conservado"
        await client.call("sessions.update", {**ref, "archived": False})
        restored = (await listed(client))[ref["session_id"]]
        assert restored == {**updated["session"], "archived": False}


async def test_failed_initial_binding_never_leaves_a_hidden_session(catalog):
    profile, _ = catalog
    async with opened(*catalog) as (_, client):
        survivor = await new_session(client)
        with abort_write(profile / "session-coordination.sqlite3", "INSERT ON session_links"):
            with pytest.raises(RpcError) as failure:
                await new_session(client, title="Sin alta")
        assert (failure.value.code, failure.value.message) == (-32041, "coordination_unavailable")
        assert set(await listed(client, include_archived=True)) == {survivor["session_id"]}

    async with opened(*catalog) as (_, client):
        assert set(await listed(client, include_archived=True)) == {survivor["session_id"]}
        with closing(sqlite3.connect(profile / "jarvis.sqlite3")) as db:
            assert db.execute("SELECT session_id FROM sessions").fetchall() == [
                (survivor["session_id"],)
            ]


async def test_delete_aborted_in_state_preserves_binding_on_restart(catalog):
    profile, _ = catalog
    async with opened(*catalog) as (_, client):
        ref = await new_session(client)
        original = (await client.call("product.snapshot", ref))["binding"]
        with abort_write(profile / "jarvis.sqlite3", "DELETE ON sessions"):
            with pytest.raises(RpcError) as failure:
                await client.call("sessions.delete", ref)
        assert (failure.value.code, failure.value.message) == (-32038, "session_cleanup_pending")

    async with opened(*catalog) as (_, client):
        assert set(await listed(client)) == {ref["session_id"]}
        assert (await client.call("product.snapshot", ref))["binding"] == original
        await client.call("sessions.delete", ref)
        assert await listed(client, include_archived=True) == {}


async def test_orphan_after_link_delete_abort_never_blocks_or_revives_a_session(catalog):
    profile, identity = catalog
    database = profile / "session-coordination.sqlite3"
    async with opened(*catalog) as (service, client):
        survivor = await new_session(client, title="Conservada")
        removed = await new_session(client, title="Eliminada")
        for ref in (survivor, removed):
            binding = (await client.call("product.snapshot", ref))["binding"]
            await coordinate(client, ref, "session.bind", {
                "workspace_id": binding["workspace_id"], "expected_revision": binding["revision"],
                "group": "Grupo", "pinned": False,
            })
        with abort_write(database, "DELETE ON session_links"):
            with pytest.raises(RpcError) as failure:
                await client.call("sessions.delete", removed)
        assert (failure.value.code, failure.value.message) == (-32038, "session_cleanup_pending")
        await check_filtered_catalog(service, client, identity, survivor, removed)

    async with opened(*catalog) as (service, client):
        await check_filtered_catalog(service, client, identity, survivor, removed)
        with closing(sqlite3.connect(database)) as db:
            # A read never destroys evidence or retries uncertain cleanup.
            assert db.execute("SELECT 1 FROM session_links WHERE session_id=?",
                              (removed["session_id"],)).fetchone() == (1,)


async def check_filtered_catalog(service, client, identity, survivor, removed):
    expected = {survivor["session_id"]}
    assert set(await listed(client, include_archived=True)) == expected
    snapshot = await client.call("product.snapshot", survivor)
    assert {row["session_id"] for row in snapshot["sessions"]} == expected
    assert snapshot["sessions"][0]["title"] == "Conservada"
    api = service.product.coordination
    assert "title" not in api.list_sessions(identity.client_id)[0]
    for group in (None, "Grupo"):
        page = api.admin_list(identity.client_id, SessionRef(**survivor), group_name=group)
        assert {row["session_id"] for row in page["sessions"]} == expected
        assert page["groups"][0]["member_count"] == 1
        if group:
            assert page["groups"][0]["targets"] is None
    with pytest.raises(StateError, match="session_not_found"):
        api.get_session(identity.client_id, SessionRef(**removed))


async def test_unavailable_state_is_not_silently_filtered(catalog, monkeypatch):
    async with opened(*catalog) as (service, client):
        origin, other = await new_session(client), await new_session(client)
        api = service.product.coordination
        lookup = api.assert_session

        def unavailable(ref):
            if ref.session_id == other["session_id"]:
                raise StateError("state_unavailable")
            return lookup(ref)

        with monkeypatch.context() as patch:
            patch.setattr(api, "assert_session", unavailable)
            with pytest.raises(RpcError) as failure:
                await client.call("product.snapshot", origin)
            assert (failure.value.code, failure.value.message) == (-32010, "state_unavailable")
        assert len((await client.call("product.snapshot", origin))["sessions"]) == 2
