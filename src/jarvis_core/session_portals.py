"""Ephemeral, owner-approved links to an exact HTTP service in a chat."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
import unicodedata
from contextvars import Context
from dataclasses import dataclass, field
from uuid import uuid4

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.host_profile import HostProfileError
from jarvis_core.portal_transport import (
    PortalListener,
    PortalTransportError,
    validate_portal_target,
    validate_redirects,
    validate_subresources,
)
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.state import SessionRef, StateError
from jarvis_core.workspace import WorkspaceError

PORTAL_SCOPE_FIELDS = {"session_id", "temporary"}
PORTAL_TARGET_FIELDS = {"label", "target_port", "path", "ttl_seconds"}
_OPTIONAL_PATHS = {"subresources", "redirects"}
_OPTIONS = _OPTIONAL_PATHS | {"websocket"}
PORTAL_MIN_TTL, PORTAL_MAX_TTL = 15, 900
PORTAL_READ_RPCS = frozenset({"portal.list", "portal.review", "portal.link"})
PORTAL_MAX_PER_SESSION, PORTAL_MAX_ACTIVE = 4, 12
_REVIEW_SECONDS = 120
_ID = re.compile(r"[a-f0-9]{32}\Z")
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_CONTEXT_ERRORS = (ClientIdentityError, CoordinationError, HostProfileError, RpcError,
                   StateError, WorkspaceError, OSError)


class PortalError(ValueError):
    def __init__(self, code, *, uncertain=False):
        self.code, self.uncertain = code, uncertain
        super().__init__(code)


@dataclass(frozen=True)
class PortalTarget:
    label: str
    target_port: int
    path: str
    ttl_seconds: int
    subresources: tuple[str, ...] = ()
    redirects: tuple[str, ...] = ()
    websocket: bool = False

    def public(self):
        return {"label": self.label, "target_port": self.target_port, "path": self.path,
                "ttl_seconds": self.ttl_seconds, **self.resources()}

    def resources(self):
        if self.websocket:
            return {"websocket": True}
        return {name: list(paths) for name, paths in (
            ("redirects", self.redirects), ("subresources", self.subresources),
        ) if paths}


def portal_target(value):
    if set(value) - _OPTIONS != PORTAL_TARGET_FIELDS:
        raise PortalError("portal_arguments_invalid")
    if "websocket" in value and (value["websocket"] is not True or _OPTIONAL_PATHS & value.keys()):
        raise PortalError("portal_arguments_invalid")
    # JSON arrays become tuples when the tool catalog freezes an approved operation.
    if any(name in value and not value[name] for name in _OPTIONAL_PATHS):
        raise PortalError("portal_arguments_invalid")
    label, ttl = value["label"], value["ttl_seconds"]
    if (type(label) is not str or not label.strip() or len(label.encode("utf-8")) > 120
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in label)
            or type(ttl) is not int or not PORTAL_MIN_TTL <= ttl <= PORTAL_MAX_TTL):
        raise PortalError("portal_arguments_invalid")
    try:
        port, path = validate_portal_target(value["target_port"], value["path"])
        selected = validate_subresources(port, path, value.get("subresources", ()))
        redirects = validate_redirects(port, path, value.get("redirects", ()), selected)
    except PortalTransportError:
        raise PortalError("portal_target_invalid") from None
    return PortalTarget(label, port, path, ttl, selected, redirects, value.get("websocket", False))


def portal_id(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise PortalError("portal_id_invalid")
    return value


def _params(value, fields):
    if (type(value) is not dict or set(value) - PORTAL_SCOPE_FIELDS != fields
            or "session_id" not in value):
        raise PortalError("portal_arguments_invalid")


def _public_scope(ref):
    return {"session_id": ref.session_id, "temporary": ref.temporary}


@dataclass
class _Portal:
    identity: str
    owner: str
    ref: SessionRef
    binding: tuple
    target: PortalTarget
    listener: PortalListener | None = field(default=None, repr=False)
    startup: asyncio.Task | None = field(default=None, repr=False)
    cleanup: asyncio.Task | None = field(default=None, repr=False)
    timer: asyncio.TimerHandle | None = field(default=None, repr=False)
    deadline: float = 0
    expires_ns: int = 0
    retired: bool = False

    def public(self):
        return {**_public_scope(self.ref), "portal_id": self.identity,
                "label": self.target.label, "target_port": self.target.target_port,
                "path": self.target.path, "expires_ns": self.expires_ns, **self.target.resources()}


@dataclass(frozen=True)
class _Review:
    identity: str
    owner: str
    ref: SessionRef
    profile_scope: object
    binding: tuple
    deadline: float
    digest: str
    target: PortalTarget | None = None
    closing: _Portal | None = None


class SessionPortals:
    def __init__(self, service):
        self.service = service
        self._entries: dict[str, _Portal] = {}
        self._reviews: dict[str, _Review] = {}
        self._closed = False

    @property
    def blockers(self):
        return ("portals_active_or_cleanup",) if self._entries else ()

    def handlers(self):
        return {"portal.list": self._rpc(self.list_rpc), "portal.review": self._rpc(self.review),
                "portal.decide": self._rpc(self.decide), "portal.link": self._rpc(self.link)}

    @staticmethod
    def _rpc(callback):
        async def invoke(value):
            try:
                return await callback(value)
            except ClientIdentityError:
                raise RpcError(-32003, "Se requiere un cliente dueño vigente.") from None
            except (PortalError, PortalTransportError, UnicodeError) as error:
                code = getattr(error, "code", "")
                if code in {"portal_arguments_invalid", "portal_target_invalid",
                            "portal_id_invalid"}:
                    raise RpcError(-32602, "Los datos del portal no son válidos.") from None
                raise RpcError(-32011, "El portal no está disponible o la revisión cambió. "
                               "Actualiza la lista antes de intentarlo de nuevo.") from None
        return invoke

    def _binding(self, owner, ref):
        service = self.service
        with service.profile_gate.admit("portal.context"):
            service.client_authority.lookup(owner, scope="owner")
            if self._closed or service._closing or service._maintenance:
                raise PortalError("portal_service_unavailable")
            session = service.store.get_session(ref)
            if session.archived or ref in service._retiring_sessions:
                raise PortalError("portal_session_unavailable")
            identity = (session.created_ns, session.agent_id)
            if service.product.enabled:
                binding = service.product.binding(owner, ref)
                service.product.check_access(owner, ref, write=True)
                service.product.coordination.workspace_tools(owner, ref)
                return (*identity, binding["workspace_id"], binding["security_generation"])
            service._assert_workspace_current()
            return (*identity, service._workspace_id)

    def _assert_binding(self, owner, ref, binding):
        if self._binding(owner, ref) != binding:
            raise PortalError("portal_context_changed")

    def _guard(self, entry):
        if (entry.retired or self._entries.get(entry.identity) is not entry
                or (entry.deadline and asyncio.get_running_loop().time() >= entry.deadline)):
            raise PortalError("portal_closed")
        self._assert_binding(entry.owner, entry.ref, entry.binding)
        if any(row.listener is not None and row.listener.port == entry.target.target_port
               for row in self._entries.values()):
            raise PortalError("portal_target_is_listener")

    def _assert_live(self, entry):
        try:
            self._guard(entry)
        except (PortalError, *_CONTEXT_ERRORS):
            if entry.timer is not None:
                self._retire(entry)
            raise

    def _get(self, owner, ref, identity):
        row = self._entries.get(portal_id(identity))
        if (row is None or row.owner != owner or row.ref != ref or row.listener is None
                or row.timer is None):
            raise PortalError("portal_not_found")
        self._assert_live(row)
        return row

    def selection_guard(self, owner, ref, identity):
        """Bind a window operation to one live entry without exposing its private URL."""
        entry = self._get(owner, ref, identity)

        def check():
            if self._get(owner, ref, identity) is not entry:
                raise PortalError("portal_closed")

        return check

    def list(self, owner, ref):
        self._binding(owner, ref)
        result = []
        for entry in tuple(self._entries.values()):
            if entry.owner != owner or entry.ref != ref or entry.timer is None or entry.retired:
                continue
            try:
                self._assert_live(entry)
            except (PortalError, *_CONTEXT_ERRORS):
                continue
            else:
                result.append(entry.public())
        return result

    async def open(self, owner, ref, target, *, guard, commit):
        binding = self._binding(owner, ref)
        if (len(self._entries) >= PORTAL_MAX_ACTIVE
                or sum(row.ref == ref for row in self._entries.values()) >= PORTAL_MAX_PER_SESSION):
            raise PortalError("portal_capacity")
        entry = _Portal(uuid4().hex, owner, ref, binding, target)
        self._entries[entry.identity] = entry
        loop = asyncio.get_running_loop()
        startup_guard = guard

        def before_ready():
            self._assert_live(entry)
            if startup_guard is not None:
                startup_guard()

        async def launch():
            nonlocal startup_guard
            before_ready()
            commit()
            try:
                entry.listener = await PortalListener.start(
                    target_port=target.target_port, path=target.path,
                    subresources=target.subresources, redirects=target.redirects,
                    websocket=target.websocket,
                    token=secrets.token_hex(32), guard=before_ready,
                )
            except PortalTransportError as error:
                entry.listener = error.listener
                raise
            before_ready()
            if any(row is not entry and row.target.target_port == entry.listener.port
                   for row in self._entries.values()):
                raise PortalError("portal_listener_is_target")
            entry.deadline = loop.time() + target.ttl_seconds
            entry.expires_ns = time.time_ns() + target.ttl_seconds * 1_000_000_000
            entry.timer = loop.call_at(entry.deadline, self._retire, entry, context=Context())
            startup_guard = None
            return entry.public()

        entry.startup = asyncio.create_task(launch())
        try:
            result = await asyncio.shield(entry.startup)
            guard()
            self._assert_live(entry)
            return result
        except BaseException:
            if not await asyncio.shield(self._retire(entry)):
                raise PortalError("portal_cleanup_incomplete", uncertain=True) from None
            raise
        finally:
            entry.startup = None

    def _retire(self, entry):
        if entry.cleanup is not None and (
            not entry.cleanup.done() or entry.cleanup.result()
        ):
            return entry.cleanup
        entry.retired = True
        if entry.timer is not None:
            entry.timer.cancel()
        startup = entry.startup
        if startup is not None and not startup.done():
            startup.cancel()
        if entry.listener is not None:
            entry.listener.revoke()

        async def drain():
            if startup is not None:
                await asyncio.gather(startup, return_exceptions=True)
            if entry.listener is not None:
                entry.listener.revoke()
                try:
                    await entry.listener.aclose()
                except (OSError, PortalTransportError, TimeoutError):
                    return False
            if self._entries.get(entry.identity) is entry:
                del self._entries[entry.identity]
            return True

        entry.cleanup = asyncio.create_task(drain(), context=Context())
        return entry.cleanup

    async def close(self, entry):
        if not await asyncio.shield(self._retire(entry)):
            raise PortalError("portal_cleanup_incomplete", uncertain=True)
        return {"closed": True, "portal_id": entry.identity}

    def client_revoked(self, owner):
        self._reviews = {key: row for key, row in self._reviews.items() if row.owner != owner}
        for entry in tuple(self._entries.values()):
            if entry.owner == owner:
                self._retire(entry)

    async def close_session(self, ref):
        self._reviews = {key: row for key, row in self._reviews.items() if row.ref != ref}
        await self._close_entries(row for row in self._entries.values() if row.ref == ref)

    async def _close_entries(self, entries):
        tasks = [self._retire(entry) for entry in tuple(entries)]
        if not all(await asyncio.gather(*(asyncio.shield(task) for task in tasks))):
            raise PortalError("portal_cleanup_incomplete", uncertain=True)

    def revoke_all(self):
        self._closed = True
        self._reviews.clear()
        for entry in tuple(self._entries.values()):
            self._retire(entry)

    async def aclose(self):
        self.revoke_all()
        await self._close_entries(self._entries.values())

    def _rpc_scope(self, value):
        owner = authenticated_client.get()
        if owner is None:
            raise ClientIdentityError("client_not_admitted")
        self.service.client_authority.lookup(owner, scope="owner")
        return owner, self.service._ref(value)

    async def list_rpc(self, value):
        _params(value, set())
        return {"portals": self.list(*self._rpc_scope(value))}

    async def link(self, value):
        _params(value, {"portal_id"})
        entry = self._get(*self._rpc_scope(value), value["portal_id"])
        return {"portal": entry.public(), "url": entry.listener.url}

    def _prune_reviews(self):
        now = asyncio.get_running_loop().time()
        self._reviews = {key: row for key, row in self._reviews.items() if row.deadline > now}

    async def review(self, value):
        action = value.get("action") if isinstance(value, dict) else None
        if action not in ("open", "close"):
            raise PortalError("portal_arguments_invalid")
        fields = PORTAL_TARGET_FIELDS if action == "open" else {"portal_id"}
        if action == "open":
            fields = fields | (_OPTIONS & value.keys())
        _params(value, {"action"} | fields)
        owner, ref = self._rpc_scope(value)
        binding = self._binding(owner, ref)
        self._prune_reviews()
        if len(self._reviews) >= 24:
            raise PortalError("portal_review_capacity")
        metadata = {**_public_scope(ref), "action": action, "review_id": uuid4().hex,
                    "expires_ns": time.time_ns() + _REVIEW_SECONDS * 1_000_000_000}
        target = closing = None
        if action == "open":
            target = portal_target({key: value[key] for key in fields})
            metadata["target"] = target.public()
        else:
            closing = self._get(owner, ref, value["portal_id"])
            metadata["portal"] = closing.public()
        digest = hashlib.sha256(json.dumps(
            metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode()).hexdigest()
        ticket = _Review(metadata["review_id"], owner, ref, self.service.profile_lease.scope,
                         binding, asyncio.get_running_loop().time() + _REVIEW_SECONDS,
                         digest, target, closing)
        self._reviews[ticket.identity] = ticket
        return {"review": {**metadata, "digest": digest}}

    async def decide(self, value):
        _params(value, {"review_id", "digest", "allow"})
        owner, ref = self._rpc_scope(value)
        if (type(value["allow"]) is not bool or type(value["digest"]) is not str
                or not _HASH.fullmatch(value["digest"])):
            raise PortalError("portal_arguments_invalid")
        self._prune_reviews()
        ticket = self._reviews.get(portal_id(value["review_id"]))
        if (ticket is None or ticket.owner != owner or ticket.ref != ref
                or not secrets.compare_digest(ticket.digest, value["digest"])):
            raise PortalError("portal_review_changed")

        def guard():
            if (authenticated_client.get() != owner
                    or asyncio.get_running_loop().time() >= ticket.deadline):
                raise PortalError("portal_review_expired")
            self.service.profile_lease.assert_current(ticket.profile_scope)
            self._assert_binding(owner, ref, ticket.binding)

        guard()
        del self._reviews[ticket.identity]
        if not value["allow"]:
            return {"denied": True}
        if ticket.target is not None:
            portal = await self.open(owner, ref, ticket.target, guard=guard, commit=guard)
            return {"portal": portal}
        entry = self._get(owner, ref, ticket.closing.identity)
        if entry is not ticket.closing:
            raise PortalError("portal_review_changed")
        return await self.close(entry)
