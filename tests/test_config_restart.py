"""A-05: signed IPC on a disposable profile, then a fresh service process."""

import asyncio
import errno
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from test_product_service import initialize, new_session
from test_product_service import product_connection as product_connection
from test_secret_management import GH_TARGET, GH_VALUE, PASS, open_vault, save, state
from test_service_crash_recovery import ready
from test_setup_assistant import admit, approve_workspace, folder, proof, workspace_result

from jarvis_core.protocol import LocalRpcClient, RpcError


@asynccontextmanager
async def restarted_service(profile, original, owner_key):
    # Use the CLI and the original device/inode, with no provider or personal HOME.
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-m", "jarvis_core.service", "--state", str(profile),
        "--codex", "/bin/false", "--expected-profile-device", str(original.st_dev),
        "--expected-profile-inode", str(original.st_ino),
        env={"PATH": "/usr/bin:/bin", "HOME": str(profile.parent),
             "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
             "JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY": owner_key},
    )
    try:
        client = await ready(profile, child)
        try:
            assert (await client.call("gateway.service_restart.identity"))["pid"] == child.pid
            yield client
        finally:
            await client.aclose()
    finally:
        if child.returncode is None:
            child.terminate()
        assert await asyncio.wait_for(child.wait(), 8) == 0


async def check_default(owner, observer, path):
    expected = {"path": str(path), "available": True, "private_default": False, "error": None}
    assert (await observer.call("workspace.get"))["workspace"] == expected
    # Only the primary owner inherits the profile default when creating chats.
    chat = await new_session(owner)
    assert (await owner.call("workspace.get", chat))["workspace"] == expected


async def test_signed_workspace_reload_and_recovery_with_separate_vault(
    product_connection, monkeypatch,
):
    service, owner, peer, root, identity, clients = product_connection
    profile = service.directory
    original = profile.stat()
    config = service.config.path
    vault = profile / ".jarvis-vault/vault.json"
    selected, candidate = folder(root, "selección"), folder(root, "segunda")
    other = await admit(owner, service, clients, scope="owner")
    assert other.identity.client_id != identity.client_id
    await initialize(owner)
    assert (await other.call("workspace.get"))["workspace"]["private_default"]

    await open_vault(owner)
    record = await save(owner, "github", GH_TARGET, GH_VALUE)
    encrypted = vault.read_bytes()
    with pytest.raises(RpcError):
        await state(other)
    review = await owner.call("setup.workspace.review", {"path": str(selected)})
    applied = await approve_workspace(owner, review)
    assert applied["status"] == "applied"
    await check_default(owner, other, selected)
    initial = config.read_bytes()
    with pytest.raises(RpcError) as invalid:
        await owner.call("setup.workspace.review", {"path": str(profile)})
    assert invalid.value.code == -32602
    assert config.read_bytes() == initial and vault.read_bytes() == encrypted

    # Creating a chat invalidates the host grant before file revision checks.
    superseded = await owner.call("setup.workspace.review", {"path": str(candidate)})
    session = await new_session(owner)
    assert service.profile_lease.scope.generation > superseded["generation"]
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await owner.call("setup.workspace.decide", {**proof(superseded), "allow": True})
    invalidated = await workspace_result(owner, superseded)
    assert invalidated["status"] == "failed" and invalidated["workspace"] is None
    assert config.read_bytes() == initial and vault.read_bytes() == encrypted

    # Now change only the document, keeping the host generation fixed.
    stale = await owner.call("setup.workspace.review", {"path": str(candidate)})
    service.config.bind(session["session_id"], "e" * 64)
    assert service.profile_lease.scope.generation == stale["generation"]
    saved = config.read_bytes()
    assert saved != initial and json.loads(saved)["workspace"] == str(selected)
    changed = await approve_workspace(owner, stale)
    assert changed == {**proof(stale), "status": "failed", "workspace": None,
                       "error_code": "setup_workspace_changed"}
    assert config.read_bytes() == saved and vault.read_bytes() == encrypted

    pending = await owner.call("setup.workspace.review", {"path": str(candidate)})
    replace = os.replace
    attempts = []

    def reject_publication(src, dst, **kwargs):
        if (dst == config.name and kwargs.get("dst_dir_fd") is not None
                and os.path.samestat(original, os.fstat(kwargs["dst_dir_fd"]))):
            attempts.append(src)
            raise OSError(errno.ENOSPC, "synthetic publication failure")
        return replace(src, dst, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", reject_publication)
        failed = await approve_workspace(owner, pending)
    assert len(attempts) == 1
    assert failed == {**proof(pending), "status": "failed", "workspace": None,
                      "error_code": "setup_workspace_unavailable"}
    assert config.read_bytes() == saved and not list(profile.glob(".configuration-*"))
    await check_default(owner, other, selected)
    assert (await state(owner))["secrets"] == [record]
    assert not peer.calls
    await other.aclose()
    await owner.aclose()
    await service.aclose()

    async with restarted_service(profile, original, identity.public_key) as restored:
        async with LocalRpcClient(profile, identity=other.identity) as observer:
            assert os.path.samestat(original, profile.stat())
            assert config.read_bytes() == saved and vault.read_bytes() == encrypted
            assert await state(restored) == {"state": "locked", "revision": 2, "secrets": []}
            await initialize(restored)
            await check_default(restored, observer, selected)
            with pytest.raises(RpcError, match="setup_workspace_review_stale"):
                await restored.call("setup.workspace.decide", {**proof(pending), "allow": True})
            assert (await open_vault(restored, create=False))["secrets"] == [record]
            with pytest.raises(RpcError):
                await state(observer)
            retry = await restored.call("setup.workspace.review", {"path": str(candidate)})
            assert retry["review_id"] != pending["review_id"]
            recovered = await approve_workspace(restored, retry)
            assert recovered["status"] == "applied"
            await check_default(restored, observer, candidate)

    assert json.loads(config.read_bytes())["workspace"] == str(candidate)
    assert vault.read_bytes() == encrypted
    receipts = json.dumps([
        review, applied, superseded, invalidated, stale, changed, pending, failed, retry, recovered,
    ], ensure_ascii=False).encode()
    for raw in (saved, config.read_bytes(), receipts, encrypted):
        assert PASS.encode() not in raw and GH_VALUE.encode() not in raw
        assert GH_TARGET.encode() not in raw


@pytest.mark.parametrize("fault", ["lost_ack", "lock_close", "activation", "later_writer"])
async def test_unconfirmed_workspace_stops_both_clients_until_disk_is_reloaded(
    product_connection, monkeypatch, fault,
):
    service, owner, peer, root, identity, clients = product_connection
    profile, config = service.directory, service.config.path
    original = profile.stat()
    other = await admit(owner, service, clients, scope="owner")
    first, proposed = folder(root, "inicio"), folder(root, "cambio")
    initial = await owner.call("setup.workspace.review", {"path": str(first)})
    assert (await approve_workspace(owner, initial))["status"] == "applied"
    assert (await other.call("workspace.get"))["workspace"]["path"] == str(first)
    sessions = service.store.list_sessions()
    lock = (profile / "configuration.lock").stat()
    replace, close = os.replace, os.close
    attempts = []
    review = await owner.call("setup.workspace.review", {"path": str(proposed)})

    def publish(src, dst, **kwargs):
        replace(src, dst, **kwargs)
        if dst != config.name or not os.path.samestat(original, os.fstat(kwargs["dst_dir_fd"])):
            return
        attempts.append(src)
        if fault == "lost_ack":
            raise OSError(errno.EIO, "synthetic missing reply")
        if fault == "later_writer":
            # A valid later edit wins. Jarvis must neither activate its own stale
            # proposal nor overwrite the later selection with a rollback.
            latest = folder(root, "posterior")
            raw = json.loads(config.read_bytes())
            raw["workspace"] = str(latest)
            raw["workspace_identity"] = [latest.stat().st_dev, latest.stat().st_ino]
            config.write_text(json.dumps(raw))

    def close_with_error(fd):
        is_lock = os.path.samestat(lock, os.fstat(fd))
        close(fd)
        if attempts and is_lock:
            raise OSError(errno.EIO, "synthetic delayed write error")

    def fail_activation():
        raise RuntimeError("synthetic activation failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", publish)
        if fault == "lock_close":
            patch.setattr(os, "close", close_with_error)
        if fault == "activation":
            patch.setattr(service, "_configure_tools", fail_activation)
        receipt = await approve_workspace(owner, review)

    assert len(attempts) == 1
    assert receipt == {**proof(review), "status": "unknown", "workspace": None,
                       "error_code": "setup_workspace_outcome_unknown"}
    committed, file_id = config.read_bytes(), config.stat()
    expected = root / "posterior" if fault == "later_writer" else proposed
    assert json.loads(committed)["workspace"] == str(expected)
    for client in (other, owner):
        assert not (await client.call("service.status"))["ready"]
        for method, params in (("workspace.get", {}), ("workspace.set", {"path": str(first)}),
                               ("sessions.create", {"title": "No debe crearse"})):
            with pytest.raises(RpcError, match="profile_maintenance_busy"):
                await client.call(method, params)
    assert await workspace_result(owner, review) == receipt
    with pytest.raises(RpcError, match="setup_workspace_review_stale"):
        await other.call("setup.workspace.result", proof(review))
    assert service.store.list_sessions() == sessions
    assert not peer.calls
    await other.aclose()
    await owner.aclose()
    await service.aclose()

    async with restarted_service(profile, original, identity.public_key) as restored:
        async with LocalRpcClient(profile, identity=other.identity) as observer:
            await initialize(restored)
            await check_default(restored, observer, expected)
            with pytest.raises(RpcError, match="setup_workspace_review_stale"):
                await restored.call("setup.workspace.decide", {**proof(review), "allow": True})
    assert os.path.samestat(file_id, config.stat()) and config.read_bytes() == committed
    assert not list(profile.glob(".configuration-*"))
