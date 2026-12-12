"""Retire only a reviewed synthetic installation copy. Never run any payload."""

import fcntl
import hashlib
import json
import shutil
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

import pytest
from test_local_release_update import (
    artifact,
    context,
    install,
    manifest,
    profile_pin,
    write_manifest,
)

from jarvis_core import local_release_retirement as retirement
from jarvis_core import local_release_update as release
from jarvis_core import maintenance_journal
from jarvis_core.local_release_launch import resolve_launch
from jarvis_core.local_release_retirement import (
    RetirementReview,
    apply_retirement,
    inspect_retained,
    review_retirement,
)
from jarvis_core.recovery import canonical

_PURPOSE = "release.retire.apply"


def _pin():
    return replace(profile_pin(), maintenance_purposes=(_PURPOSE,))


def _inventory(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _selector(target, key="v1"):
    data = (target / "releases" / key / "release.json").read_bytes()
    return {"version_key": key, "manifest_sha256": hashlib.sha256(data).hexdigest()}


def _review(target, **options):
    return review_retirement(target, context(), _pin(), **_selector(target), **options)


def _install_three(tmp_path, *, incompatible=None):
    target = tmp_path / "dedicated-install"
    target.mkdir(mode=0o700)
    for key in ("v1", "v2", "v3"):
        source = artifact(tmp_path / key, key)
        if key == incompatible:
            # Model a prior release with a valid journal, predating the new receipt.
            data = manifest(source)
            data["maintenance_purposes"].remove(_PURPOSE)
            module = "python/jarvis_core/maintenance_journal.py"
            declaration = ("_PURPOSES = " + repr(data["maintenance_purposes"]) + "\n").encode()
            (source / module).write_bytes(declaration)
            row = next(item for item in data["files"] if item["path"] == module)
            row.update(size=len(declaration), sha256=hashlib.sha256(declaration).hexdigest())
            write_manifest(source, data)
        install(source, target)
    return target


@pytest.fixture
def ring(tmp_path):
    return _install_three(tmp_path)


def test_review_and_retirement_only_remove_installed_unprotected_copy_then_rollback(ring, tmp_path):
    installed = ring / "releases"
    before = _inventory(ring)
    sources = [_inventory(tmp_path / key) for key in ("v1", "v2", "v3")]
    files = manifest(installed / "v1")["files"]
    candidate = {**_selector(ring), "files": len(files), "bytes": sum(f["size"] for f in files)}
    assert inspect_retained(ring, context()) == {
        "install_root": str(ring), "current_key": "v3", "previous_key": "v2",
        "candidates": [candidate], "interrupted": 0,
    }
    review = _review(ring)
    assert isinstance(review, RetirementReview) and isinstance(review, release.ReleaseReview)
    assert review.kind == "release.retire" and review.version_key == "v1"
    assert review.artifact_root == installed / "v1"
    assert review.previous_key == "v3" and review.protected_previous_key == "v2"
    assert review.manifest_sha256 == candidate["manifest_sha256"]
    assert review.profile_pin == _pin()
    assert _inventory(ring) == before

    receipt = apply_retirement(review, context())
    assert receipt.kind == "release.retire" and receipt.effect_status == "retired"
    assert receipt.status == "completed" and receipt.review_digest == review.digest
    assert receipt.version_key == "v1" and receipt.manifest_sha256 == review.manifest_sha256
    assert receipt.previous_key == "v3" and receipt.current_sha256 == review.expected_current_sha256
    assert not receipt.launch_performed and not receipt.profile_data_modified
    assert not receipt.automatic_replay and not receipt.cleanup_pending
    record = ring / "receipts" / (receipt.operation_id + ".json")
    assert record.read_bytes() == canonical(asdict(receipt))
    assert {path.name for path in installed.iterdir()} == {"v2", "v3"}
    assert not (ring / "PENDING").exists()
    expected = {path: data for path, data in before.items() if path.parts[:2] != ("releases", "v1")}
    expected[record.relative_to(ring)] = record.read_bytes()
    assert _inventory(ring) == expected
    assert sources == [_inventory(tmp_path / key) for key in ("v1", "v2", "v3")]
    assert inspect_retained(ring, context())["candidates"] == []
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert _inventory(ring) == expected

    back = release.review_rollback(ring, context(), _pin())
    assert back.version_key == "v2"
    receipt = release.apply_release(back, context())
    assert receipt.version_key == "v2" and receipt.previous_key == "v3"
    assert inspect_retained(ring, context())["candidates"] == []


def test_only_current_and_previous_are_never_candidates(tmp_path):
    target = tmp_path / "installation"
    target.mkdir(mode=0o700)
    install(artifact(tmp_path / "first"), target)
    state = inspect_retained(target, context())
    assert state["current_key"] == "v1" and state["previous_key"] is None
    assert state["candidates"] == []
    install(artifact(tmp_path / "second", "v2"), target)
    assert inspect_retained(target, context())["candidates"] == []
    before = _inventory(target)
    for key in ("v1", "v2"):
        with pytest.raises(release.ReleaseError):
            review_retirement(target, context(), _pin(), **_selector(target, key))
    assert _inventory(target) == before


def test_review_binds_target_manifest_pin_limits_and_platform_evidence(ring):
    before = _inventory(ring)
    for key in ("v2", "v3"):
        with pytest.raises(release.ReleaseError):
            review_retirement(ring, context(), _pin(), **_selector(ring, key))
    for key, digest in [
        ("../v1", _selector(ring)["manifest_sha256"]),
        ("v1", "a" * 64),
        ("v1", "not-a-hash"),
    ]:
        with pytest.raises(release.ReleaseError):
            review_retirement(ring, context(), _pin(), version_key=key, manifest_sha256=digest)
    with pytest.raises(release.ReleaseError):
        review_retirement(ring, context(), profile_pin(), **_selector(ring))
    with pytest.raises(release.ReleaseError):
        _review(ring, limits=release.ReleaseLimits(max_total_bytes=8))
    review = _review(ring, authenticity_verifier=lambda *_: {"native_signature": "ad_hoc_valid"})
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert _inventory(ring) == before


@pytest.mark.parametrize("key", ["v2", "v3"])
def test_protected_versions_must_understand_the_retirement_receipt(tmp_path, key):
    target = _install_three(tmp_path, incompatible=key)
    before = _inventory(target)
    with pytest.raises(release.ReleaseError):
        _review(target)
    assert _inventory(target) == before


def test_installation_lock_and_pending_publication_block_retirement(ring):
    review = _review(ring)
    before = _inventory(ring)
    with (ring / "INSTALL.lock").open("r+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(release.ReleaseError, match="release_installation_busy"):
            apply_retirement(review, context())
    assert _inventory(ring) == before
    pending = ring / "PENDING"
    pending.write_bytes(canonical({"operation_id": uuid4().hex, "target_key": "v4"}))
    pending.chmod(0o600)
    before = _inventory(ring)
    with pytest.raises(release.ReleaseError):
        _review(ring)
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert _inventory(ring) == before


@pytest.mark.parametrize("fault", ["cancel", "current", "replacement", "extra", "tamper"])
def test_retirement_rechecks_permission_selection_and_identity_before_rename(ring, tmp_path, fault):
    review = _review(ring)
    ctx = context()
    captured = []
    candidate = ring / "releases/v1"

    def change(stage):
        if stage != "before_retire":
            return
        if fault == "cancel":
            ctx.cancellation.set()
        elif fault == "current":
            current = ring / "CURRENT"
            row = json.loads(current.read_bytes())
            current.write_bytes(canonical({**row, "revision": uuid4().hex}))
        elif fault == "replacement":
            saved = tmp_path / "original-install-copy"
            # Moving to a different parent on macOS requires updating "..".
            candidate.chmod(0o700)
            candidate.rename(saved)
            saved.chmod(0o500)
            shutil.copytree(saved, candidate)
        elif fault == "extra":
            candidate.chmod(0o700)
            (candidate / "foreign.txt").write_text("CONSERVAR")
            candidate.chmod(0o500)
        else:
            service = candidate / "python/jarvis_core/service.py"
            service.chmod(0o600)
            service.write_bytes(b"CHANGED")
            service.chmod(0o400)
        captured.append(_inventory(tmp_path))

    with pytest.raises(release.ReleaseError) as caught:
        apply_retirement(review, ctx, fault=change)
    assert captured == [_inventory(tmp_path)]
    assert candidate.is_dir() and not (ring / "PENDING").exists()
    assert not list((ring / "releases").glob(".retiring-*"))
    if fault == "cancel":
        assert caught.value.code == "recovery_cancelled"


@pytest.mark.parametrize("change", ["absent", "different_kind", "different_digest"])
def test_retirement_requires_its_own_completed_update_receipt_at_review_and_apply(ring, change):
    review = _review(ring)
    receipt = next(path for path in (ring / "receipts").iterdir()
                   if json.loads(path.read_bytes())["version_key"] == "v1")
    if change == "absent":
        receipt.rename(ring.parent / "detached-receipt")
    else:
        row = json.loads(receipt.read_bytes())
        if change == "different_kind":
            row["kind"] = "release.rollback"
        else:
            row["manifest_sha256"] = "e" * 64
        receipt.write_bytes(canonical(row))
    before = _inventory(ring)
    with pytest.raises(release.ReleaseError):
        _review(ring)
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert _inventory(ring) == before


def test_substituted_symlink_to_source_never_becomes_a_deletion_target(ring, tmp_path):
    review = _review(ring)
    installed = ring / "releases/v1"
    installed.chmod(0o700)
    installed.rename(tmp_path / "original-install-copy")
    installed.symlink_to(tmp_path / "v1", target_is_directory=True)
    before = _inventory(tmp_path)
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert installed.is_symlink()
    assert _inventory(tmp_path) == before


def test_lost_retirement_ack_leaves_interruption_visible_without_automatic_retry(ring):
    review = _review(ring)
    before = (ring / "CURRENT").read_bytes()
    payloads = _inventory(ring / "releases/v1")
    receipts = _inventory(ring / "receipts")

    def fail(stage):
        if stage == "after_retire":
            raise OSError("synthetic lost ACK")

    with pytest.raises(release.ReleaseError) as caught:
        apply_retirement(review, context(), fault=fail)
    error = caught.value
    try:
        assert error.receipt.status == "uncertain" and not error.receipt.automatic_replay
        assert error.receipt.review_digest == review.digest
    finally:
        if error.owner is not None:
            error.owner.cleanup()
    assert (ring / "CURRENT").read_bytes() == before
    assert not (ring / "PENDING").exists() and not (ring / "releases/v1").exists()
    interrupted, = (ring / "releases").glob(".retiring-*")
    assert _inventory(interrupted) == payloads
    assert _inventory(ring / "receipts") == receipts
    state = inspect_retained(ring, context())
    assert state["interrupted"] == 1 and state["candidates"] == []
    after = _inventory(ring)
    with pytest.raises(release.ReleaseError):
        apply_retirement(review, context())
    assert _inventory(ring) == after


def test_cancel_after_first_unlink_keeps_marker_and_allows_rollback(ring):
    # Cancel midway through the detached inventory. The launch selector and the
    # immediately previous package must remain usable even after a partial removal.
    review = _review(ring)
    releases = ring / "releases"
    before = _inventory(releases / "v1")
    unchanged = _inventory(releases / "v3")
    ctx = context()

    def cancel(stage, write):
        if write and stage == "release.retire_entry":
            isolated = releases / (".retiring-" + ctx.operation_id + ".v1")
            if len(_inventory(isolated)) < len(before):
                ctx.cancellation.set()

    ctx = replace(ctx, check_current=cancel)
    with pytest.raises(release.ReleaseError, match="recovery_cancelled") as caught:
        apply_retirement(review, ctx)
    assert caught.value.receipt.effect_status == "publication_unknown"
    isolated = releases / (".retiring-" + ctx.operation_id + ".v1")
    assert (isolated / "release.json").read_bytes() == review.manifest_bytes
    assert 0 < len(_inventory(isolated)) < len(before)
    assert inspect_retained(ring, context())["interrupted"] == 1
    assert _inventory(releases / "v3") == unchanged
    assert resolve_launch(ring, context(), _pin()).version_key == "v3"
    back = release.review_rollback(ring, context(), _pin())
    assert release.apply_release(back, context()).version_key == "v2"


def test_retirement_checks_lock_after_authorization_and_refuses_cross_use(ring):
    review = _review(ring)
    with pytest.raises(release.ReleaseError):
        release.apply_release(review, context())

    def exchange(stage, write):
        if stage == "release.retire_publish" and write:
            (ring / "INSTALL.lock").rename(ring.parent / "held.lock")
            (ring / "INSTALL.lock").touch(mode=0o600)

    with pytest.raises(release.ReleaseError, match="release_lock_changed"):
        apply_retirement(review, context(exchange))
    assert (ring / "releases/v1/release.json").read_bytes() == review.manifest_bytes


def test_old_version_can_be_discarded_and_installation_budget_reused(tmp_path):
    ring = _install_three(tmp_path, incompatible="v1")
    limits = release.ReleaseLimits(max_releases=3)
    source = artifact(tmp_path / "next", "v4")
    review = release.review_release(source, ring, context(), _pin(), limits=limits)
    with pytest.raises(release.ReleaseError, match="release_versions_limit"):
        release.apply_release(review, context(), limits=limits)
    apply_retirement(_review(ring, limits=limits), context(), limits=limits)
    fresh = release.review_release(source, ring, context(), _pin(), limits=limits)
    assert release.apply_release(fresh, context(), limits=limits).version_key == "v4"
    assert inspect_retained(ring, context())["previous_key"] == "v3"


def test_successful_retirement_consumes_installation_receipt(ring, tmp_path):
    apply_retirement(_review(ring), context())
    shutil.copytree(tmp_path / "v1", ring / "releases/v1")
    assert inspect_retained(ring, context())["candidates"] == []
    with pytest.raises(release.ReleaseError, match="release_retirement_provenance_missing"):
        _review(ring)


def test_interruption_reserves_key_even_after_manual_replacement(ring, tmp_path):
    def stop(stage):
        if stage == "after_retire":
            raise OSError("simulated interruption")

    with pytest.raises(release.ReleaseError):
        apply_retirement(_review(ring), context(), fault=stop)
    with pytest.raises(release.ReleaseError, match="release_retirement_unresolved"):
        release.review_release(tmp_path / "v1", ring, context(), _pin())
    alternate = artifact(tmp_path / "case", "V1")
    with pytest.raises(release.ReleaseError, match="release_retirement_unresolved"):
        release.review_release(alternate, ring, context(), _pin())
    shutil.copytree(tmp_path / "v1", ring / "releases/v1")
    assert not inspect_retained(ring, context())["candidates"]
    with pytest.raises(release.ReleaseError, match="release_retirement_protected"):
        _review(ring)
    # Another version remains independent of the unresolved copy.
    latest = artifact(tmp_path / "four", "v4")
    fresh = release.review_release(latest, ring, context(), _pin())
    assert release.apply_release(fresh, context()).version_key == "v4"
    assert [c["version_key"] for c in inspect_retained(ring, context())["candidates"]] == ["v2"]


def test_unkeyed_interruption_blocks_new_effects_but_not_rollback(ring):
    (ring / "releases" / (".retiring-" + uuid4().hex)).mkdir(mode=0o700)
    assert not inspect_retained(ring, context())["candidates"]
    with pytest.raises(release.ReleaseError):
        _review(ring)
    rollback = release.review_rollback(ring, context(), _pin())
    assert release.apply_release(rollback, context()).version_key == "v2"


def test_running_package_is_protected_even_if_it_is_not_current(ring, tmp_path, monkeypatch):
    plan = _review(ring)
    alias = tmp_path / "alias"
    alias.symlink_to(ring / "releases/v1", target_is_directory=True)
    monkeypatch.setattr(retirement, "__file__", str(alias / "python/jarvis_core/service.py"))
    assert not inspect_retained(ring, context())["candidates"]
    with pytest.raises(release.ReleaseError, match="release_retirement_protected"):
        apply_retirement(plan, context())


def test_packaged_reader_declares_all_real_journal_purposes():
    source = Path(maintenance_journal.__file__).read_bytes()
    declared = release.source_maintenance_purposes(source)
    assert declared == tuple(sorted(maintenance_journal.DURABLE_MAINTENANCE_PURPOSES))
    assert {"telegram.restore.reconcile", _PURPOSE} <= set(declared)


def test_new_lease_same_physical_profile_can_retire_but_foreign_profile_cannot(ring):
    ctx = replace(context(), profile_id="new-lease")
    renewed = replace(_pin(), profile_id=ctx.profile_id)
    foreign = replace(renewed, root_identity=release.FileIdentity(10, 21))
    with pytest.raises(release.ReleaseError, match="release_retirement_provenance_missing"):
        review_retirement(ring, ctx, foreign, **_selector(ring))
    plan = review_retirement(ring, replace(ctx), renewed, **_selector(ring))
    assert apply_retirement(plan, replace(ctx)).effect_status == "retired"


def test_many_files_in_one_directory_do_not_leave_a_descriptor_per_path(tmp_path, monkeypatch):
    source = artifact(tmp_path / "source")
    data = manifest(source)
    for index in range(80):
        relative = f"python/jarvis_core/data{index:02}.txt"
        (source / relative).write_bytes(b"x")
        data["files"].append({
            "path": relative, "size": 1, "sha256": hashlib.sha256(b"x").hexdigest(),
            "executable": False,
        })
    data["files"].sort(key=lambda item: item["path"])
    write_manifest(source, data)
    root = tmp_path / "installation"
    root.mkdir(mode=0o700)
    original = release.ReleaseOwner.add
    peaks = []

    def track(owner, fd):
        handle = original(owner, fd)
        peaks.append(sum(h.fd >= 0 for h in owner.handles))
        return handle

    monkeypatch.setattr(release.ReleaseOwner, "add", track)
    assert install(source, root).status == "completed"
    assert max(peaks) < 2 * len(root.parts) + 40
