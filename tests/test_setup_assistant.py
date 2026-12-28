"""Signed owner configuration and repair flows with synthetic profiles only."""

import asyncio
import json
import os
import re
import tempfile
from pathlib import Path

import pytest
from test_cold_repair import memory_fixture
from test_product_service import ProductPeer, model_tool_output, new_session, settle
from wal_fixture import oracle

from jarvis_core import cold_wal
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService


@pytest.fixture
async def assistant(request, monkeypatch):
    # Keep the Unix socket below Darwin's path limit, inside the guarded volume.
    with tempfile.TemporaryDirectory(prefix="jas-", dir=tempfile.gettempdir()) as scratch:
        root = Path(scratch).resolve()
        profile = root / "p"
        if getattr(request, "param", None) == "repair":
            scratch = root / "scratch"
            scratch.mkdir(mode=0o700)
            monkeypatch.setattr(cold_wal, "_TEMP_ROOT", scratch)
            memory_fixture(profile, "missing")
        else:
            profile.mkdir(mode=0o700)
        identity = ClientIdentity.generate()
        peer = ProductPeer()
        service = JarvisService(profile, peer, bootstrap_public_key=identity.public_key)
        peer.service = service
        clients = [LocalRpcClient(profile, identity=identity, max_frame_bytes=1024 * 1024)]
        try:
            await service.start()
            await clients[0].connect()
            yield service, clients[0], peer, root, clients
        finally:
            for client in reversed(clients):
                await client.aclose()
            await service.aclose()


async def admit(owner, service, clients, *, scope):
    identity = ClientIdentity.generate()
    revision = (await owner.call("clients.status"))["revision"]
    review = await owner.call("clients.review", {
        "public_key": identity.public_key, "scope": scope, "expected_revision": revision,
    })
    await owner.call("clients.admit", {key: review[key] for key in ("review_id", "review_digest")})
    connection = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    clients.append(connection)
    await connection.connect()
    return connection


async def finished(owner, operation):
    async with asyncio.timeout(10):
        while True:
            result = await owner.call("maintenance.status", {
                "operation_id": operation["operation_id"],
            })
            if not result["worker_pending"]:
                return result
            await asyncio.sleep(0.01)


async def pending(owner):
    async with asyncio.timeout(5):
        while not (rows := (await owner.call("maintenance.pending"))["pending"]):
            await asyncio.sleep(0.01)
    [row] = rows
    return row


def decision(card, *, allow):
    return {"approval_id": card["approval_id"], "digest": card["digest"], "allow": allow,
            **card["scope"]}


def proof(review):
    return {key: review[key] for key in ("review_id", "review_digest")}


async def workspace_result(owner, review):
    async with asyncio.timeout(5):
        while True:
            result = await owner.call("setup.workspace.result", proof(review))
            if result["status"] not in {"pending", "applying"}:
                return result
            await asyncio.sleep(0.01)


async def approve_workspace(owner, review):
    decision = await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert decision["accepted"]
    return await workspace_result(owner, review)


def folder(root, name):
    path = root / name
    path.mkdir(mode=0o700)
    return path


@pytest.mark.parametrize("bundled_layout", [False, True])
async def test_setup_status_and_doctor_are_local_and_sanitized(
    assistant, monkeypatch, bundled_layout,
):
    service, owner, peer, root, _ = assistant
    if bundled_layout:
        for name in ("runtime-home", "tmp"):
            (folder(service.directory, name) / "runtime-fixture").write_text("SYNTHETIC")
    configuration = service.config.path
    original = configuration.read_bytes() if configuration.exists() else None
    storage = oracle(service.directory)

    async def forbidden(*args, **kwargs):
        pytest.fail("Local setup and doctor should not call the synthetic provider.")

    for method in ("account_status", "login", "logout", "chat"):
        monkeypatch.setattr(peer, method, forbidden)
    status = await owner.call("setup.status")
    assert set(status) == {"profile_id", "generation", "workspace", "provider",
                           "maintenance_blocked"}
    assert status["profile_id"] == service.profile_lease.scope.profile_id
    assert status["generation"] == service.profile_lease.scope.generation
    assert status["workspace"] == {"available": True, "private_default": True}
    assert status["provider"] == {"selected": True, "required": False}
    assert status["maintenance_blocked"] is False
    assert str(root) not in json.dumps(status)

    settled = await finished(owner, await owner.call("doctor.report"))
    assert settled["phase"] == "complete", settled
    report = settled["result"]["report"]
    assert report["effect"] == "read_only_diagnostic"
    assert report["profile_id"] == status["profile_id"]
    assert report["checks"] and str(root) not in json.dumps(report)
    assert {check["role"] for check in report["checks"]}.isdisjoint({"runtime-home", "tmp"})
    assert not (await owner.call("maintenance.pending"))["pending"]
    assert oracle(service.directory) == storage
    assert (configuration.read_bytes() if configuration.exists() else None) == original


@pytest.mark.parametrize(("name", "kind"), [
    ("runtime-home", "file"), ("tmp", "symlink"), ("tmp", "nonprivate_directory"),
])
async def test_doctor_refuses_unsafe_bundled_runtime_entries(assistant, name, kind):
    service, owner, _, root, _ = assistant
    entry = service.directory / name
    if kind == "file":
        entry.touch(mode=0o600)
    elif kind == "symlink":
        entry.symlink_to(folder(root, "external"), target_is_directory=True)
    else:
        entry.mkdir(mode=0o700)
        entry.chmod(0o755)

    settled = await finished(owner, await owner.call("doctor.report"))
    assert settled["phase"] == "failed", settled
    assert settled["error_code"] == "profile_inventory_unclassified"


async def test_exact_workspace_approval_applies_to_profile_default_only(assistant):
    service, owner, peer, root, _ = assistant
    previous = folder(root, "carpeta-proyecto")
    selected = folder(root, "nueva-carpeta-predeterminada")
    await owner.call("product.initialize")
    chat = await new_session(owner)
    await owner.call("workspace.set", {**chat, "path": str(previous)})
    before = (await owner.call("workspace.get"))["workspace"]

    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    assert re.fullmatch(r"[a-f0-9]{32}", review["review_id"])
    assert re.fullmatch(r"[a-f0-9]{64}", review["review_digest"])
    assert 0 < review["expires_in_seconds"] <= 120
    assert review["before"] == {key: before[key] for key in (
        "path", "available", "private_default",
    )}
    info = selected.stat()
    assert review["workspace"] == {"path": str(selected), "device": str(info.st_dev),
                                   "inode": str(info.st_ino)}
    assert (await owner.call("setup.workspace.result", proof(review)))["status"] == "pending"
    assert (await owner.call("workspace.get"))["workspace"] == before
    assert service.config.workspace is None and not peer.calls

    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "review_digest": "0" * 64,
                                                   "allow": True})
    assert (await owner.call("workspace.get"))["workspace"] == before

    assert (await owner.call("setup.workspace.decide", {**proof(review), "allow": True}))[
        "accepted"
    ]
    result = await workspace_result(owner, review)
    assert result == {
        **proof(review), "status": "applied",
        "workspace": {"path": str(selected), "available": True, "private_default": False},
        "error_code": None,
    }
    assert service.config.workspace == str(selected)
    assert (await owner.call("workspace.get"))["workspace"]["path"] == str(selected)
    assert (await owner.call("workspace.get", chat))["workspace"]["path"] == str(previous)
    new_chat = await new_session(owner)
    assert (await owner.call("workspace.get", new_chat))["workspace"]["path"] == str(selected)
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert await workspace_result(owner, review) == result
    with pytest.raises(RpcError, match="setup_workspace_already_selected"):
        await owner.call("setup.workspace.review", {"path": str(selected)})
    assert not peer.calls


async def test_workspace_review_requires_the_originating_owner(assistant):
    service, owner, _, root, clients = assistant
    reader = await admit(owner, service, clients, scope="read")
    other = await admit(owner, service, clients, scope="owner")
    selected = folder(root, "sólo-dueño")
    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    for method, params in (
        ("setup.status", {}),
        ("setup.workspace.review", {"path": str(selected)}),
        ("setup.workspace.result", proof(review)),
        ("setup.workspace.decide", {**proof(review), "allow": True}),
    ):
        with pytest.raises(RpcError) as rejected:
            await reader.call(method, params)
        assert rejected.value.code == -32003
    for method, params in (
        ("setup.workspace.result", proof(review)),
        ("setup.workspace.decide", {**proof(review), "allow": True}),
    ):
        with pytest.raises(RpcError, match="setup_workspace_review_stale"):
            await other.call(method, params)
    assert service.config.workspace is None
    assert (await owner.call("setup.workspace.decide", {**proof(review), "allow": False}))[
        "accepted"
    ]
    result = await workspace_result(owner, review)
    assert result["status"] == "denied" and result["workspace"] is None
    assert service.config.workspace is None


async def test_setup_review_cannot_be_authorized_via_generic_maintenance(assistant):
    service, owner, _, root, _ = assistant
    review = await owner.call("setup.workspace.review", {"path": str(folder(root, "preparada"))})
    assert not (await owner.call("maintenance.pending"))["pending"]
    async with asyncio.timeout(5):
        while not (rows := service.authority.pending_host(service.profile_lease.scope)):
            await asyncio.sleep(0.01)
    [row] = rows
    assert row.purpose.value == "setup.workspace.set"
    params = {"approval_id": row.approval_id, "digest": row.digest,
              "profile_id": row.scope.profile_id, "generation": row.scope.generation,
              "allow": True}
    try:
        response = await owner.call("maintenance.decide", params)
    except RpcError as error:
        assert error.code in {-32040, -32046}
    else:
        assert response["accepted"] is False
    assert (await owner.call("setup.workspace.result", proof(review)))["status"] == "pending"
    assert service.config.workspace is None


async def test_workspace_review_expiration_is_terminal(assistant, monkeypatch):
    service, owner, _, root, _ = assistant
    review = await owner.call("setup.workspace.review", {"path": str(folder(root, "caducada"))})
    now = service.setup_assistant.clock()
    monkeypatch.setattr(service.setup_assistant, "clock", lambda: now + 121)
    result = await workspace_result(owner, review)
    assert result == {**proof(review), "status": "expired", "workspace": None,
                      "error_code": "setup_workspace_review_expired"}
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert service.config.workspace is None


async def test_workspace_retargeting_fails_closed(assistant):
    service, owner, _, root, _ = assistant
    selected = folder(root, "carpeta-elegida")
    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    selected.rename(root / "carpeta-original")
    selected.mkdir(mode=0o700)
    assert str(selected.stat().st_ino) != review["workspace"]["inode"]
    assert (await owner.call("setup.workspace.decide", {**proof(review), "allow": True}))[
        "accepted"
    ]
    result = await workspace_result(owner, review)
    assert result["status"] == "failed" and result["workspace"] is None
    assert result["error_code"] == "setup_workspace_changed"
    assert service.config.workspace is None
    assert not (await owner.call("maintenance.pending"))["pending"]


async def test_workspace_review_detects_an_independent_configuration_change(assistant):
    service, owner, _, root, _ = assistant
    ref = await new_session(owner)
    selected = folder(root, "configuración-en-revisión")
    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    scope = service.profile_lease.scope
    fingerprint = "b" * 64
    # Simulate another writer of the config file without a change in host scope.
    service.config.bind(ref["session_id"], fingerprint)
    changed = service.config.path.read_bytes()
    assert service.profile_lease.scope == scope

    assert (await owner.call("setup.workspace.decide", {**proof(review), "allow": True}))[
        "accepted"
    ]
    result = await workspace_result(owner, review)
    assert result == {**proof(review), "status": "failed", "workspace": None,
                      "error_code": "setup_workspace_changed"}
    assert service.config.path.read_bytes() == changed
    assert service.config.workspace is None
    assert service.config.binding_matches(ref["session_id"], fingerprint)


async def test_revoked_client_cannot_publish_workspace(assistant):
    service, owner, _, root, clients = assistant
    origin = await admit(owner, service, clients, scope="owner")
    review = await origin.call("setup.workspace.review", {"path": str(folder(root, "revocada"))})
    revision = (await owner.call("clients.status"))["revision"]
    revoked = await owner.call("clients.revoke", {
        "client_id": origin.identity.client_id, "expected_revision": revision,
    })
    assert revoked["revoked"]
    with pytest.raises(RpcError):
        await origin.call("setup.workspace.decide", {**proof(review), "allow": True})
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert service.config.workspace is None


@pytest.mark.parametrize("fault", ["expiry", "partial_write", "replace"])
async def test_workspace_failure_requires_new_review_and_preserves_selection(
        assistant, monkeypatch, fault):
    service, owner, _, root, _ = assistant
    initial = folder(root, "aprobada")
    selected = await owner.call("setup.workspace.review", {"path": str(initial)})
    assert (await approve_workspace(owner, selected))["status"] == "applied"
    config = service.config._resource
    config.bind("a" * 32, "b" * 64)
    previous, identity = config.path.read_bytes(), config.path.stat()
    candidate = {"path": str(folder(root, "propuesta"))}
    review = await owner.call("setup.workspace.review", candidate)
    stage, write, replace = config._write_temporary, os.write, os.replace
    now = service.setup_assistant.clock()
    hits = []

    def partial_write(fd, data):
        if not hits:
            hits.append("prefix")
            return write(fd, data[:8])
        hits.append("partial_write")
        raise OSError("synthetic short write")

    def fail_replace(src, dst, **kwargs):
        if dst == config.path.name:
            hits.append("replace")
            raise OSError("synthetic rename failure")
        return replace(src, dst, **kwargs)

    def stage_with_fault(parent, data):
        if fault == "partial_write":
            with monkeypatch.context() as io:
                io.setattr(os, "write", partial_write)
                return stage(parent, data)
        name = stage(parent, data)
        hits.append("expiry")
        patch.setattr(service.setup_assistant, "clock", lambda: now + 121)
        return name

    with monkeypatch.context() as patch:
        if fault == "replace":
            patch.setattr(os, "replace", fail_replace)
        else:
            patch.setattr(config, "_write_temporary", stage_with_fault)
        result = await approve_workspace(owner, review)
    assert hits == (["prefix", fault] if fault == "partial_write" else [fault])
    assert result == {**proof(review), "workspace": None,
                      "status": "expired" if fault == "expiry" else "failed",
                      "error_code": ("setup_workspace_review_expired" if fault == "expiry"
                                     else "setup_workspace_unavailable")}
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert os.path.samestat(identity, config.path.stat()) and config.path.read_bytes() == previous
    assert config.binding_matches("a" * 32, "b" * 64)
    assert not list(service.directory.glob(".configuration-*"))
    assert (await owner.call("workspace.get"))["workspace"]["path"] == str(initial)
    retry = await owner.call("setup.workspace.review", candidate)
    assert proof(retry) != proof(review)
    assert (await approve_workspace(owner, retry))["status"] == "applied"
    assert config.workspace == candidate["path"]
    assert not config.binding_matches("a" * 32, "b" * 64)


@pytest.mark.parametrize("fault", ["directory_sync", "replace_ack"])
async def test_workspace_publication_without_durable_ack_remains_unknown(
        assistant, monkeypatch, fault):
    service, owner, _, root, _ = assistant
    selected = folder(root, "escritura-incierta")
    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    profile_info = service.directory.stat()
    configuration = service.config.path
    original_fsync = os.fsync
    original_replace = os.replace
    lost_acks = []

    def lose_replace_ack(src, dst, **kwargs):
        original_replace(src, dst, **kwargs)
        if dst == configuration.name:
            lost_acks.append(True)
            raise OSError("synthetic lost acknowledgement after rename")

    def lose_profile_directory_ack(descriptor):
        opened = os.fstat(descriptor)
        if ((opened.st_dev, opened.st_ino) == (profile_info.st_dev, profile_info.st_ino)
                and configuration.is_file() and not lost_acks):
            lost_acks.append(True)
            raise OSError("synthetic configuration directory fsync failure")
        return original_fsync(descriptor)

    with monkeypatch.context() as patch:
        if fault == "directory_sync":
            patch.setattr(os, "fsync", lose_profile_directory_ack)
        else:
            patch.setattr(os, "replace", lose_replace_ack)
        assert (await owner.call("setup.workspace.decide", {**proof(review), "allow": True}))[
            "accepted"
        ]
        result = await workspace_result(owner, review)
    assert lost_acks == [True]
    assert result == {**proof(review), "status": "unknown", "workspace": None,
                      "error_code": "setup_workspace_outcome_unknown"}
    assert json.loads(configuration.read_bytes())["workspace"] == str(selected)
    assert service._configured_workspace is None
    assert service._closing
    published = configuration.stat()
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(review), "allow": True})
    with pytest.raises(RpcError):
        await owner.call("setup.workspace.review", {"path": str(folder(root, "bloqueada"))})
    assert (await workspace_result(owner, review)) == result
    assert configuration.stat().st_ino == published.st_ino


@pytest.mark.parametrize("goal", ["configure", "repair"])
async def test_jarvis_setup_model_guidance_has_no_write_or_secret(assistant, goal):
    service, owner, peer, root, _ = assistant
    await owner.call("product.initialize")
    ref = await new_session(owner)
    request = f"Guía sintética {goal}"
    peer.scoped_calls[request] = [("jarvis_setup", {"goal": goal})]
    config_before = service.config.workspace
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    settled = await settle(owner, ref, run)
    assert settled["status"] == "completed", settled
    result = model_tool_output(peer.scoped_outputs[request][0])
    assert result["goal"] == goal and len(result["steps"]) == 3
    assert result["handoff"] == "Ajustes → Mantenimiento → Asistente del sistema"
    assert result["account_status_checked"] is False and result["changes_applied"] is False
    assert str(root) not in json.dumps(result)
    assert not (await owner.call("approvals.list", {**ref, "run_id": run}))["approvals"]
    assert not (await owner.call("maintenance.pending"))["pending"]
    assert service.config.workspace == config_before
    assert [call["message"] for call in peer.calls] == [request]


async def test_jarvis_setup_model_cannot_inject_path_or_operation(assistant):
    service, owner, peer, root, _ = assistant
    await owner.call("product.initialize")
    ref = await new_session(owner)
    path = folder(root, "fuera-del-catálogo")
    request = "Efecto de modelo inválido"
    peer.scoped_calls[request] = [("jarvis_setup", {
        "goal": "configure", "path": str(path), "allow": True,
    })]
    run = (await owner.call("runs.start", {**ref, "message": request}))["run_id"]
    row = await settle(owner, ref, run)
    assert (row["status"], row["error"]) == ("failed", "invalid_arguments")
    assert not row["action_receipts"]
    assert not (await owner.call("approvals.list", {**ref, "run_id": run}))["approvals"]
    assert service.config.workspace is None


@pytest.mark.parametrize("assistant", ["repair"], indirect=True)
async def test_doctor_reports_corrupt_cold_memory_without_repairing_it(assistant):
    service, owner, peer, _, _ = assistant
    original = oracle(service.directory)

    settled = await finished(owner, await owner.call("doctor.report"))

    assert settled["phase"] == "complete", settled
    report = settled["result"]["report"]
    assert report["status"] == "corrupt" and report["effect"] == "read_only_diagnostic"
    memory = next(row for row in report["checks"] if row["role"] == "memory")
    assert memory["status"] == "corrupt" and memory["code"] == "doctor_sqlite_corrupt"
    assert "preserve_corrupt_resource" in report["suggestions"]
    assert oracle(service.directory) == original and not peer.calls


@pytest.mark.parametrize("assistant", ["repair"], indirect=True)
@pytest.mark.parametrize("allow", [False, True])
async def test_repair_uses_existing_exact_host_review_and_keeps_original(assistant, allow):
    service, owner, peer, root, _ = assistant
    original = oracle(service.directory)
    destination = root / "copia-reparada"
    read = await owner.call("doctor.repair.review", {
        "role": "memory", "repair_kind": "memory_fts_rebuild",
        "destination_parent": str(root), "name": destination.name,
    })
    prepared = await finished(owner, read)
    assert prepared["phase"] == "complete", prepared
    review = prepared["result"]["review"]
    assert review["metadata"]["original_preserved"] is True
    assert review["metadata"]["activation_included"] is False
    assert review["metadata"]["candidate"]["base_data_loss"] is False
    assert "PRUEBA MEMORIA BASE" not in json.dumps(review)
    operation = await owner.call("doctor.repair.apply", proof(review))
    card = await pending(owner)
    assert card["purpose"] == "doctor.repair.apply"
    assert not destination.exists()
    assert oracle(service.directory) == original
    assert not (await owner.call("maintenance.decide", {
        **decision(card, allow=allow), "digest": "0" * 64,
    }))["accepted"]
    assert not destination.exists()
    assert (await owner.call("maintenance.decide", decision(card, allow=allow)))["accepted"]
    settled = await finished(owner, operation)
    assert oracle(service.directory) == original and not peer.calls
    if allow:
        assert settled["phase"] == "complete" and settled["receipt_durable"], settled
        assert settled["receipt"]["purpose"] == "doctor.repair.apply"
        assert (destination / "manifest.json").is_file()
        verification = await finished(owner, await owner.call("backup.verify", {
            "backup_path": str(destination),
        }))
        assert verification["phase"] == "complete", verification
    else:
        assert settled["phase"] == "denied" and not destination.exists()
