"""Owner-only review and exclusive publication of a single chat, outside the model catalog."""

import asyncio
import hashlib
import json
import os
import stat
from dataclasses import dataclass, replace
from time import monotonic
from uuid import uuid4

from .conversation_markdown import ConversationExportError, conversation_snapshot
from .protocol import RpcError, authenticated_client
from .runtime import ApprovalRequest
from .state import SessionRef
from .tools import (
    HostScope,
    canonical_arguments,
    check_tool_authority,
    operation_digest,
    revalidate_committed_tool_authority,
)
from .workspace import WorkspaceError, _parts

_TOOL = "conversation_export"
_TTL = 120
_STALE = "La revisión de exportación cambió o caducó. Vuelve a revisar el chat."
_EXISTS = "Ya existe un archivo con ese nombre. Elige otro nombre."
_IO = "No se pudo guardar la conversación en la carpeta autorizada."
_ERRORS = {
    "export_empty": "Este chat no tiene mensajes visibles que exportar.",
    "export_busy": "Espera a que termine el turno antes de exportar.",
    "export_too_large": "El historial excede el límite de exportación. No se guardó una parte.",
    "export_changed": _STALE,
    "export_attachment_unavailable": "Un adjunto cambió, se retiró o ya no está disponible.",
}


@dataclass(frozen=True)
class _Review:
    operation: ApprovalRequest
    scope: HostScope
    deadline: float
    version: int


def _filename(name):
    if (type(name) is not str or not name.isprintable() or name.strip() != name
            or len(name.encode()) > 180 or not name.casefold().endswith(".md")
            or name.startswith(".") or ":" in name or "/" in name or "\\" in name
            or name.casefold() in {"agents.md", "skill.md", "claude.md"}):
        raise RpcError(-32602, "Elige un nombre de archivo .md sin carpetas.")
    _parts(name)
    return name


def _vacant(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise RpcError(-32030, _EXISTS)


def _matches(fd, parent, name, size, sha):
    before = os.fstat(fd)
    if (not stat.S_ISREG(before.st_mode) or before.st_size != size or before.st_nlink != 1
            or stat.S_IMODE(before.st_mode) != 0o600 or before.st_uid != os.getuid()):
        return False
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        block = os.read(fd, min(remaining, 65536))
        if not block:
            return False
        remaining -= len(block)
        digest.update(block)
    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    return (os.path.samestat(before, current) and current.st_ctime_ns == before.st_ctime_ns
            and digest.hexdigest() == sha)


def _publish(tools, args, data, guard):
    # Stay under the pinned workspace descriptor. A link is no-replace even
    # if a competing file or symlink appears after review. Never undo a link
    # whose identity or durability can no longer be confirmed.
    name = args["filename"]
    stage = ".jarvis-tmp-" + uuid4().hex
    published = False
    try:
        with tools._parent(()) as parent:
            _vacant(parent, name)
            guard()
            check_tool_authority(_TOOL, args, commit=True)
            fd = os.open(stage, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=parent)
            try:
                try:
                    view = memoryview(data)
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError
                        view = view[written:]
                    os.fsync(fd)
                    if not _matches(fd, parent, stage, len(data), args["sha256"]):
                        raise OSError
                    guard(publishing=True)
                    tools._same_parent((), parent)
                    revalidate_committed_tool_authority(_TOOL, args)
                    os.link(stage, name, src_dir_fd=parent, dst_dir_fd=parent,
                            follow_symlinks=False)
                    published = True
                finally:
                    if os.path.samestat(os.fstat(fd), os.stat(
                            stage, dir_fd=parent, follow_symlinks=False)):
                        os.unlink(stage, dir_fd=parent)
                os.fsync(parent)
                tools._same_parent((), parent)
                if not _matches(fd, parent, name, len(data), args["sha256"]):
                    return "uncertain"
            finally:
                os.close(fd)
    except (OSError, WorkspaceError) as error:
        if published:
            return "uncertain"
        raise RpcError(-32030, _EXISTS if isinstance(error, FileExistsError) else _IO) from None
    return "exported"


class ConversationExports:
    def __init__(self, service):
        self.service = service
        self.pending: dict[tuple[str, SessionRef], _Review] = {}

    def handlers(self):
        return {"sessions.export.review": self.review, "sessions.export.decide": self.decide}

    def revoke(self, owner=None, *, ref=None):
        keys = [key for key in self.pending
                if (owner is None or key[0] == owner) and (ref is None or key[1] == ref)]
        for key in keys:
            del self.pending[key]
        return len(keys)

    def _resolve(self, params, fields):
        if set(params) != {"session_id", "temporary", *fields}:
            raise RpcError(-32602, "Los parámetros de la exportación no son válidos.")
        owner = authenticated_client.get()
        self.service.client_authority.lookup(owner, scope="owner")
        ref = SessionRef(params["session_id"], params["temporary"])
        if ref.temporary:
            raise RpcError(-32003, "Los chats temporales no se guardan en disco.")
        product = self.service.product
        reviewing = "filename" in fields
        if reviewing:
            _filename(params["filename"])
            product.enable(owner)
        if not product.enabled or not product.coordination.owns_context(
                owner, ref, unbound_owner=product.primary_owner if reviewing else None):
            raise RpcError(-32003, "Solo el dueño de este chat puede exportarlo.")
        # Pre-coordination chats follow sessions.messages: only the primary
        # owner can establish the initial binding. A decision never claims one.
        if reviewing:
            product.binding(owner, ref, claim=True)
        return owner, ref

    def _guard(self, key, scope, version, deadline):
        service = self.service
        owner, ref = key
        if asyncio.current_task().cancelling():
            raise asyncio.CancelledError
        service.profile_lease.assert_current()
        if service.profile_lease.scope != scope:
            raise RpcError(-32030, _STALE)
        service.client_authority.lookup(owner, scope="owner")
        if (service._closing or service._maintenance or monotonic() >= deadline
                or service.authority.session_revocation_version(ref.session_id) != version):
            raise RpcError(-32030, _STALE)
        if service._busy(ref):
            raise RpcError(-32030, _ERRORS["export_busy"])

    def _bind(self, key):
        owner, ref = key
        service = self.service
        binding = service.product.binding(owner, ref)
        workspace = service.bind_product_workspace(owner, ref)
        if binding["owner_id"] != owner or not workspace:
            raise RpcError(-32003, "Solo el dueño de este chat puede exportarlo.")
        service._product_workspace_context.set(workspace)
        return {
            "owner": owner, "workspace": str(workspace.path),
            "physical_id": workspace.workspace_id, "workspace_id": workspace.registry_id,
            "binding_revision": workspace.binding_revision,
            "generation": binding["security_generation"],
        }

    def _prepare(self, key, name, scope, version, deadline):
        _, ref = key
        service = self.service

        def guard():
            self._guard(key, scope, version, deadline)

        guard()
        binding = self._bind(key)
        with service.workspace_tools._parent(()) as parent:
            _vacant(parent, name)
        try:
            document = conversation_snapshot(
                service.store, ref, attachments=service._media_store(),
                workspace_id=binding["physical_id"], guard=guard,
            )
        except ConversationExportError as error:
            raise RpcError(-32030, _ERRORS.get(error.code, _STALE)) from None
        session = service.store.get_session(ref)
        context = service.store.context_snapshot(ref)
        agent = service.agent_profiles.get(document.agent_id)

        def final_guard(*, publishing=False):
            guard()
            if publishing and document.references:
                try:
                    document.verify_references(
                        service._media_store(), service._media_scope(ref), guard)
                except ConversationExportError as error:
                    raise RpcError(-32030, _ERRORS.get(error.code, _STALE)) from None
                guard()
            if (self._bind(key) != binding or service.store.get_session(ref) != session
                    or service.store.context_snapshot(ref) != context
                    or service.agent_profiles.get(document.agent_id).revision != agent.revision):
                raise RpcError(-32030, _STALE)

        final_guard()
        args = {
            **binding, "profile": scope.profile_id, "profile_generation": scope.generation,
            "revocation": version, "agent": document.agent_id, "agent_revision": agent.revision,
            "fingerprint": document.fingerprint, "revision": document.revision,
            "title_sha256": hashlib.sha256(session.title.encode()).hexdigest(),
            "filename": name, "sha256": document.sha256, "bytes": len(document.data),
            "message_count": document.message_count, "attachment_count": document.attachment_count,
        }
        return document, args, final_guard

    @staticmethod
    def _receipt(operation, args):
        return {"operation_id": operation.operation_id, **{
            k: args[k] for k in ("workspace", "filename", "sha256", "bytes",
                                 "message_count", "attachment_count")
        }}

    async def review(self, params):
        key = self._resolve(params, {"filename"})
        owner, ref = key
        self.revoke(owner, ref=ref)
        self.pending = {k: v for k, v in self.pending.items() if monotonic() < v.deadline}
        if len(self.pending) >= 32:
            raise RpcError(-32030, "Ya hay demasiadas revisiones de exportación abiertas.")
        scope = self.service.profile_lease.scope
        version = self.service.authority.session_revocation_version(ref.session_id)
        try:
            document, args, _ = self._prepare(
                key, params["filename"], scope, version, monotonic() + _TTL)
        except (WorkspaceError, OSError):
            raise RpcError(-32030, _IO) from None
        operation = ApprovalRequest(uuid4().hex, ref.session_id, uuid4().hex, _TOOL,
                                    canonical_arguments(args), "")
        operation = replace(operation, digest=operation_digest(operation))
        self.pending[key] = _Review(operation, scope, monotonic() + _TTL, version)
        review = self._receipt(operation, args)
        review["review_id"] = review.pop("operation_id")
        return {**review, "session_id": ref.session_id, "temporary": False,
                "review_digest": operation.digest, "expires_in_seconds": _TTL,
                "title": document.title, "title_sha256": args["title_sha256"],
                "revision": document.revision}

    async def decide(self, params):
        key = self._resolve(params, {"review_id", "review_digest", "allow"})
        ticket = self.pending.get(key)
        allow = params["allow"]
        if (type(allow) is not bool or not ticket
                or params["review_id"] != ticket.operation.operation_id
                or params["review_digest"] != ticket.operation.digest):
            raise RpcError(-32030, _STALE)
        del self.pending[key]
        operation = ticket.operation
        args = json.loads(operation.arguments_json)
        receipt = self._receipt(operation, args)
        self._guard(key, ticket.scope, ticket.version, ticket.deadline)
        if not allow:
            return {**receipt, "status": "denied"}
        # Forward the signed decision for this exact review to the shared
        # single-use authority. Never infer a decision from a model response.
        authority = self.service.authority
        grant = await authority.request(
            operation, asyncio.Event(), on_pending=lambda view: authority.decide(
                view.approval_id, allow, review_digest=params["review_digest"]))
        if grant is None:
            raise RpcError(-32030, _STALE)
        with authority.execution_scope(operation, grant):
            try:
                document, current, guard = self._prepare(
                    key, args["filename"], ticket.scope, ticket.version, ticket.deadline)
            except (WorkspaceError, OSError):
                raise RpcError(-32030, _IO) from None
            if current != args:
                raise RpcError(-32030, _STALE)
            with self.service.profile_gate.admit("sessions.export.publish", mutating=True):
                status = _publish(self.service.workspace_tools, args, document.data, guard)
        return {**receipt, "status": status}
