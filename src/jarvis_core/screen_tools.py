"""Reviewed layout commands for the signed Jarvis window worker."""

from __future__ import annotations

import asyncio
import json
import re

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.host_profile import HostProfileError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scoped_tools import scoped_tools_allowed
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.state import SessionRef, StateError
from jarvis_core.tools import ToolError, ToolSpec
from jarvis_core.workspace import WorkspaceError

SCREEN_TOOL = "screen"
SCREEN_COMMAND = "screen.layout"
SCREEN_SCHEMA = "jarvis.screen.v1"
_MAX_REVISION = 2**53 - 1
_ID = re.compile(r"[a-f0-9]{32}\Z")
_PANES = frozenset({"primary", "secondary"})
_SURFACES = frozenset({"sidebar", "terminal", "browser", "desktop", "portal"})
_TARGET = {"target_session_id", "target_temporary"}
_BINDING = {"view_id", "expected_revision"}
_SPLIT = {"split_right": "right", "split_down": "down"}
_FIELDS = {
    "split_right": set(), "split_down": set(), "focus": {"pane"}, "close_pane": {"pane"},
    "navigate": {"pane"} | _TARGET, "show_surface": {"surface"}, "hide_surface": {"surface"},
}
_NATIVE_FAILURES = frozenset({
    "screen_context_changed", "screen_window_unavailable", "screen_target_unavailable",
    "screen_panel_unavailable", "screen_layout_busy", "screen_operation_invalid",
})
_BROKER_FAILURES = frozenset({"native_worker_unavailable", "native_not_dispatched"})
_CONTEXT_FAILURES = (ClientIdentityError, CoordinationError, HostProfileError, RpcError,
                     StateError, ToolError, WorkspaceError, OSError, ValueError)


def _matches(value, options):
    return type(value) is str and value in options


def _identifier(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _valid_revision(value):
    return type(value) is int and 1 <= value <= _MAX_REVISION


def _target(args):
    return SessionRef(args["target_session_id"], args["target_temporary"])


def _validate(args):
    action = args.get("action")
    if action == "status" and set(args) == {"action"}:
        return
    if not _matches(action, _FIELDS):
        raise ToolError("screen_arguments_invalid")
    fields = {"action"} | _BINDING | _FIELDS[action]
    if action in _SPLIT and _TARGET <= args.keys():
        fields |= _TARGET
    if (set(args) != fields or not _identifier(args["view_id"])
            or not _valid_revision(args["expected_revision"])
            or args["expected_revision"] == _MAX_REVISION
            or ("pane" in args and not _matches(args["pane"], _PANES))
            or (action == "close_pane" and args["pane"] != "secondary")
            or ("surface" in args and not _matches(args["surface"], _SURFACES))):
        raise ToolError("screen_arguments_invalid")
    if _TARGET <= fields:
        _target(args)


def _current_worker(service, run_id):
    broker = service.native_broker
    if (scoped_tools_allowed(service, run_id)
            and run_id in service._refs and service.host_tools.get(run_id) is None
            and not broker.closed and not broker.closing and broker.host_id is not None
            and "screen" in broker.capabilities
            and service._run_clients.get(run_id) == broker.host_client):
        return broker.host_id, broker.attachment_generation
    return None


def screen_tools_allowed(service, run_id):
    worker = _current_worker(service, run_id)
    return worker is not None and worker == service.screen_tools.workers.get(run_id)


def _scope(value):
    if type(value) is not dict or set(value) != {"session_id", "temporary"}:
        raise ToolError("screen_receipt_invalid")
    return SessionRef(value["session_id"], value["temporary"])


def _verified_layout(result, args, origin, target):
    if (set(result) != {"schema", "succeeded", "verified", "effect_status", "action", "screen"}
            or result["schema"] != SCREEN_SCHEMA or result["succeeded"] is not True
            or result["verified"] is not True or result["effect_status"] != "known"
            or result["action"] != args["action"]):
        raise ToolError("screen_receipt_invalid")
    state = result["screen"]
    if (type(state) is not dict or set(state) != {
        "view_id", "revision", "primary", "secondary", "split", "focused_pane",
        "sidebar_visible", "surface",
    } or not _identifier(state["view_id"]) or not _valid_revision(state["revision"])
            or not _matches(state["focused_pane"], _PANES)
            or type(state["sidebar_visible"]) is not bool
            or (state["surface"] is not None
                and not _matches(state["surface"], _SURFACES - {"sidebar"}))):
        raise ToolError("screen_receipt_invalid")
    primary = _scope(state["primary"])
    secondary = _scope(state["secondary"]) if state["secondary"] is not None else None
    if ((secondary is None and (state["split"] is not None or state["focused_pane"] != "primary"))
            or (secondary is not None and not _matches(state["split"], _SPLIT.values()))):
        raise ToolError("screen_receipt_invalid")
    action = args["action"]
    primary_expected = target if action == "navigate" and args["pane"] == "primary" else origin
    if (primary != primary_expected or (action != "status"
            and (state["view_id"] != args["view_id"]
                 or state["revision"] != args["expected_revision"] + 1))):
        raise ToolError("screen_receipt_invalid")
    if action in _SPLIT and (secondary != (target or origin) or state["split"] != _SPLIT[action]):
        raise ToolError("screen_receipt_invalid")
    if ((action == "close_pane" and secondary is not None)
            or (action == "focus" and state["focused_pane"] != args["pane"])
            or (action == "navigate" and args["pane"] == "secondary" and secondary != target)):
        raise ToolError("screen_receipt_invalid")
    if action in {"show_surface", "hide_surface"}:
        surface = args["surface"]
        visible = state["sidebar_visible"] if surface == "sidebar" else state["surface"] == surface
        if visible != (action == "show_surface"):
            raise ToolError("screen_receipt_invalid")
    return state, secondary


def _failure(result):
    if (type(result) is not dict or result.get("succeeded") is not False
            or result.get("verified") is not False or result.get("effect_status") != "known"):
        return None
    keys = {"succeeded", "verified", "effect_status", "error"}
    error = result.get("error")
    if set(result) == keys and _matches(error, _BROKER_FAILURES):
        return error
    if (set(result) == keys | {"schema"} and result["schema"] == SCREEN_SCHEMA
            and _matches(error, _NATIVE_FAILURES)):
        return error
    return None


class ScreenTools:
    def __init__(self, service):
        self.service = service
        self.workers = {}

    def run_started(self, run_id):
        worker = _current_worker(self.service, run_id)
        if worker is not None:
            self.workers[run_id] = worker

    def run_finished(self, run_id):
        self.workers.pop(run_id, None)

    def definitions(self):
        return (ToolDefinition(SCREEN_TOOL, _validate, self.execute, requires_confirmation=True),)

    def specs(self):
        return (ToolSpec(
            SCREEN_TOOL, "Consulta y organiza la ventana actual de Jarvis. Cada llamada exige "
            "aprobación nueva. Primero usa status para obtener view_id y revision. Cada cambio "
            "requiere view_id y expected_revision. split_right o split_down abre un segundo "
            "panel de lectura, por defecto del mismo chat. focus usa pane; close_pane cierra "
            "secondary. navigate requiere pane y un destino exacto con target_session_id y "
            "target_temporary. show_surface y hide_surface usan surface. La herramienta "
            "devuelve metadatos de la disposición, sin texto de los chats ni píxeles.",
            {"type": "object", "additionalProperties": False, "required": ["action"],
             "properties": {
                 "action": {"enum": ["status", *_FIELDS]},
                 "view_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                 "expected_revision": {"type": "integer", "minimum": 1,
                                       "maximum": _MAX_REVISION - 1},
                 "pane": {"enum": sorted(_PANES)},
                 "surface": {"enum": sorted(_SURFACES)},
                 "target_session_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                 "target_temporary": {"type": "boolean"},
             }},
        ),)

    def _binding(self, owner, ref, *, write=False):
        service = self.service
        record = service.store.get_session(ref)
        if record.archived or ref in service._retiring_sessions:
            raise ToolError("screen_target_unavailable")
        identity = (record.created_ns, record.agent_id)
        if not service.product.enabled:
            service._assert_workspace_current()
            return (*identity, service._workspace_id)
        binding = service.product.binding(owner, ref)
        service.product.check_access(owner, ref, write=write)
        service.product.coordination.workspace_tools(owner, ref)
        return (*identity, binding["workspace_id"], binding["security_generation"])

    async def execute(self, arguments, cancellation):
        service = self.service
        broker = service.native_broker
        try:
            operation, _ = service._model_control_scope(SCREEN_TOOL)
            run_id = operation.run_id
            if not screen_tools_allowed(service, run_id):
                raise ToolError("screen_worker_unavailable")
            owner, origin = service._run_clients[run_id], service._refs[run_id]
            service.client_authority.lookup(owner, scope="owner")
            args = json.loads(operation.arguments_json)
            _validate(args)
            target = _target(args) if _TARGET <= args.keys() else None
            source_binding = self._binding(owner, origin, write=True)
            target_binding = self._binding(owner, target) if target is not None else None
        except _CONTEXT_FAILURES:
            return ToolResult(SCREEN_TOOL, False, False, error="screen_context_unavailable")

        def guard():
            if cancellation.is_set():
                raise asyncio.CancelledError
            try:
                service._native_guard(run_id)
                if (screen_tools_allowed(service, run_id)
                        and service._refs.get(run_id) == origin
                        and self._binding(owner, origin, write=True) == source_binding
                        and (target is None or self._binding(owner, target) == target_binding)):
                    return
            except _CONTEXT_FAILURES:
                pass
            raise ToolError("screen_context_changed")

        try:
            native = {**args, "source_session_id": origin.session_id,
                      "source_temporary": origin.temporary}
            result = await broker.execute(
                SCREEN_TOOL, SCREEN_COMMAND, native,
                arguments, cancellation, session_id=origin.session_id, run_id=run_id, guard=guard,
            )
        except _CONTEXT_FAILURES:
            work = broker.work.get(operation.operation_id)
            if work is None or not work.claimed:
                return ToolResult(SCREEN_TOOL, False, False, error="screen_context_unavailable")
            result = None
        error = _failure(result)
        if error is not None:
            return ToolResult(SCREEN_TOOL, False, False, error=error)
        try:
            if type(result) is not dict:
                raise ToolError("screen_receipt_invalid")
            state, secondary = _verified_layout(result, args, origin, target)
            if secondary is not None and secondary not in (origin, target):
                self._binding(owner, secondary)
        except _CONTEXT_FAILURES:
            return ToolResult(SCREEN_TOOL, False, False, error="screen_operation_unconfirmed",
                              effect_status="unknown")
        return ToolResult(SCREEN_TOOL, True, True, output=json.dumps({
            "action": args["action"], "screen": state,
        }, separators=(",", ":")))
