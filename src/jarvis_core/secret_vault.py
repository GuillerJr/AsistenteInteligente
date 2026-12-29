"""Encrypted per-profile credentials and exact, adapter-only references."""

from __future__ import annotations

import base64
import json
import re
import secrets
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from jarvis_core.private_json import (
    PrivateJsonDocument,
    PrivateJsonError,
    PrivateJsonPendingOwner,
)
from jarvis_core.profiles import ProfileError, agent_identity
from jarvis_core.state import StateError
from jarvis_core.web import WebError, parse_url

_FORMAT = "jarvis.secret-vault.v1"
_EMPTY = {"format": _FORMAT, "owner": None, "revision": 0, "salt": None,
          "nonce": None, "ciphertext": None}
_MAX_REVISION = 2**53 - 1
_MAX_ENTRIES = 32
_MAX_PLAINTEXT = 256 * 1024
_MAX_ENVELOPE = 512 * 1024
_OWNER = re.compile(r"[a-f0-9]{64}\Z")
_ID = re.compile(r"[a-f0-9]{32}\Z")
_ADAPTER = re.compile(r"[a-z][a-z0-9_]{0,23}\Z")
_PATH = re.compile(r"/(?:[a-zA-Z0-9._~-]+/)*[a-zA-Z0-9._~-]*\Z")
_ENTRY_FIELDS = {"secret_id", "revision", "label", "adapter", "destination", "value"}


class SecretVaultError(ValueError):
    def __init__(self, code: str, *, uncertain: bool = False):
        super().__init__(code)
        self.code, self.uncertain = code, uncertain


def _canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _identity(value, pattern) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _revision(value) -> bool:
    return type(value) is int and 1 <= value <= _MAX_REVISION


def _text(value, *, minimum=1, maximum):
    try:
        if (type(value) is str and minimum <= len(value.encode("utf-8")) <= maximum
                and value.strip() and not any(unicodedata.category(c).startswith("C")
                                              for c in value)):
            return value
    except UnicodeError:
        pass
    raise SecretVaultError("secret_vault_input_invalid")


def validate_secret_label(value):
    return _text(value, maximum=120)


def validate_secret_destination(adapter, destination):
    if not _identity(adapter, _ADAPTER) or type(destination) is not str:
        raise SecretVaultError("secret_vault_destination_invalid")
    try:
        url = parse_url(destination)
    except (WebError, UnicodeError):
        raise SecretVaultError("secret_vault_destination_invalid") from None
    if (url.canonical != destination or len(destination) > 256
            or _PATH.fullmatch(url.target) is None or {".", ".."} & set(url.target.split("/"))):
        raise SecretVaultError("secret_vault_destination_invalid")
    return destination


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def _decode(text, minimum, maximum):
    if type(text) is not str or len(text) > ((maximum + 2) // 3) * 4:
        raise SecretVaultError("secret_vault_corrupt")
    try:
        raw = base64.b64decode(text, validate=True)
    except ValueError:
        raise SecretVaultError("secret_vault_corrupt") from None
    if not minimum <= len(raw) <= maximum or _b64(raw) != text:
        raise SecretVaultError("secret_vault_corrupt")
    return raw


def _validate_envelope(value):
    if type(value) is not dict or set(value) != set(_EMPTY) or value["format"] != _FORMAT:
        raise SecretVaultError("secret_vault_corrupt")
    if value == _EMPTY and type(value["revision"]) is int:
        return
    if not _identity(value["owner"], _OWNER) or not _revision(value["revision"]):
        raise SecretVaultError("secret_vault_corrupt")
    _decode(value["salt"], 16, 16)
    _decode(value["nonce"], 12, 12)
    _decode(value["ciphertext"], 16, _MAX_PLAINTEXT + 16)


def _pairs(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise SecretVaultError("secret_vault_corrupt")
        result[name] = value
    return result


def _derive(passphrase, salt):
    raw = _text(passphrase, minimum=12, maximum=1024).encode("utf-8")
    return Scrypt(salt=salt, length=32, n=2**16, r=8, p=2).derive(raw)


def _metadata(entry):
    return {key: value for key, value in entry.items() if key != "value"}


def _agent(value, adapter):
    try:
        agent_identity(value)
    except ProfileError:
        raise SecretVaultError("secret_vault_agent_invalid") from None
    # A Telegram bot belongs to the channel. Its reviewed routes select agents.
    if value != "jarvis" and adapter != "github":
        raise SecretVaultError("secret_vault_agent_invalid")
    return value


@dataclass(frozen=True, eq=False)
class SecretLease:
    """A scoped reference; values are resolved again immediately before use."""

    _vault: SecretVault = field(repr=False)
    _owner: str = field(repr=False)
    _epoch: int = field(repr=False)
    secret_id: str
    revision: int
    adapter: str
    destination: str
    agent_id: str
    _guard: object = field(repr=False)

    def assert_current(self):
        self._vault._lease_entry(self)

    def value(self):
        return self._vault._lease_entry(self)["value"]


@dataclass(frozen=True)
class _PendingPublication:
    owner: str
    confirmed_revision: int
    staging: PrivateJsonPendingOwner = field(repr=False)


class SecretVault:
    def __init__(self, directory: Path, profile_binding: str, *, assert_profile=lambda: None):
        self.directory = Path(directory)
        if (not self.directory.is_absolute() or not _identity(profile_binding, _OWNER)
                or not callable(assert_profile)):
            raise SecretVaultError("secret_vault_configuration_invalid")
        self.binding = profile_binding
        self._assert_profile = assert_profile
        self._document = None
        self._key = self._active = self._pending = None
        self._epoch = 0
        self._lock = threading.RLock()

    @property
    def cleanup_pending(self):
        with self._lock:
            return self._pending is not None

    @property
    def unlocked_owner(self):
        with self._lock:
            return None if self._active is None else self._active["owner"]

    def settle_cleanup(self):
        with self._lock:
            if self._pending is not None:
                try:
                    self._pending.staging.cleanup()
                except Exception:
                    raise SecretVaultError("secret_vault_cleanup_pending", uncertain=True) from None
                self._pending = None

    def _forget(self):
        self._key = self._active = None
        self._epoch += 1

    def _storage_error(self, error):
        owner = getattr(error, "owner", None)
        code = getattr(error, "code", "")
        if owner is not None or code in {"registry_cleanup_pending",
                                         "registry_durability_uncertain"}:
            self._forget()
            return SecretVaultError("secret_vault_publication_unknown", uncertain=True)
        if code in {"registry_json_invalid", "registry_duplicate_key", "registry_size_limit",
                    "registry_file_unsafe"}:
            return SecretVaultError("secret_vault_corrupt")
        if code in {"registry_changed", "registry_file_missing", "registry_directory_changed",
                    "registry_lock_changed"}:
            return SecretVaultError("secret_vault_changed")
        return SecretVaultError("secret_vault_storage_unavailable")

    def _check_binding(self):
        try:
            self._assert_profile()
        except BaseException:
            self._forget()
            raise

    def _check_profile(self):
        if self._pending is not None:
            raise SecretVaultError("secret_vault_cleanup_pending", uncertain=True)
        self._check_binding()

    def _storage(self, *, create=False):
        if self._document is None:
            if not create:
                try:
                    self.directory.lstat()
                except FileNotFoundError:
                    return None
            self._document = PrivateJsonDocument(
                self.directory, "vault.json", initial=lambda: dict(_EMPTY),
                validate=_validate_envelope, max_bytes=_MAX_ENVELOPE,
            )
        return self._document

    def _read(self):
        self._check_profile()
        try:
            document = self._storage()
            envelope = dict(_EMPTY) if document is None else document.read()
        except SecretVaultError:
            self._forget()
            raise
        except (PrivateJsonError, StateError, OSError) as error:
            self._forget()
            raise self._storage_error(error) from None
        if self._active is not None and envelope != self._active:
            self._forget()
            raise SecretVaultError("secret_vault_changed")
        return envelope

    @staticmethod
    def _owner(bound_owner, owner):
        if not _identity(owner, _OWNER) or bound_owner not in (None, owner):
            raise SecretVaultError("secret_vault_owner_required")

    def _aad(self, envelope):
        return _canonical({"profile_binding": self.binding, **{
            key: envelope[key] for key in ("format", "owner", "revision", "salt")
        }})

    def _seal(self, owner, revision, salt, key, entries):
        raw = _canonical({"entries": entries})
        if len(raw) > _MAX_PLAINTEXT:
            raise SecretVaultError("secret_vault_capacity")
        nonce = secrets.token_bytes(12)
        envelope = {"format": _FORMAT, "owner": owner, "revision": revision,
                    "salt": _b64(salt), "nonce": _b64(nonce)}
        envelope["ciphertext"] = _b64(AESGCM(key).encrypt(nonce, raw, self._aad(envelope)))
        return envelope

    def _entries(self, envelope, key):
        try:
            raw = AESGCM(key).decrypt(_decode(envelope["nonce"], 12, 12),
                _decode(envelope["ciphertext"], 16, _MAX_PLAINTEXT + 16), self._aad(envelope))
        except InvalidTag:
            raise SecretVaultError("secret_vault_authentication_failed") from None
        try:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
            if (type(value) is not dict or set(value) != {"entries"}
                    or type(value["entries"]) is not list or len(value["entries"]) > _MAX_ENTRIES):
                raise SecretVaultError("secret_vault_corrupt")
            ids, revisions = set(), set()
            for entry in value["entries"]:
                if (type(entry) is not dict or set(entry) not in (
                        _ENTRY_FIELDS, _ENTRY_FIELDS | {"agent_id"})
                        or not _identity(entry["secret_id"], _ID) or entry["secret_id"] in ids
                        or not _revision(entry["revision"])
                        or not 2 <= entry["revision"] <= envelope["revision"]
                        or entry["revision"] in revisions):
                    raise SecretVaultError("secret_vault_corrupt")
                validate_secret_label(entry["label"])
                validate_secret_destination(entry["adapter"], entry["destination"])
                _agent(entry.get("agent_id", "jarvis"), entry["adapter"])
                _text(entry["value"], maximum=4096)
                ids.add(entry["secret_id"])
                revisions.add(entry["revision"])
        except (SecretVaultError, ValueError, RecursionError):
            raise SecretVaultError("secret_vault_corrupt") from None
        return value["entries"]

    def _open(self, owner):
        envelope = self._read()
        self._owner(envelope["owner"], owner)
        if self._key is None:
            raise SecretVaultError("secret_vault_locked")
        try:
            return envelope, self._entries(envelope, self._key)
        except SecretVaultError:
            self._forget()
            raise

    def _publish(self, current, replacement, *, guard):
        def change(latest):
            if latest != current:
                raise SecretVaultError("secret_vault_changed")
            return replacement

        def before_publish(_staging):
            self._check_profile()
            guard()

        before_publish(None)
        try:
            return self._storage(create=True).update(change, before_publish=before_publish)
        except (PrivateJsonError, StateError, OSError) as error:
            staging = getattr(error, "owner", None)
            if staging is not None:
                self._pending = _PendingPublication(
                    replacement["owner"], current["revision"], staging,
                )
            if getattr(error, "code", "") in {"registry_changed", "registry_file_missing"}:
                self._forget()
            raise self._storage_error(error) from None
        except SecretVaultError as error:
            if error.code in {"secret_vault_changed", "secret_vault_corrupt"}:
                self._forget()
            raise

    def snapshot(self, owner):
        with self._lock:
            if self._pending is not None:
                self._check_binding()
                self._owner(self._pending.owner, owner)
                revision = self._pending.confirmed_revision
                return {"state": "locked" if revision else "unconfigured",
                        "revision": revision, "secrets": []}
            envelope = self._read()
            self._owner(envelope["owner"], owner)
            if envelope["owner"] is None:
                return {"state": "unconfigured", "revision": 0, "secrets": []}
            if self._key is None:
                return {"state": "locked", "revision": envelope["revision"], "secrets": []}
            try:
                entries = self._entries(envelope, self._key)
            except SecretVaultError:
                self._forget()
                raise
            return {"state": "unlocked", "revision": envelope["revision"],
                    "secrets": [_metadata(entry) for entry in entries]}

    def create(self, owner, passphrase, *, guard):
        with self._lock:
            envelope = self._read()
            self._owner(envelope["owner"], owner)
            if envelope["owner"] is not None:
                raise SecretVaultError("secret_vault_already_configured")
            guard()
            salt = secrets.token_bytes(16)
            key = _derive(passphrase, salt)
            replacement = self._seal(owner, 1, salt, key, [])
            self._active = self._publish(envelope, replacement, guard=guard)
            self._key = key
            return {"state": "unlocked", "revision": 1, "secrets": []}

    def unlock(self, owner, passphrase, *, guard):
        with self._lock:
            envelope = self._read()
            self._owner(envelope["owner"], owner)
            if envelope["owner"] is None:
                raise SecretVaultError("secret_vault_unconfigured")
            if self._key is not None:
                raise SecretVaultError("secret_vault_already_unlocked")
            guard()
            key = _derive(passphrase, _decode(envelope["salt"], 16, 16))
            entries = self._entries(envelope, key)
            guard()
            if self._read() != envelope:
                raise SecretVaultError("secret_vault_changed")
            self._active, self._key = envelope, key
            return {"state": "unlocked", "revision": envelope["revision"],
                    "secrets": [_metadata(entry) for entry in entries]}

    def lock(self, owner=None):
        with self._lock:
            if owner is not None:
                if self._pending is not None:
                    self._check_binding()
                    self._owner(self._pending.owner, owner)
                else:
                    envelope = self._active if self._active is not None else self._read()
                    self._owner(envelope["owner"], owner)
            was_unlocked = self._key is not None
            self._forget()
            return was_unlocked

    @staticmethod
    def _entry(entries, secret_id, revision):
        if not _identity(secret_id, _ID) or not _revision(revision):
            raise SecretVaultError("secret_vault_reference_invalid")
        for entry in entries:
            if entry["secret_id"] == secret_id and entry["revision"] == revision:
                return entry
        raise SecretVaultError("secret_vault_reference_stale")

    def _next(self, owner, expected_revision):
        envelope, entries = self._open(owner)
        if not _revision(expected_revision) or envelope["revision"] != expected_revision:
            raise SecretVaultError("secret_vault_changed")
        if envelope["revision"] == _MAX_REVISION:
            raise SecretVaultError("secret_vault_capacity")
        return envelope, entries, envelope["revision"] + 1

    def _commit(self, envelope, entries, revision, guard):
        def current():
            if self._active != envelope or self._key is None:
                raise SecretVaultError("secret_vault_locked")
            guard()
            if self._active != envelope or self._key is None:
                raise SecretVaultError("secret_vault_locked")

        replacement = self._seal(envelope["owner"], revision, _decode(envelope["salt"], 16, 16),
                                 self._key, entries)
        self._active = self._publish(envelope, replacement, guard=current)

    def put(self, owner, *, label, adapter, destination, value, expected_revision, guard,
            agent_id="jarvis"):
        validate_secret_label(label)
        validate_secret_destination(adapter, destination)
        _agent(agent_id, adapter)
        _text(value, maximum=4096)
        with self._lock:
            envelope, entries, revision = self._next(owner, expected_revision)
            if len(entries) >= _MAX_ENTRIES:
                raise SecretVaultError("secret_vault_capacity")
            entry = {"secret_id": uuid4().hex, "revision": revision, "label": label,
                     "adapter": adapter, "destination": destination, "value": value}
            # Preserve the original wire format for the default agent only.
            if agent_id != "jarvis":
                entry["agent_id"] = agent_id
            self._commit(envelope, [*entries, entry], revision, guard)
            return _metadata(entry)

    def rotate(self, owner, *, secret_id, revision, expected_revision, value, guard):
        _text(value, maximum=4096)
        with self._lock:
            envelope, entries, following = self._next(owner, expected_revision)
            entry = self._entry(entries, secret_id, revision)
            entry.update(revision=following, value=value)
            self._commit(envelope, entries, following, guard)
            return _metadata(entry)

    def revoke(self, owner, *, secret_id, revision, expected_revision, guard):
        with self._lock:
            envelope, entries, following = self._next(owner, expected_revision)
            entry = self._entry(entries, secret_id, revision)
            entries.remove(entry)
            self._commit(envelope, entries, following, guard)
            return _metadata(entry)

    def resolve(self, owner, *, secret_id, revision, adapter, destination, guard,
                agent_id="jarvis"):
        validate_secret_destination(adapter, destination)
        _agent(agent_id, adapter)
        with self._lock:
            lease = SecretLease(self, owner, self._epoch, secret_id, revision,
                                adapter, destination, agent_id, guard)
            lease.assert_current()
            return lease

    def _lease_entry(self, lease):
        with self._lock:
            lease._guard()
            if lease._epoch != self._epoch:
                raise SecretVaultError("secret_vault_reference_stale")
            envelope, entries = self._open(lease._owner)
            entry = self._entry(entries, lease.secret_id, lease.revision)
            if entry.get("agent_id", "jarvis") != lease.agent_id:
                raise SecretVaultError("secret_vault_agent_mismatch")
            if entry["adapter"] != lease.adapter or entry["destination"] != lease.destination:
                raise SecretVaultError("secret_vault_destination_invalid")
            lease._guard()
            if lease._epoch != self._epoch or self._active != envelope:
                raise SecretVaultError("secret_vault_reference_stale")
            return entry
