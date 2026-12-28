"""Local system guidance and an owner-reviewed change to the default workspace."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from uuid import uuid4

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.config import ConfigError, ConfigWriteError
from jarvis_core.host_profile import HostProfileError, service_blockers
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.tools import (
    HostApprovalRequest,
    HostCancellation,
    HostPurpose,
    ToolError,
    ToolSpec,
    canonical_host_arguments,
    host_operation_digest,
)
from jarvis_core.workspace import WorkspaceError, WorkspaceTools

TOOL = "jarvis_setup"
SETUP_RPCS = frozenset({
    "setup.status", "setup.workspace.review", "setup.workspace.decide", "setup.workspace.result",
})
_TTL = 90
_CAPACITY = 16
_ACTIVE = {"pending", "applying"}
_ID = re.compile(r"[a-f0-9]{32}")
_HASH = re.compile(r"[a-f0-9]{64}")
_GUIDANCE = {
    "configure": [
        "Comprueba la carpeta predeterminada en Asistente del sistema.",
        "Elige la carpeta en el selector nativo y revisa el cambio antes de autorizarlo.",
        "Para comprobar la cuenta o iniciar sesión, usa Cuenta de ChatGPT en General.",
    ],
    "repair": [
        "Ejecuta el diagnóstico de sólo lectura en Asistente del sistema.",
        "Prepara una reparación admitida sólo si corresponde al problema observado.",
        "Revisa el origen y destino antes de autorizar la copia. Verifícala antes de restaurar.",
    ],
}


@dataclass
class _WorkspaceReview:
    owner: str
    request: HostApprovalRequest
    metadata: dict
    revision: str
    candidate: WorkspaceTools
    expires: float
    cancellation: HostCancellation
    status: str = "pending"
    workspace: dict | None = None
    error_code: str | None = None
    task: asyncio.Task | None = None


def _params(value, fields):
    if type(value) is not dict or value.keys() != fields:
        raise RpcError(-32602, "Los argumentos del asistente no son válidos.")


def _stale():
    return RpcError(-32046, "setup_workspace_review_stale")


def _validate_tool(args):
    if (not isinstance(args, Mapping) or args.keys() != {"goal"}
            or type(args["goal"]) is not str or args["goal"] not in _GUIDANCE):
        raise ToolError("setup_goal_invalid")


def setup_tool_allowed(service, run_id):
    ref = service._refs.get(run_id)
    owner = service._run_clients.get(run_id)
    if (ref is None or ref.temporary or owner is None
            or run_id in service._delegated_child_runs
            or run_id in service._automation_run_guards
            or run_id in service._telegram_run_context
            or service.host_tools.get(run_id) is not None):
        return False
    try:
        service.client_authority.lookup(owner, scope="owner")
    except ClientIdentityError:
        return False
    return True


class SetupAssistant:
    def __init__(self, service, *, clock=time.monotonic):
        self.service, self.clock = service, clock
        self._reviews: dict[str, _WorkspaceReview] = {}

    def handlers(self):
        return {"setup.status": self.status, "setup.workspace.review": self.review,
                "setup.workspace.decide": self.decide, "setup.workspace.result": self.result}

    def definitions(self):
        return (ToolDefinition(TOOL, _validate_tool, self.guide),)

    def specs(self):
        return (ToolSpec(
            TOOL, "Guía de sistema de Jarvis. Consulta pasos para configurar o reparar el "
            "perfil local. Las decisiones se toman en Ajustes → Mantenimiento → "
            "Asistente del sistema. No solicita secretos ni ejecuta los cambios.",
            {"type": "object", "properties": {
                "goal": {"type": "string", "enum": list(_GUIDANCE)}},
             "required": ["goal"], "additionalProperties": False},
        ),)

    def _owner(self):
        owner = authenticated_client.get()
        self.service.client_authority.lookup(owner, scope="owner")
        self.service.profile_lease.assert_current()
        return owner

    def _workspace_view(self):
        service = self.service
        path, tools = service._default_workspace_path, service._default_workspace_tools
        available = False
        if tools is not None:
            try:
                available = WorkspaceTools(path).identity == tools.identity
            except WorkspaceError:
                pass
        return {"path": str(path), "available": available,
                "private_default": service._configured_workspace is None}

    def _summary(self):
        provider = self.service.provider_choice.local_status()
        workspace = self._workspace_view()
        return {
            "workspace": {key: workspace[key] for key in ("available", "private_default")},
            "provider": {key: provider[key] for key in ("selected", "required")},
            "maintenance_blocked": bool(service_blockers(self.service)),
        }

    async def guide(self, arguments, cancelled):
        _validate_tool(arguments)
        operation, _ = self.service._model_control_scope(TOOL)
        if not setup_tool_allowed(self.service, operation.run_id):
            return ToolResult(TOOL, False, False, error="setup_owner_chat_required")
        if cancelled.is_set():
            raise asyncio.CancelledError
        goal = arguments["goal"]
        return ToolResult(TOOL, True, True, output=json.dumps({
            **self._summary(), "goal": goal, "steps": _GUIDANCE[goal],
            "handoff": "Ajustes → Mantenimiento → Asistente del sistema",
            "account_status_checked": False, "changes_applied": False,
        }, ensure_ascii=False))

    async def status(self, params):
        _params(params, set())
        self._owner()
        scope = self.service.profile_lease.scope
        return {**self._summary(), "profile_id": scope.profile_id, "generation": scope.generation}

    def _expire(self, row):
        if row.status == "pending" and self.clock() >= row.expires:
            row.status, row.error_code = "expired", "setup_workspace_review_expired"
            row.cancellation.set()

    async def review(self, params):
        _params(params, {"path"})
        owner = self._owner()
        service = self.service
        service._assert_profile_workspace_idle()
        scope = service.profile_lease.scope
        for row in self._reviews.values():
            self._expire(row)
        if any(row.status in _ACTIVE for row in self._reviews.values()):
            raise RpcError(-32046, "setup_workspace_review_in_progress")
        if any(row.status == "unknown" for row in self._reviews.values()):
            raise RpcError(-32046, "setup_workspace_outcome_unknown")
        if len(self._reviews) >= _CAPACITY:
            self._reviews.pop(next(iter(self._reviews)))
        candidate = service._profile_workspace_candidate(params["path"])
        configured, configured_identity, revision = service.config.workspace_review_state()
        existing = service._default_workspace_tools
        if (configured != service._configured_workspace or (configured_identity is not None
                and existing is not None and existing.identity != configured_identity)):
            raise RpcError(-32046, "setup_workspace_changed")
        if configured == str(candidate.root) and configured_identity == candidate.identity:
            raise RpcError(-32046, "setup_workspace_already_selected")
        before = self._workspace_view()
        device, inode = candidate.identity
        identity = uuid4().hex
        metadata = {
            "review_id": identity, "expires_in_seconds": _TTL,
            "profile_id": scope.profile_id, "generation": scope.generation,
            "before": before,
            "workspace": {"path": str(candidate.root), "device": str(device), "inode": str(inode)},
        }
        pinned = canonical_host_arguments({
            "owner": owner, "revision": revision, "review": metadata,
        })
        metadata["review_digest"] = hashlib.sha256(pinned.encode()).hexdigest()
        request = HostApprovalRequest(scope, HostPurpose.SETUP_WORKSPACE, identity, pinned, "")
        request = replace(request, digest=host_operation_digest(request))
        row = _WorkspaceReview(owner, request, metadata, revision, candidate, self.clock() + _TTL,
                               HostCancellation())
        service.authority.bind_host_scope(scope)
        self._reviews[identity] = row
        row.task = asyncio.create_task(self._apply(row))
        return metadata

    def _review(self, params, fields):
        _params(params, fields)
        owner = self._owner()
        identity, digest = params["review_id"], params["review_digest"]
        if (type(identity) is not str or not _ID.fullmatch(identity)
                or type(digest) is not str or not _HASH.fullmatch(digest)):
            raise _stale()
        row = self._reviews.get(identity)
        if row is None or row.owner != owner or row.metadata["review_digest"] != digest:
            raise _stale()
        self._expire(row)
        return row

    async def result(self, params):
        row = self._review(params, {"review_id", "review_digest"})
        return {"review_id": params["review_id"], "review_digest": params["review_digest"],
                "status": row.status, "workspace": row.workspace, "error_code": row.error_code}

    async def decide(self, params):
        row = self._review(params, {"review_id", "review_digest", "allow"})
        if type(params["allow"]) is not bool:
            raise RpcError(-32602, "La decisión debe ser permitir o rechazar.")
        request = row.request
        service = self.service
        if (service._closing or row.status != "pending"
                or request.scope != service.profile_lease.scope):
            raise _stale()
        pending = next((item for item in service.authority.pending_host(request.scope)
                        if item.operation_id == request.operation_id
                        and item.purpose == HostPurpose.SETUP_WORKSPACE), None)
        if pending is None or not service.authority.decide_host(
                pending.approval_id, scope=request.scope, digest=request.digest,
                allow=params["allow"]):
            raise _stale()
        return {"accepted": True}

    async def _apply(self, row):
        service, request = self.service, row.request
        committed = False

        def check_current(*, commit=False):
            if row.cancellation.is_set() or self.clock() >= row.expires:
                raise ToolError("setup_workspace_review_expired")
            service.profile_lease.assert_current(request.scope)
            service.client_authority.lookup(row.owner, scope="owner")
            if WorkspaceTools(row.candidate.root).identity != row.candidate.identity:
                raise WorkspaceError("setup_workspace_changed")
            service.authority.check_host(request, commit=commit)

        def before_publish():
            nonlocal committed
            check_current(commit=True)
            committed = True

        try:
            grant = await service.authority.request_host(
                request, row.cancellation, deadline=row.expires)
            if grant is None:
                self._expire(row)
                if row.status == "pending":
                    if row.cancellation.is_set():
                        row.status = "cancelled"
                    elif request.scope != service.profile_lease.scope:
                        row.status, row.error_code = "failed", "setup_workspace_changed"
                    else:
                        row.status = "denied"
                return
            row.status = "applying"
            with (service.profile_gate.admit("setup.workspace.apply"),
                  service.authority.execution_host(request, grant)):
                check_current()
                await service._change_profile_workspace(
                    row.candidate, expected_revision=row.revision, before_publish=before_publish)
                row.workspace = self._workspace_view()
            row.status = "applied"
        except asyncio.CancelledError:
            if committed:
                row.status, row.error_code = "unknown", "setup_workspace_outcome_unknown"
            else:
                row.status = "cancelled"
        except Exception as error:
            if isinstance(error, ConfigWriteError) and not service._closing:
                row.status, row.error_code = "failed", "setup_workspace_unavailable"
            elif committed:
                row.status, row.error_code = "unknown", "setup_workspace_outcome_unknown"
            elif isinstance(error, ToolError) and str(error) == "setup_workspace_review_expired":
                row.status, row.error_code = "expired", "setup_workspace_review_expired"
            elif isinstance(error, (ConfigError, WorkspaceError, HostProfileError,
                                    ClientIdentityError, ToolError)):
                row.status, row.error_code = "failed", "setup_workspace_changed"
            elif isinstance(error, RpcError) and error.code == -32011:
                row.status, row.error_code = "failed", "setup_workspace_busy"
            else:
                row.status, row.error_code = "failed", "setup_workspace_unavailable"
            row.workspace = None

    async def aclose(self):
        for row in self._reviews.values():
            if row.status == "pending":
                row.cancellation.set()
        await asyncio.gather(*(row.task for row in self._reviews.values() if row.task is not None))
