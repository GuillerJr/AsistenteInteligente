"""Inert bytes and file modes on short-lived synthetic workspaces."""
import asyncio
import base64
import hashlib
import json
import os
import stat

import pytest
from test_service_capabilities import (
    capabilities,
    create_session,
    fixture_decision,
    pending,
    settled,
)
from test_workspace_patch import invoke, patch_bundle, sha

from jarvis_core.protocol import RpcError

__all__ = ["capabilities", "patch_bundle"]
NAME = "datos.bin"


def binary(original, data, *, offset=0, remove=0, permissions="0600", path=NAME):
    result = ((original or b"")[:offset] + data + (original or b"")[offset + remove:])
    return {
        "binary": {"path": path, "offset": offset, "remove_bytes": remove,
                   "expected_permissions": permissions if original is not None else None,
                   "base64": base64.b64encode(data).decode("ascii"), "result_sha256": sha(result)},
        "expected_sha256": {path: sha(original) if original is not None else None},
    }


def mode(data, before=0o600):
    old, new = ("100755", "100644") if before & stat.S_IXUSR else ("100644", "100755")
    return {"git_mode": {"path": NAME, "old_mode": old, "new_mode": new,
                         "expected_permissions": f"{before:04o}"},
            "expected_sha256": {NAME: sha(data)}}


@pytest.mark.parametrize("path,offset,insert", [
    (NAME, 31_999, b"XY"),
    ("   ", 0, b"X"),
])
async def test_unreviewable_binary_never_requests_approval(patch_bundle, path, offset, insert):
    root, _, authority, _ = patch_bundle
    original = b"A" * offset
    target = root / path
    target.write_bytes(original)
    target.chmod(0o600)
    args = binary(original, insert, offset=offset, path=path)
    result = await invoke(patch_bundle, args, before=lambda: pytest.fail("Unexpected approval"))
    assert result.error == "invalid_tool_arguments" and not authority.list_pending()
    assert target.read_bytes() == original


async def test_exact_binary_limit_with_spaced_name_still_requires_review(patch_bundle):
    root, *_ = patch_bundle
    target = root / "mi muestra.bin"
    original = b"A" * 31_999
    target.write_bytes(original)
    target.chmod(0o640)
    args = binary(original, b"B", offset=len(original), permissions="0640", path=target.name)
    denied = await invoke(patch_bundle, args, allow=False)
    assert denied.error == "approval_denied" and target.read_bytes() == original
    result = await invoke(patch_bundle, args)
    assert result.verified and target.read_bytes() == original + b"B"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


async def test_create_splice_metadata_and_delete_range_without_disclosing_bytes(patch_bundle):
    root, _, _, catalog = patch_bundle
    original = b"\x00\xff\x80\x01\x00"
    created = await invoke(patch_bundle, binary(None, original))
    path = root / NAME
    assert created.verified and path.read_bytes() == original
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.chmod(0o640)
    read = await catalog.execute("workspace_read", {"path": NAME, "metadata_only": True},
                                 session_id="patch-chat", run_id="metadata")
    assert json.loads(read.output) == {"path": NAME, "permissions": "0640", "git_mode": "100644",
                                       "bytes": len(original), "sha256": sha(original)}
    patch = binary(original, b"\x10\x00\xaa", offset=1, remove=2, permissions="0640")
    result = await invoke(patch_bundle, patch)
    expected = b"\x00\x10\x00\xaa\x01\x00"
    assert result.verified and path.read_bytes() == expected
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    receipt = json.loads(result.output)
    assert not receipt["permits_replay"] and patch["binary"]["base64"] not in result.output
    assert receipt["files"] == [{"source": NAME, "destination": NAME, "bytes": len(expected),
                                 "sha256": sha(expected), "kind": "binary", "permissions": "0640"}]
    emptied = await invoke(patch_bundle, binary(expected, b"", remove=6, permissions="0640"))
    assert emptied.verified and path.read_bytes() == b""
    assert not list(root.glob(".jarvis-tmp-*"))


@pytest.mark.parametrize("permissions", [0o641, 0o650])
async def test_non_owner_execution_blocks_binary_but_does_not_set_git_mode(
        patch_bundle, permissions):
    root, _, _, catalog = patch_bundle
    path, data = root / NAME, b"\x00\xff"
    path.write_bytes(data)
    path.chmod(permissions)
    read = await catalog.execute("workspace_read", {"path": NAME, "metadata_only": True},
                                 session_id="patch-chat", run_id="metadata")
    assert json.loads(read.output)["git_mode"] == "100644"
    blocked = await invoke(patch_bundle, binary(data, b"X", permissions=f"{permissions:04o}"))
    assert not blocked.succeeded and path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == permissions
    result = await invoke(patch_bundle, mode(data, permissions))
    assert result.verified and path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == permissions | stat.S_IXUSR
    receipt = json.loads(result.output)
    assert (receipt["old_mode"], receipt["new_mode"]) == ("100644", "100755")


@pytest.mark.parametrize("before,after", [
    (0o600, 0o700), (0o640, 0o740), (0o644, 0o744), (0o750, 0o640), (0o755, 0o644),
])
async def test_only_execute_bits_change_preserving_bytes_and_inode(patch_bundle, before, after):
    root, _, _, _ = patch_bundle
    path, data = root / NAME, b"\xff\x00JARVIS\x80"
    path.write_bytes(data)
    path.chmod(before)
    inode = path.stat().st_ino
    denied = await invoke(patch_bundle, mode(data, before), allow=False)
    assert denied.error == "approval_denied" and stat.S_IMODE(path.stat().st_mode) == before
    verified = await invoke(patch_bundle, mode(data, before))
    assert verified.verified and verified.succeeded
    assert path.stat().st_ino == inode and path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == after
    receipt = json.loads(verified.output)
    assert receipt["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert receipt["permissions"] == f"{after:04o}" and not receipt["permits_replay"]
    assert not (await invoke(patch_bundle, mode(data, before))).succeeded


@pytest.mark.parametrize("fault", [
    "unreviewed_mode", "unreviewed_bytes", "privileged", "writable", "already_executable",
    "invalid_mode", "symlink", "hardlink", "stale_digest", "stale_permissions", "mixed",
    "bad_padding", "truncated_range", "new_hash", "size", "non_integer", "private", "unsafe_path",
])
async def test_malformed_stale_or_untrusted_changes_leave_original_intact(patch_bundle, fault):
    root, _, _, _ = patch_bundle
    data = b"\xffA"
    path = root / NAME
    path.write_bytes(data)
    path.chmod(0o600)
    args = binary(data, b"X", remove=1)
    before = None
    if fault == "unreviewed_mode":
        args["binary"]["new_mode"] = "100755"
    elif fault == "unreviewed_bytes":
        args = mode(data)
        args["git_mode"]["base64"] = "WA=="
    elif fault == "privileged":
        args = mode(data, 0o4600)
    elif fault == "writable":
        path.chmod(0o620)
        args = mode(data, 0o620)
    elif fault == "already_executable":
        path.chmod(0o700)
        args["binary"]["expected_permissions"] = "0700"
    elif fault == "invalid_mode":
        args = mode(data)
        args["git_mode"]["new_mode"] = "120000"
    elif fault in {"symlink", "hardlink"}:
        source = root / "original"
        path.rename(source)
        if fault == "symlink":
            path.symlink_to(source)
        else:
            os.link(source, path)
        args = mode(data)
    elif fault == "stale_digest":
        args = mode(b"different")
    elif fault == "stale_permissions":
        args = mode(data)
        def before():
            path.chmod(0o640)
    elif fault == "mixed":
        args.update(mode(data))
    elif fault == "bad_padding":
        args["binary"]["base64"] = "WB=="
    elif fault == "truncated_range":
        args["binary"]["remove_bytes"] = 3
    elif fault == "new_hash":
        args["binary"]["result_sha256"] = "a" * 64
    elif fault == "size":
        args = binary(data, b"x" * 32000)
    elif fault == "non_integer":
        args["binary"]["offset"] = True
    elif fault == "private":
        args = binary(None, b"NO", path=".env")
    elif fault == "unsafe_path":
        args = binary(None, b"NO", path="../outside")
    expected_mode = 0o640 if fault == "stale_permissions" else stat.S_IMODE(path.stat().st_mode)
    result = await invoke(patch_bundle, args, before=before)
    assert not result.succeeded and result.effect_status == "known"
    assert path.read_bytes() == data and stat.S_IMODE(path.stat().st_mode) == expected_mode
    assert not (root / ".env").exists() and not (root.parent / "outside").exists()
    assert not list(root.glob(".jarvis-tmp-*"))


async def test_binary_cancellation_after_staging_does_not_publish(patch_bundle, monkeypatch):
    root, _, _, _ = patch_bundle
    cancellation = asyncio.Event()
    original = os.fsync

    def cancel(fd):
        original(fd)
        cancellation.set()

    monkeypatch.setattr(os, "fsync", cancel)
    result = await invoke(patch_bundle, binary(None, b"\xff"), cancellation=cancellation)
    assert not result.succeeded and result.effect_status == "unknown"
    assert result.error == "workspace_cancelled"
    receipt = json.loads(result.output)
    assert not receipt["permits_replay"] and not receipt["completed_files"]
    assert receipt["uncertain_file"] is None
    assert not list(root.iterdir())


async def test_mode_sync_failure_does_not_replay_or_claim_success(patch_bundle, monkeypatch):
    root, _, _, _ = patch_bundle
    path, data = root / NAME, b"\xff"
    path.write_bytes(data)
    path.chmod(0o600)

    def fail(_fd):
        raise OSError("synthetic sync failure")

    monkeypatch.setattr(os, "fsync", fail)
    result = await invoke(patch_bundle, mode(data))
    assert not result.succeeded and result.effect_status == "unknown"
    assert not json.loads(result.output)["permits_replay"]
    assert path.read_bytes() == data and stat.S_IMODE(path.stat().st_mode) == 0o700


async def test_denied_mode_records_a_decision_without_an_execution_receipt(capabilities):
    service, client, peer, _ = capabilities
    ref = await create_session(client)
    path = service._workspace_path / NAME
    data = b"A\x00\xff\x80D"
    path.write_bytes(data)
    path.chmod(0o740)
    inode = path.stat().st_ino
    peer.plans["retirar permiso"] = [("workspace_patch", mode(data, 0o740))]
    run = (await client.call("runs.start", {**ref, "message": "retirar permiso"}))["run_id"]
    ticket = await pending(client, ref, run)
    assert (await fixture_decision(client, ref, ticket, allow=False))["accepted"]
    result = await settled(client, ref, run)
    assert result["status"] == "failed" and result["error"] == "approval_denied"
    assert result["cleanup_confirmed"] and not result["action_receipts"]
    events = (await client.call("events.poll", {**ref, "run_id": run}))["events"]
    [decision] = [e["payload"] for e in events if e["kind"] == "approval.decision_requested"]
    assert not decision["allow"] and decision["approval_id"] == ticket["approval_id"]
    assert decision["digest"] == ticket["digest"] and decision["remember"] == "operation"
    assert path.stat().st_ino == inode and path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == 0o740


async def test_service_requires_separate_one_time_approvals_for_binary_and_mode(capabilities):
    service, client, peer, _ = capabilities
    ref = await create_session(client)
    data = b"\x00\xff\x00"
    path = service._workspace_path / NAME
    peer.plans["dos cambios"] = [("workspace_patch", binary(None, data)),
                                  ("workspace_patch", mode(data))]
    run = (await client.call("runs.start", {**ref, "message": "dos cambios"}))["run_id"]
    first = await pending(client, ref, run)
    assert "binary" in first["arguments"] and not path.exists()
    assert (await fixture_decision(client, ref, first))["accepted"]
    second = await pending(client, ref, run)
    assert "git_mode" in second["arguments"] and second["digest"] != first["digest"]
    assert path.read_bytes() == data and stat.S_IMODE(path.stat().st_mode) == 0o600
    for remember in ("session", "always"):
        with pytest.raises(RpcError, match="aprobación nueva"):
            await client.call("approvals.decide", {
                **ref, "approval_id": second["approval_id"], "digest": second["digest"],
                "remember": remember, "allow": True,
            })
    assert not (await fixture_decision(client, ref, first))["accepted"]
    assert (await fixture_decision(client, ref, second))["accepted"]
    receipts = (await settled(client, ref, run))["action_receipts"]
    assert len(receipts) == 2 and all(r["verified"] for r in receipts)
    assert path.read_bytes() == data and stat.S_IMODE(path.stat().st_mode) == 0o700
