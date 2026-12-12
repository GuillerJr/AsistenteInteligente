"""Reviewed retirement of one superseded package in a managed installation.

Never change CURRENT. A detached copy stays visible until removal and its
receipt are durable. Interrupted copies are never candidates for a retry.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from jarvis_core import local_release_update as core
from jarvis_core.recovery import canonical
from jarvis_core.recovery_fs import no_replace

_RECORD = re.compile(r"[a-f0-9]{32}\.json\Z")


@dataclass(frozen=True)
class RetirementReview(core.ReleaseReview):
    protected_previous_key: str
    bindings: tuple = field(repr=False)

    def metadata(self):
        return {**super().metadata(), "protected_previous_key": self.protected_previous_key}


def _read_only(install_root, context, read):
    owner = core.ReleaseOwner()
    try:
        context.begin()
        result = read(core._Dir(install_root, owner, private=True))
        owner.cleanup()
        return result
    except BaseException as error:
        try:
            owner.cleanup()
        except BaseException:
            pass
        raise core._wrap(error, owner) from None


def _state(root, context, limits):
    state = core._installation(root, context, limits)
    if state["pending"] is not None:
        core._fail("release_pending_requires_reconciliation")
    current = state["current"]
    if not current:
        core._fail("release_no_current_version")
    releases = root.child("releases")
    names = core._entries(releases, limits.max_releases)
    interrupted = {key for key in names if core._RETIRING.fullmatch(key)}
    keys = names - interrupted
    if any(not core._KEY.fullmatch(key) for key in keys) or len(
        {key.casefold() for key in keys}
    ) != len(keys):
        core._fail("release_ambiguous_installation")
    previous = current["previous"]
    active = current["release_key"]
    prior = previous["release_key"] if previous else None
    if active not in keys or (previous and (prior not in keys or prior == active)):
        core._fail("release_protected_version_missing")
    reserved = core._reserved_versions(names)
    candidates = {
        k
        for k in keys - {active, prior}
        if previous and reserved is not None and k.casefold() not in reserved
    }
    return state, releases, candidates, len(interrupted)


def _provenance(root, context, profile_identity, candidates):
    # Host leases get a new UUID on restart. Bind the physical profile and
    # the completed installation receipt, never a session UUID or a filename alone.
    receipts = root.child("receipts")
    result, retired = {}, {}
    for name in sorted(core._entries(receipts, 1024)):
        if not _RECORD.fullmatch(name):
            continue
        row, digest = core._control(receipts, name, context, absent=False)
        if (
            row.get("operation_id") == name[:-5]
            and row.get("status") == "completed"
            and row.get("cleanup_pending") is False
            and row.get("error_code") is None
            and row.get("version_key") in candidates
            and core._hash(row.get("manifest_sha256"))
            and core._hash(row.get("review_digest"))
            and core._hash(row.get("current_sha256"))
            and row["profile_pin"]["root_identity"] == profile_identity
        ):
            pair = row["version_key"], row["manifest_sha256"]
            if (
                row.get("kind") == "release.update"
                and row.get("effect_status") == "current_selected"
            ):
                result.setdefault(pair, []).append(digest)
            elif row.get("kind") == "release.retire" and row.get("effect_status") == "retired":
                retired.setdefault(pair, []).append(digest)
    # Once retired, an installation receipt cannot authorize a hand-copied replacement.
    return {
        pair: hashes + retired.get(pair, [])
        for pair, hashes in result.items()
        if len(hashes) == 1 + len(retired.get(pair, []))
    }


def _in_use(directory):
    # A second spelling on a case-insensitive volume can name the same package.
    return any(
        core._identity(ancestor.stat()) == directory.identity
        for path in (__file__, sys.executable)
        if path
        for ancestor in Path(path).resolve().parents
    )


def inspect_retained(install_root, context, *, limits=None):
    """List manifest estimates only. No ticket and no recursive scan of arbitrary paths."""
    limits = limits or core.ReleaseLimits()

    def read(root):
        state, releases, keys, interrupted = _state(root, context, limits)
        current = state["current"]
        profile = current["profile_pin"]["root_identity"]
        known = _provenance(root, context, profile, keys)
        rows = []
        for key, digest in sorted(known):
            item = releases.child(key)
            if _in_use(item):
                continue
            raw, _ = core._read(
                item,
                "release.json",
                limits.max_manifest_bytes,
                lambda: context.checkpoint("release.inspect"),
            )
            if core._sha(raw) != digest:
                continue
            manifest, inventory = core._manifest(raw, limits)
            if manifest["version_key"] != key:
                core._fail("release_artifact_changed")
            rows.append(
                {
                    "version_key": key,
                    "manifest_sha256": digest,
                    "files": len(inventory),
                    "bytes": sum(row[1] for row in inventory),
                }
            )
        return {
            "install_root": str(root.path),
            "current_key": current["release_key"],
            "previous_key": current["previous"]["release_key"] if current["previous"] else None,
            "candidates": rows,
            "interrupted": interrupted,
        }

    return _read_only(install_root, context, read)


def _snapshot(root, context, pin, key, digest, limits, verifier):
    if (
        type(key) is not str
        or not core._KEY.fullmatch(key)
        or not core._hash(digest)
        or "release.retire.apply" not in pin.maintenance_purposes
        or root.identity == pin.root_identity
    ):
        core._fail("release_retirement_invalid")
    state, releases, candidates, _ = _state(root, context, limits)
    current = state["current"]
    if key not in candidates:
        core._fail("release_retirement_protected")
    previous = current["previous"]
    profile = asdict(pin.root_identity)
    known = _provenance(root, context, profile, {key})
    if (key, digest) not in known or current["profile_pin"]["root_identity"] != profile:
        core._fail("release_retirement_provenance_missing")
    for protected in (current, previous):
        directory = releases.child(protected["release_key"])
        raw, manifest, _ = core._artifact(directory, context, limits, pin)
        if (
            manifest["version_key"] != protected["release_key"]
            or core._sha(raw) != protected["manifest_sha256"]
        ):
            core._fail("release_protected_version_changed")
    target = releases.child(key)
    if _in_use(target) or target.identity == pin.root_identity:
        core._fail("release_retirement_protected")
    bindings = {}
    raw, manifest, inventory = core._artifact(
        target, context, limits, pin, retirement_bindings=bindings
    )
    if manifest["version_key"] != key or core._sha(raw) != digest:
        core._fail("release_artifact_changed")
    evidence = core._evidence(verifier, target.path, digest)
    stamps = tuple(sorted(bindings.items()))
    payload = {
        "kind": "release.retire",
        "install_root": str(root.path),
        "install_identity": asdict(root.identity),
        "releases_identity": asdict(releases.identity),
        "installation": state["installation_sha256"],
        "current": state["current_sha256"],
        "version_key": key,
        "manifest_sha256": digest,
        "profile_pin": pin.metadata(),
        "target": asdict(target.identity),
        "bindings": stamps,
        "evidence": core._decode(evidence),
        "updates": known[key, digest],
    }
    review = RetirementReview(
        "release.retire",
        target.path,
        target.identity,
        root.path,
        root.identity,
        digest,
        key,
        state["current_sha256"],
        state["installation_sha256"],
        current["release_key"],
        pin,
        inventory,
        raw,
        evidence,
        core._sha(canonical(payload)),
        previous["release_key"],
        stamps,
    )
    return review, releases, target


def review_retirement(
    install_root,
    context,
    pin,
    *,
    version_key,
    manifest_sha256,
    limits=None,
    authenticity_verifier=None,
):
    return _read_only(
        install_root,
        context,
        lambda root: _snapshot(
            root,
            context,
            pin,
            version_key,
            manifest_sha256,
            limits or core.ReleaseLimits(),
            authenticity_verifier,
        )[0],
    )


def _unchanged(root, context, review):
    if (
        core._control(root, "CURRENT", context)[1] != review.expected_current_sha256
        or core._control(root, "installation.json", context)[1]
        != review.expected_installation_sha256
        or core._control(root, "PENDING", context)[0] is not None
    ):
        core._fail("release_current_changed")


def _remove_contents(directory, bindings, context, prefix=""):
    # Only the reviewed entries can be removed. Keep release.json to the end.
    names = {
        p[len(prefix) :] for p in bindings if p.startswith(prefix) and "/" not in p[len(prefix) :]
    }
    context.checkpoint("release.retire_directory", True)
    if core._entries(directory, len(names)) != names:
        core._fail("release_retirement_entry_changed")
    os.fchmod(directory.fd, 0o700)
    for name in sorted(names, key=lambda n: (n == "release.json", n)):
        relative = prefix + name
        context.checkpoint("release.retire_entry", True)
        directory.check()
        info = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
        if bindings.get(relative) != core._metadata(info):
            core._fail("release_retirement_entry_changed")
        if stat.S_ISDIR(info.st_mode):
            child = directory.child(name)
            if core._metadata(os.fstat(child.fd)) != bindings[relative]:
                core._fail("release_retirement_entry_changed")
            _remove_contents(child, bindings, context, relative + "/")
            context.checkpoint("release.retire_directory", True)
            child.check()
            os.rmdir(name, dir_fd=directory.fd)
            child.handle.close()
        else:
            os.unlink(name, dir_fd=directory.fd)
    os.fsync(directory.fd)


def apply_retirement(review, context, *, limits=None, authenticity_verifier=None, fault=None):
    """Revalidate under INSTALL.lock. Never resume a detached operation implicitly."""
    if type(review) is not RetirementReview or review.kind != "release.retire":
        core._fail("release_retirement_invalid")
    limits = limits or core.ReleaseLimits()
    owner = core.ReleaseOwner()

    def receipt(status, effect, code=None):
        return core.ReleaseReceipt(
            context.operation_id,
            review.kind,
            status,
            effect,
            review.digest,
            review.version_key,
            review.manifest_sha256,
            review.previous_key,
            review.expected_current_sha256,
            review.profile_pin.metadata(),
            code,
            status == "uncertain" or (not owner.closed and status == "failed"),
        )

    try:
        context.begin()
        root = core._Dir(review.install_root, owner, private=True)
        if root.identity != review.install_identity or not core._UUID.fullmatch(
            context.operation_id
        ):
            core._fail("release_install_root_changed")
        lock = core._lock(root, owner, create=False)
        if fault:
            fault("before_retire")
        fresh, releases, target = _snapshot(
            root,
            context,
            review.profile_pin,
            review.version_key,
            review.manifest_sha256,
            limits,
            authenticity_verifier,
        )
        if fresh != review:
            core._fail("release_retirement_changed")
        receipts = root.child("receipts")
        record = context.operation_id + ".json"
        if record in core._entries(receipts, 1024):
            core._fail("release_receipt_exists")
        detached = ".retiring-" + context.operation_id + "." + review.version_key
        context.checkpoint("release.retire_publish", True)
        _unchanged(root, context, review)
        core._check_lock(root, lock)
        target.check()
        owner.publication_attempted = True
        no_replace(releases, review.version_key, detached)
        os.fsync(releases.fd)
        if fault:
            fault("after_retire")
        staged = releases.child(detached)
        if staged.identity != review.artifact_identity:
            core._fail("release_artifact_changed")
        bindings = {}
        core._artifact(staged, context, limits, review.profile_pin, retirement_bindings=bindings)
        if bindings != dict(review.bindings):
            core._fail("release_retirement_changed")
        _unchanged(root, context, review)
        core._check_lock(root, lock)
        _remove_contents(staged, bindings, context)
        _unchanged(root, context, review)
        detail = receipt("completed", "retired")
        core._write(receipts, record, canonical(asdict(detail)), owner, context)
        owner.keep.add((receipts.path, record))
        os.fsync(receipts.fd)
        context.checkpoint("release.retire_finish", True)
        staged.check()
        os.rmdir(detached, dir_fd=releases.fd)
        os.fsync(releases.fd)
        owner.cleanup()
        return detail
    except BaseException as error:
        try:
            owner.cleanup()
        except BaseException:
            pass
        code = core._public_code(error)
        if owner.publication_attempted:
            detail = receipt("uncertain", "publication_unknown", code)
        else:
            detail = receipt("failed", "no_current_change", code)
        raise core._wrap(error, owner, detail) from None
