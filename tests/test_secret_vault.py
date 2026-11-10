"""Synthetic credentials exercise encrypted persistence and adapter-only leases."""

import json
import os
import stat
from dataclasses import replace

import pytest

from jarvis_core.private_json import PrivateJsonError, PrivateJsonPendingOwner
from jarvis_core.secret_vault import SecretVault, SecretVaultError

OWNER = "a" * 64
OTHER_OWNER = "b" * 64
BINDING = "c" * 64
PASSPHRASE = "frase sintética de la bóveda de pruebas"
TOKEN = "sintetico-pat-que-nunca-sale-de-la-prueba"
ROTATED = "sintetico-pat-de-reemplazo"
LABEL = "Etiqueta privada del fixture"
GITHUB = "https://api.github.com/repos/fixture/proyecto"
TELEGRAM = "https://api.telegram.org/bot/12345678"


def permitted():
    pass


def put(vault, *, revision=1, value=TOKEN, label=LABEL, adapter="github", destination=GITHUB,
        guard=permitted):
    return vault.put(OWNER, label=label, adapter=adapter, destination=destination,
                     value=value, expected_revision=revision, guard=guard)


def resolve(vault, record, *, owner=OWNER, adapter=None, destination=None, guard=permitted):
    return vault.resolve(owner, secret_id=record["secret_id"], revision=record["revision"],
                         adapter=record["adapter"] if adapter is None else adapter,
                         destination=record["destination"] if destination is None else destination,
                         guard=guard)


def rotate(vault, record, revision, *, value=ROTATED, guard=permitted):
    return vault.rotate(OWNER, secret_id=record["secret_id"], revision=record["revision"],
                        expected_revision=revision, value=value, guard=guard)


def revoke(vault, record, revision):
    return vault.revoke(OWNER, secret_id=record["secret_id"], revision=record["revision"],
                        expected_revision=revision, guard=permitted)


@pytest.fixture
def empty_vault(tmp_path):
    return SecretVault(tmp_path.resolve() / "secrets", BINDING)


@pytest.fixture
def vault(empty_vault):
    empty_vault.create(OWNER, PASSPHRASE, guard=permitted)
    return empty_vault


def test_explicit_creation_restart_and_no_cleartext_on_disk(empty_vault):
    assert empty_vault.snapshot(OWNER) == {"state": "unconfigured", "revision": 0, "secrets": []}
    assert not empty_vault.directory.exists()
    with pytest.raises(SecretVaultError, match="secret_vault_input_invalid"):
        empty_vault.create(OWNER, "a" * 11, guard=permitted)
    assert not empty_vault.directory.exists()
    empty_vault.create(OWNER, PASSPHRASE, guard=permitted)
    record = put(empty_vault)
    path = empty_vault.directory / "vault.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert set(json.loads(path.read_bytes())) == {
        "format", "owner", "revision", "salt", "nonce", "ciphertext",
    }
    for item in path.parent.iterdir():
        raw = item.read_bytes()
        assert all(text.encode() not in raw for text in (TOKEN, LABEL, GITHUB, PASSPHRASE))

    restarted = SecretVault(empty_vault.directory, BINDING)
    assert restarted.snapshot(OWNER) == {"state": "locked", "revision": 2, "secrets": []}
    with pytest.raises(SecretVaultError, match="secret_vault_locked"):
        resolve(restarted, record)
    with pytest.raises(SecretVaultError, match="secret_vault_authentication_failed"):
        restarted.unlock(OWNER, "frase incorrecta del fixture", guard=permitted)
    assert restarted.snapshot(OWNER)["state"] == "locked"
    with pytest.raises(SecretVaultError, match="secret_vault_already_configured"):
        restarted.create(OWNER, PASSPHRASE, guard=permitted)
    assert restarted.unlock(OWNER, PASSPHRASE, guard=permitted)["secrets"] == [record]
    lease = resolve(restarted, record)
    assert lease.value() == TOKEN and TOKEN not in repr(lease)
    assert "value" not in record


def test_owner_adapter_and_destination_are_exact(vault):
    record = put(vault)
    for call in (
        lambda: vault.snapshot(OTHER_OWNER),
        lambda: vault.unlock(OTHER_OWNER, PASSPHRASE, guard=permitted),
        lambda: vault.lock(OTHER_OWNER),
        lambda: resolve(vault, record, owner=OTHER_OWNER),
    ):
        with pytest.raises(SecretVaultError, match="secret_vault_owner_required"):
            call()
    for adapter, destination in (
        ("github", "https://api.github.com/repos/fixture/otro"),
        ("telegram", GITHUB),
        ("telegram", TELEGRAM),
    ):
        with pytest.raises(SecretVaultError, match="secret_vault_destination_invalid"):
            resolve(vault, record, adapter=adapter, destination=destination)
    assert resolve(vault, record).value() == TOKEN


@pytest.mark.parametrize("destination", [
    "http://api.github.com/repos/fixture/proyecto",
    "https://owner:contraseña@api.github.com/repos/fixture/proyecto",
    "https://api.github.com/repos/fixture/proyecto?token=abc",
    "https://api.github.com/repos/fixture/proyecto#review",
    "https://api.github.com:443/repos/fixture/proyecto",
    "https://API.github.com/repos/fixture/proyecto",
    "https://api.github.com/repos/fixture/%2e%2e",
    "https://api.github.com/repos/../fixture/proyecto",
    "https://127.0.0.1/repos/fixture/proyecto",
])
def test_invalid_destination_never_creates_a_reference(vault, destination):
    with pytest.raises(SecretVaultError, match="secret_vault_destination_invalid"):
        put(vault, destination=destination)
    assert vault.snapshot(OWNER)["secrets"] == []


def test_rotation_revocation_lock_and_independent_references(vault):
    github = put(vault)
    telegram = put(vault, revision=2, adapter="telegram", destination=TELEGRAM)
    original = resolve(vault, github)
    independent = resolve(vault, telegram)
    with pytest.raises(SecretVaultError, match="secret_vault_changed"):
        rotate(vault, github, 2)
    with pytest.raises(SecretVaultError, match="secret_vault_reference_invalid"):
        resolve(vault, {**github, "revision": True})
    assert original.value() == TOKEN
    refreshed = rotate(vault, github, 3)
    assert refreshed == {**github, "revision": 4}
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        original.value()
    assert independent.value() == TOKEN
    lease = resolve(vault, refreshed)
    assert lease.value() == ROTATED
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        revoke(vault, github, 4)
    assert revoke(vault, refreshed, 4) == refreshed
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        lease.assert_current()
    replacement = put(vault, revision=5)
    assert replacement["secret_id"] != github["secret_id"]
    assert independent.value() == TOKEN
    assert vault.lock(OWNER) is True
    assert vault.snapshot(OWNER) == {"state": "locked", "revision": 6, "secrets": []}
    vault.unlock(OWNER, PASSPHRASE, guard=permitted)
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        independent.value()
    assert resolve(vault, telegram).value() == TOKEN


def test_copied_envelope_is_bound_to_physical_profile_and_metadata(vault, tmp_path):
    put(vault)
    raw = (vault.directory / "vault.json").read_bytes()
    copy = tmp_path.resolve() / "different"
    copy.mkdir(mode=0o700)
    copied = copy / "vault.json"
    copied.write_bytes(raw)
    copied.chmod(0o600)
    with pytest.raises(SecretVaultError, match="secret_vault_authentication_failed"):
        SecretVault(copy, "d" * 64).unlock(OWNER, PASSPHRASE, guard=permitted)
    envelope = json.loads(raw)
    envelope["owner"], envelope["revision"] = OTHER_OWNER, 3
    copied.write_text(json.dumps(envelope))
    with pytest.raises(SecretVaultError, match="secret_vault_authentication_failed"):
        SecretVault(copy, BINDING).unlock(OTHER_OWNER, PASSPHRASE, guard=permitted)


def test_external_generation_change_locks_instead_of_reusing_older_value(vault):
    record = put(vault)
    lease = resolve(vault, record)
    other_host = SecretVault(vault.directory, BINDING)
    other_host.unlock(OWNER, PASSPHRASE, guard=permitted)
    rotated = rotate(other_host, record, 2)
    with pytest.raises(SecretVaultError, match="secret_vault_changed"):
        lease.value()
    assert vault.snapshot(OWNER) == {"state": "locked", "revision": 3, "secrets": []}
    vault.unlock(OWNER, PASSPHRASE, guard=permitted)
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        lease.value()
    assert resolve(vault, rotated).value() == ROTATED


def test_corrupt_envelope_drops_active_leases(vault):
    lease = resolve(vault, put(vault))
    (vault.directory / "vault.json").write_bytes(b"{")
    with pytest.raises(SecretVaultError, match="secret_vault_corrupt"):
        lease.value()
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        lease.value()


def test_guard_is_rechecked_after_read_and_immediately_before_publication(vault):
    record = put(vault)
    original = resolve(vault, record)
    checks = 0

    def revoked_at_publication():
        nonlocal checks
        checks += 1
        if checks == 3:
            raise SecretVaultError("fixture_authority_revoked")

    with pytest.raises(SecretVaultError, match="fixture_authority_revoked"):
        rotate(vault, record, 2, guard=revoked_at_publication)
    assert checks == 3 and original.value() == TOKEN
    assert not list(vault.directory.glob(".registry-*"))
    checks = 0

    def rotated_during_lease_check():
        nonlocal checks
        checks += 1
        if checks == 2:
            rotate(vault, record, 2)

    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        replace(original, _guard=rotated_during_lease_check).value()


def test_durability_uncertainty_locks_vault_and_does_not_retry(vault, monkeypatch):
    record = put(vault)
    lease = resolve(vault, record)
    original = os.fsync

    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("synthetic fsync failure")
        original(fd)

    with monkeypatch.context() as context:
        context.setattr(os, "fsync", fail_directory)
        with pytest.raises(SecretVaultError, match="secret_vault_publication_unknown") as failure:
            rotate(vault, record, 2)
    assert failure.value.uncertain
    assert vault.snapshot(OWNER) == {"state": "locked", "revision": 3, "secrets": []}
    with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
        lease.value()
    refreshed = vault.unlock(OWNER, PASSPHRASE, guard=permitted)["secrets"][0]
    assert refreshed["revision"] == 3 and resolve(vault, refreshed).value() == ROTATED


def test_uncertain_cleanup_retains_exact_staging_owner_and_never_publishes(vault, monkeypatch):
    record = put(vault)
    lease = resolve(vault, record)
    original = PrivateJsonPendingOwner.cleanup
    pending = []

    def fail(owner):
        pending.append(owner)
        raise PrivateJsonError("fixture_cleanup_failure")

    def deny():
        raise SecretVaultError("fixture_authority_revoked")

    checks = 0

    def reject_after_staging():
        nonlocal checks
        checks += 1
        if checks == 2:
            deny()

    with monkeypatch.context() as context:
        context.setattr(PrivateJsonPendingOwner, "cleanup", fail)
        try:
            with pytest.raises(SecretVaultError, match="secret_vault_publication_unknown") as exc:
                rotate(vault, record, 2, guard=reject_after_staging)
            assert exc.value.uncertain and vault.cleanup_pending and len(pending) == 1
            assert vault.snapshot(OWNER) == {"state": "locked", "revision": 2, "secrets": []}
            assert vault.lock(OWNER) is False
            with pytest.raises(SecretVaultError, match="secret_vault_owner_required"):
                vault.snapshot(OTHER_OWNER)
            with pytest.raises(SecretVaultError, match="secret_vault_owner_required"):
                vault.lock(OTHER_OWNER)
            with pytest.raises(SecretVaultError, match="secret_vault_cleanup_pending"):
                vault.unlock(OWNER, PASSPHRASE, guard=permitted)
            with pytest.raises(SecretVaultError, match="secret_vault_reference_stale"):
                lease.value()
        finally:
            context.setattr(PrivateJsonPendingOwner, "cleanup", original)
            vault.settle_cleanup()
    assert pending[0].closed and not vault.cleanup_pending
    assert not list(vault.directory.glob(".registry-*"))
    assert vault.snapshot(OWNER) == {"state": "locked", "revision": 2, "secrets": []}
    assert vault.unlock(OWNER, PASSPHRASE, guard=permitted)["secrets"] == [record]
    assert resolve(vault, record).value() == TOKEN


def test_uncertain_creation_recovers_only_for_initiator_then_reads_committed_revision(
    empty_vault, monkeypatch,
):
    original = PrivateJsonPendingOwner.cleanup

    def fail(_owner):
        raise PrivateJsonError("fixture_cleanup_failure")

    with monkeypatch.context() as context:
        context.setattr(PrivateJsonPendingOwner, "cleanup", fail)
        try:
            with pytest.raises(SecretVaultError, match="secret_vault_publication_unknown"):
                empty_vault.create(OWNER, PASSPHRASE, guard=permitted)
            assert empty_vault.cleanup_pending
            assert empty_vault.snapshot(OWNER) == {
                "state": "unconfigured", "revision": 0, "secrets": [],
            }
            assert empty_vault.lock(OWNER) is False
            with pytest.raises(SecretVaultError, match="secret_vault_owner_required"):
                empty_vault.snapshot(OTHER_OWNER)
            with pytest.raises(SecretVaultError, match="secret_vault_owner_required"):
                empty_vault.lock(OTHER_OWNER)
            with pytest.raises(SecretVaultError, match="secret_vault_cleanup_pending"):
                empty_vault.create(OWNER, PASSPHRASE, guard=permitted)
        finally:
            context.setattr(PrivateJsonPendingOwner, "cleanup", original)
            empty_vault.settle_cleanup()
    assert not empty_vault.cleanup_pending
    assert empty_vault.snapshot(OWNER) == {"state": "locked", "revision": 1, "secrets": []}
    assert empty_vault.unlock(OWNER, PASSPHRASE, guard=permitted)["secrets"] == []
