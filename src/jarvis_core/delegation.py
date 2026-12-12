"""Own bounded coordination on the same service/runtime and approval authority.

The durable ledger is made of typed events on the parent run and ordinary child
sessions/runs. It needs no parallel database or restore-time auto continuation.
Child model text is a report, never independent verification or an authorization.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from decimal import Decimal
from uuid import uuid4

from jarvis_core.host_profile import profile_background
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.runtime import (
    RunBudget,
    RunContext,
    RunHandle,
    RunPhase,
    RunResult,
    ToolDefinition,
    ToolResult,
)
from jarvis_core.session_coordination_types import CoordinationError, money
from jarvis_core.state import SessionRef, StateError
from jarvis_core.structured_output import (
    OutputCollector,
    StructuredOutputTool,
    checked_output_schema,
)
from jarvis_core.tools import (
    ToolError,
    ToolSpec,
    check_tool_authority,
    current_tool_operation,
    revalidate_committed_tool_authority,
)

_TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted"})
_BASE = {"session_id", "temporary", "parent_run_id", "goal_id"}
_SPEC = {"objective", "max_steps", "timeout_seconds", "children"}
_ALLOCATION = {"background_tokens", "background_cost"}
_WAIT = {"parent_run_id", "goal_id"}
_WAIT_MAX = 25
_MAX_ROOT_GOALS = 2


def _params(value, allowed, required=()):
    if not isinstance(value, Mapping) or set(value) - set(allowed) or set(required) - set(value):
        raise RpcError(-32602, "Los parámetros de coordinación no son válidos.")


def _identity(value):
    if not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{32}", value) is None:
        raise RpcError(-32602, "La identidad de coordinación no es válida.")
    return value


def _text(value, maximum):
    if (not isinstance(value, str) or not value.strip() or "\0" in value
            or len(value.encode()) > maximum):
        raise RpcError(-32602, "El texto de coordinación supera su límite.")
    return value


def _integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise RpcError(-32602, "El presupuesto de coordinación no es válido.")
    return value


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def _prefix(text, limit):
    return text.encode()[:limit].decode("utf-8", errors="ignore")


def _bounded_report(run):
    """A snapshot is a bounded preview; original run receipts remain authoritative."""
    answer = run["answer"]
    receipts = run["action_receipts"]
    selected = []
    for receipt in receipts[:8]:
        item = dict(receipt)
        item["output"] = _prefix(item["output"], 128)
        item["output_truncated"] = (receipt.get("output_truncated", False)
                                    or item["output"] != receipt["output"])
        if item.get("error") is not None:
            item["error"] = _prefix(item["error"], 256)
            item["error_truncated"] = item["error"] != receipt["error"]
        selected.append(item)
    return {"answer": None if answer is None else _prefix(answer, 2048),
            "answer_source": run["answer_source"],
            "answer_truncated": answer is not None and len(answer.encode()) > 2048,
            "answer_bytes": len(answer.encode()) if answer is not None else 0,
            "answer_sha256": hashlib.sha256(answer.encode()).hexdigest() if answer else None,
            "action_receipts": selected, "action_receipts_total": len(receipts),
            "action_receipts_truncated": len(receipts) > len(selected),
            "unknown_effects": any(row.get("effect_status") == "unknown" for row in receipts)}


@dataclass
class _Goal:
    ref: SessionRef
    parent_run_id: str
    goal_id: str
    spec: dict
    created_ns: int
    depth: int
    deadline: float
    status: str = "running"
    error_code: str | None = None
    children: list[dict] = field(default_factory=list)
    worker: asyncio.Task | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)


class DelegationTools:
    def __init__(self, service):
        self.service = service
        self.structured = StructuredOutputTool(service)

    def definitions(self):
        return (ToolDefinition("agents_available", self.validate_available, self.available),
                ToolDefinition("agents_delegate", self.validate, self.execute, True),
                ToolDefinition("agents_wait", self.validate_wait, self.wait),
                self.structured.definition())

    @staticmethod
    def validate_available(arguments):
        _params(arguments, set())

    async def available(self, arguments, cancellation):
        self.validate_available(arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        if self.service._active_ref.get() is None:
            raise ValueError("agent_catalog_run_scope_required")
        profiles = [{"agent_id": row.agent_id, "name": row.name,
                     "revision": row.revision} for row in self.service.agent_profiles.list()]
        return ToolResult("agents_available", True, False,
                          output=json.dumps({"agents": profiles, "grants_included": False,
                                             "instructions_included": False}, ensure_ascii=False))

    @staticmethod
    def validate(arguments):
        _params(arguments, _SPEC | {"background"} | _ALLOCATION, _SPEC)
        if type(arguments.get("background", False)) is not bool:
            raise RpcError(-32602, "El modo de delegación no es válido.")
        if _ALLOCATION.intersection(arguments) and not arguments.get("background"):
            raise RpcError(-32602, "La reserva corresponde a una tarea en segundo plano.")
        if "background_tokens" in arguments:
            _integer(arguments["background_tokens"], 1, 2**53 - 1)
        if "background_cost" in arguments:
            try:
                cost = money(arguments["background_cost"], nullable=False)
            except CoordinationError:
                raise RpcError(-32602, "El importe debe ser un decimal en USD.") from None
            if Decimal(cost) <= 0:
                raise RpcError(-32602, "El importe debe ser positivo.")
        _validated_spec({key: arguments[key] for key in _SPEC})

    def scope_background(self, run_id, spec, allowed):
        properties = spec["inputSchema"]["properties"]
        limits = self.service.product.background_limits(run_id) if allowed else None
        if limits is None:
            properties.pop("background")
            return
        if "tokens" in limits:
            properties["background_tokens"] = {
                "type": "integer", "minimum": 1, "maximum": limits["tokens"],
                "description": "Obligatorio con background=true. Tokens para todas las tareas.",
            }
        if "cost" in limits:
            properties["background_cost"] = {
                "type": "string",
                "description": ("Obligatorio con background=true. Total en USD decimal positivo "
                                f"con hasta 12 decimales. Máximo {limits['cost']:f}."),
            }

    def _allocation(self, run_id, arguments, count):
        limits = self.service.product.background_limits(run_id)
        if limits is None or _ALLOCATION.intersection(arguments) != {
                "background_" + key for key in limits}:
            return None
        allocation = {}
        for key, available in limits.items():
            value = arguments["background_" + key]
            # Never give even one child a zero-sized slice after rounding down.
            minimum = count if key == "tokens" else Decimal(count).scaleb(-12)
            if not minimum <= Decimal(value) <= available:
                return None
            allocation["reservation_" + key] = value
        return allocation

    @staticmethod
    def validate_wait(arguments):
        _params(arguments, _WAIT | {"timeout_seconds"}, _WAIT)
        for key in _WAIT:
            _identity(arguments[key])
        _integer(arguments.get("timeout_seconds", 15), 0, _WAIT_MAX)

    def specs(self):
        return (ToolSpec("agents_available",
            "Consulta los IDs y revisiones actuales de perfiles locales elegibles para una "
            "delegación. Devuelve etiquetas, no instrucciones privadas ni permisos. "
            "Consulta este catálogo antes de proponer agents_delegate.",
            {"type": "object", "properties": {}, "additionalProperties": False}),
                ToolSpec("agents_delegate",
            "Delega hasta cuatro tareas a perfiles locales con un objetivo y presupuesto "
            "explícitos. Requiere aprobación exacta. Los hijos usan sesiones nuevas, "
            "sin historial ni permisos heredados; cada efecto necesita su propia aprobación. "
            "Un hijo local privado elegible puede delegar una vez a un segundo nivel, "
            "en espera y dentro del presupuesto y plazo restantes. "
            "Espera sus recibos por defecto. Si está disponible en un chat privado, "
            "background=true permite al dueño recuperar el objetivo más tarde con agents_wait. "
            "Los resultados son reportes del modelo.",
            {"type": "object", "properties": {
                "objective": {"type": "string", "maxLength": 512},
                "background": {"type": "boolean"},
                "max_steps": {"type": "integer", "minimum": 1, "maximum": 100},
                "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 3600},
                "children": {"type": "array", "minItems": 1, "maxItems": 4,
                    "items": {"type": "object", "properties": {
                        "agent_id": {"type": "string", "maxLength": 64},
                        "expected_revision": {"type": "integer", "minimum": 1},
                        "message": {"type": "string", "maxLength": 8000},
                        "max_steps": {"type": "integer", "minimum": 1, "maximum": 32},
                        "output_schema": {"type": "object",
                                          "description": "Esquema JSON del resultado del hijo."}},
                        "required": ["agent_id", "expected_revision", "message", "max_steps"],
                        "additionalProperties": False}}},
             "required": sorted(_SPEC), "additionalProperties": False}),
                ToolSpec("agents_wait",
            "Consulta o espera un objetivo ya delegado en este chat privado. Usa sus IDs "
            "exactos. Plazo por defecto de 15 segundos; cero consulta el estado actual. "
            "Cancelar o vencer la espera deja la delegación a cargo de su ejecución original.",
            {"type": "object", "properties": {
                "parent_run_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                "goal_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                "timeout_seconds": {"type": "integer", "minimum": 0, "maximum": _WAIT_MAX},
            }, "required": sorted(_WAIT), "additionalProperties": False}),
                self.structured.spec())

    async def execute(self, arguments, cancellation):
        service = self.service
        check_tool_authority("agents_delegate", arguments)
        operation = current_tool_operation()
        parent_run_id = operation.run_id
        parent = service._handles.get(parent_run_id)
        ref = service._refs.get(parent_run_id)
        if (ref is None or ref.session_id != operation.session_id or parent is None
                or parent.phase is not RunPhase.RUNNING
                or parent_run_id in service._background_delegations):
            raise ValueError("delegation_parent_not_current")
        if any(service._refs[run_id] == ref for run_id in service._background_delegations):
            return ToolResult("agents_delegate", False, False,
                              error="delegation_background_already_running")
        nested = parent_run_id in service._delegated_child_runs
        if nested and (arguments.get("background", False)
                       or not service._nested_delegation_allowed(parent_run_id)):
            return ToolResult("agents_delegate", False, False,
                              error="delegation_nested_unavailable")
        spec = service._validate_goal_spec({key: arguments[key] for key in _SPEC}, nested=nested)
        if nested and (parent.delegated_steps or spec["max_steps"] >= parent.remaining_steps):
            return ToolResult("agents_delegate", False, False,
                              error="delegation_nested_budget_unavailable")
        if arguments.get("background", False):
            if (not service._delegation_wait_allowed(parent_run_id)
                    or authenticated_client.get() != service._run_clients[parent_run_id]):
                return ToolResult("agents_delegate", False, False,
                                  error="delegation_background_unavailable")
            allocation = self._allocation(parent_run_id, arguments, len(spec["children"]))
            if allocation is None:
                return ToolResult("agents_delegate", False, False,
                                  error="delegation_background_budget_unavailable")
            if cancellation.is_set():
                raise asyncio.CancelledError
            check_tool_authority("agents_delegate", arguments, commit=True)
            goal = service._start_owner_goal(ref, uuid4().hex, spec, origin=parent_run_id,
                                             allocation=allocation)
            service.store.append_event(ref, parent_run_id, "coordination.background_started", {
                "goal_id": goal.goal_id, "parent_run_id": goal.parent_run_id, **allocation,
            })
            snapshot = service._goal_snapshot(ref, goal.parent_run_id, goal.goal_id)
            return ToolResult("agents_delegate", True, False,
                              output=json.dumps(snapshot, ensure_ascii=False))
        check_tool_authority("agents_delegate", arguments, commit=True)
        if nested:
            # Reserve the entire reviewed slice for this run, even if a leaf
            # uses fewer steps. Keep one provider step for the parent's answer.
            parent.delegated_steps = spec["max_steps"]
        goal = service._new_goal(ref, parent_run_id, uuid4().hex, spec)

        def assert_nested_current():
            revalidate_committed_tool_authority("agents_delegate", arguments)
            service._assert_nested_lineage(parent_run_id)

        try:
            await service._execute_goal(
                goal, cancellation, assert_launch=assert_nested_current if nested else None)
            snapshot = service._goal_snapshot(ref, parent_run_id, goal.goal_id)
            uncertain = any(child["unknown_effects"] for child in snapshot["children"])
            return ToolResult("agents_delegate",
                              snapshot["status"] == "completed" and not uncertain, False,
                              output=json.dumps(snapshot, ensure_ascii=False),
                              error=("delegation_child_effect_unknown" if uncertain
                                     else snapshot["error_code"]),
                              effect_status="unknown" if uncertain else "known")
        finally:
            service._active_goals.pop(goal.goal_id, None)

    async def wait(self, arguments, cancellation):
        self.validate_wait(arguments)
        service = self.service
        parent_run_id, goal_id = arguments["parent_run_id"], arguments["goal_id"]
        timeout = arguments.get("timeout_seconds", 15)
        try:
            operation, _ = service._model_control_scope("agents_wait")
            if operation.run_id == parent_run_id:
                raise ValueError("delegation_wait_self")
            ref = service._refs[operation.run_id]
            service._assert_wait_scope(operation.run_id, ref, parent_run_id, goal_id)
            timed_out = False
            target = service._handles.get(parent_run_id)
            if target is not None and timeout:
                try:
                    async with asyncio.timeout(timeout):
                        await service._await_run_receipt(ref, target)
                except TimeoutError:
                    timed_out = True
            if cancellation.is_set():
                raise asyncio.CancelledError
            service._model_control_scope("agents_wait")
            service._assert_wait_scope(operation.run_id, ref, parent_run_id, goal_id)
            snapshot = service._goal_snapshot(ref, parent_run_id, goal_id)
            if snapshot["background"] and not snapshot["settled"]:
                for row in snapshot["children"]:
                    child = SessionRef(row["session_id"], ref.temporary)
                    row["expected_title"] = service.store.get_session(child).title
        except (RpcError, StateError, ValueError):
            return ToolResult("agents_wait", False, False, error="delegation_wait_unavailable")
        return ToolResult("agents_wait", True, False, output=json.dumps({
            "goal": snapshot, "timed_out": timed_out and not snapshot["settled"],
            "permits_replay": False,
        }, ensure_ascii=False))


def _validated_spec(value):
    _params(value, _SPEC, _SPEC)
    objective = _text(value["objective"], 512)
    maximum = _integer(value["max_steps"], 1, 100)
    timeout = _integer(value["timeout_seconds"], 1, 3600)
    children = value["children"]
    if not isinstance(children, (list, tuple)) or not 1 <= len(children) <= 4:
        raise RpcError(-32602, "Elige entre una y cuatro tareas delegadas.")
    rows = []
    for child in children:
        required = {"agent_id", "expected_revision", "message", "max_steps"}
        _params(child, required | {"output_schema"}, required)
        agent = child["agent_id"]
        if not isinstance(agent, str) or re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", agent) is None:
            raise RpcError(-32602, "El agente delegado no es válido.")
        rows.append({"agent_id": agent,
                     "expected_revision": _integer(child["expected_revision"], 1, 2**52 - 1),
                     "message": _text(child["message"], 8000),
                     "max_steps": _integer(child["max_steps"], 1, 32)})
        if "output_schema" in child:
            try:
                rows[-1]["output_schema"] = checked_output_schema(child["output_schema"])
            except ToolError:
                raise RpcError(
                    -32602, "El esquema de resultado de la tarea no es válido."
                ) from None
    if sum(row["max_steps"] for row in rows) > maximum:
        raise RpcError(-32602, "Las tareas exceden el presupuesto total de pasos.")
    return {"objective": objective, "max_steps": maximum,
            "timeout_seconds": timeout, "children": rows}


class DelegationAPI:
    def initialize_delegation(self):
        self._active_goals: dict[str, _Goal] = {}
        self._background_delegations: set[str] = set()
        self._delegated_child_runs: dict[str, _Goal] = {}
        self._run_budget = ContextVar("jarvis_run_budget", default=None)
        self._run_offered_tools = ContextVar("jarvis_run_tools", default=None)
        self._allow_enqueue = ContextVar("jarvis_run_enqueue", default=False)
        self.delegation_tools = DelegationTools(self)

    def delegation_handlers(self):
        return {"delegations.start": self.start_delegation,
                "delegations.get": self.get_delegation,
                "delegations.lookup": self.lookup_delegation,
                "delegations.list": self.list_delegations,
                "delegations.wait": self.wait_delegation,
                "delegations.cancel": self.cancel_delegation,
                "delegations.steer": self.steer_delegation,
                "runs.steer": self.steer_run,
                "runs.enqueue": self.enqueue_run}

    def _validate_goal_spec(self, value, *, nested=False):
        spec = _validated_spec(value)
        if not nested and sum(goal.depth == 0 for goal in self._active_goals.values()) >= (
            _MAX_ROOT_GOALS
        ):
            raise RpcError(-32011, "Espera a que termine uno de los dos objetivos activos.")
        for row in spec["children"]:
            profile = self.agent_profiles.get(row["agent_id"])
            if profile.revision != row["expected_revision"]:
                raise RpcError(-32012, "El perfil del agente cambió. Revisa la tarea otra vez.")
        return spec

    def _new_goal(self, ref, parent_run_id, goal_id, spec, *, background=False):
        if goal_id in self._active_goals:
            raise RpcError(-32012, "La identidad del objetivo ya está en uso.")
        deadline = asyncio.get_running_loop().time() + spec["timeout_seconds"]
        parent = self._handles.get(parent_run_id)
        if parent is not None and parent.deadline is not None:
            deadline = min(deadline, parent.deadline)
        ancestor = self._delegated_child_runs.get(parent_run_id)
        if ancestor is not None:
            deadline = min(deadline, ancestor.deadline)
        goal = _Goal(ref, parent_run_id, goal_id, spec, time.time_ns(),
                     self._delegation_depth(parent_run_id), deadline)
        self.store.append_event(ref, parent_run_id, "coordination.created", {
            "schema": "jarvis.coordination.v1", "goal_id": goal_id,
            "objective": spec["objective"], "max_steps": spec["max_steps"],
            "timeout_seconds": spec["timeout_seconds"], "created_ns": goal.created_ns,
            "request_sha256": _digest(spec),
            "reserved_steps": sum(row["max_steps"] for row in spec["children"]),
            "child_count": len(spec["children"]), "background": background,
            **({"depth": goal.depth, "parent_goal_id": ancestor.goal_id}
               if ancestor is not None else {})})
        self._active_goals[goal_id] = goal
        return goal

    async def start_delegation(self, value):
        _params(value, {"session_id", "temporary", "request_id"} | _SPEC,
                {"session_id", "request_id"} | _SPEC)
        ref = self._ref(value)
        identity = _identity(value["request_id"])
        if identity in self._refs and self._refs[identity] != ref:
            raise RpcError(-32012, "La identidad de solicitud ya está en uso.")
        # Stable owner request ID survives a lost response and a host restart.
        # A repeat only reads the original ledger; it never starts a second job.
        try:
            previous = self.store.get_run(ref, identity)
        except StateError as error:
            if error.code != "run_not_found":
                raise
        else:
            snapshot = self._goal_snapshot(ref, previous.run_id, identity)
            if self._goal_creation(ref, identity, identity)["request_sha256"] != _digest(
                    _validated_spec({key: value[key] for key in _SPEC})):
                raise RpcError(-32012, "La solicitud ya corresponde a otro objetivo.")
            return {"goal": snapshot}
        if self._closing or self._maintenance or self._provider_transition is not None:
            raise RpcError(-32011, "Espera a que el servicio termine su operación actual.")
        if self._busy(ref):
            raise RpcError(-32011, "Espera al cierre de esta conversación antes de delegar.")
        spec = self._validate_goal_spec({key: value[key] for key in _SPEC})
        goal = self._start_owner_goal(ref, identity, spec)
        return {"goal": self._goal_snapshot(ref, identity, goal.goal_id)}

    def _start_owner_goal(self, ref, identity, spec, *, origin=None, allocation=None):
        background = origin is not None
        if self._closing or self._maintenance or self._provider_transition is not None:
            raise RpcError(-32011, "Espera a que el servicio termine su operación actual.")
        self.provider_choice.assert_current()
        epoch = self.provider_choice.epoch()
        workspace = self._current_product_workspace()
        if self.product.enabled and authenticated_client.get() is not None:
            owner = authenticated_client.get()
            self.product.binding(owner, ref, claim=True)
            self.product.check_access(owner, ref, write=True)
            workspace = self.bind_product_workspace(owner, ref)
            self.product.reserve_run(owner, ref, identity, allocation or {}, origin=origin)
            self.product.non_model_runs.add(identity)
        writer = self.profile_gate.hold("coordination.owner", mutating=True, closing=True)
        created = False
        try:
            self.store.create_run(ref, run_id=identity,
                                  user_text=None if background else spec["objective"],
                                  background_delegation=background)
            created = True
            self.store.set_run_status(ref, identity, "running")
            goal = self._new_goal(ref, identity, identity, spec, background=background)
        except BaseException:
            if created:
                # A lost SQL acknowledgement is not permission to admit another
                # run over an unowned queued record. Restart records interruption.
                self._closing = True
            writer.close()
            raise
        handle = RunHandle(RunContext(identity, ref.session_id, spec["objective"], ()))
        self._run_writers[identity] = writer
        self._refs[identity] = ref
        self._provider_epochs[identity] = epoch
        self._run_clients[identity] = authenticated_client.get()
        if workspace is not None:
            self._run_workspaces[identity] = workspace
        self._handles[identity] = handle
        if background:
            self._background_delegations.add(identity)
        handle._task = asyncio.create_task(self._run_goal_handle(goal, handle))
        goal.worker = handle._task
        observer = asyncio.create_task(self._settle(ref, handle))
        self._observers.add(observer)
        self._settlers[identity] = observer
        observer.add_done_callback(self._observers.discard)
        observer.add_done_callback(lambda _task: self._settlers.pop(identity, None))
        return goal

    def _delegation_wait_allowed(self, run_id):
        ref = self._refs.get(run_id)
        owner = self._run_clients.get(run_id)
        if (not self.product.enabled or ref is None or ref.temporary or owner is None
                or run_id in self._automation_run_guards or run_id in self._telegram_run_context
                or run_id in self._delegated_child_runs or self.host_tools.get(run_id) is not None):
            return False
        try:
            binding = self.product.binding(owner, ref)
        except (RpcError, StateError, ValueError):
            return False
        return binding["owner_id"] == owner and not binding["members"]

    def _assert_wait_scope(self, run_id, ref, parent_run_id, goal_id):
        if not self._delegation_wait_allowed(run_id):
            raise ValueError("delegation_wait_scope")
        owner = self._run_clients[run_id]
        if parent_run_id in self._handles and self._run_clients.get(parent_run_id) != owner:
            raise ValueError("delegation_wait_owner")
        self._goal_creation(ref, parent_run_id, goal_id)
        binding = self.product.binding(owner, ref)
        for kind, row in self._goal_events(ref, parent_run_id):
            if kind == "coordination.child" and row.get("goal_id") == goal_id:
                child = self.product.binding(owner, SessionRef(row["session_id"], ref.temporary))
                if (child["owner_id"] != owner or child["workspace_id"] != binding["workspace_id"]
                        or child["parent_session_id"] != ref.session_id):
                    raise ValueError("delegation_wait_child_scope")

    def _parallel_background(self, run_id, identity):
        return (identity is not None and run_id in self._background_delegations
                and self._run_clients.get(run_id) == identity)

    def _delegation_depth(self, run_id):
        goal = self._delegated_child_runs.get(run_id)
        return 0 if goal is None else goal.depth + 1

    def _private_delegation_binding(self, owner, run_id):
        ref = self._refs.get(run_id)
        if (ref is None or ref.temporary or self._run_clients.get(run_id) != owner
                or run_id in self._automation_run_guards or run_id in self._telegram_run_context
                or self.host_tools.get(run_id) is not None):
            raise ValueError("delegation_nested_scope_changed")
        self.product.guard_run(run_id)
        binding = self.product.binding(owner, ref)
        if binding["owner_id"] != owner or binding["members"]:
            raise ValueError("delegation_nested_scope_changed")
        return binding

    def _assert_nested_lineage(self, run_id):
        owner = self._run_clients.get(run_id)
        if not self.product.enabled or owner is None:
            raise ValueError("delegation_nested_scope_changed")
        self.client_authority.lookup(owner, scope="owner")
        binding = self._private_delegation_binding(owner, run_id)
        source = binding
        now = asyncio.get_running_loop().time()
        for depth in range(self._delegation_depth(run_id), 0, -1):
            goal = self._delegated_child_runs.get(run_id)
            if (goal is None or goal.depth != depth - 1 or goal.status != "running"
                    or self._active_goals.get(goal.goal_id) is not goal or now >= goal.deadline):
                raise ValueError("delegation_nested_scope_changed")
            ref = self._refs[run_id]
            link = next((row for row in goal.children if row["run_id"] == run_id), None)
            session = self.store.get_session(ref)
            if (link is None or link["session_id"] != ref.session_id
                    or link["agent_id"] != session.agent_id
                    or link["agent_revision"] != self.agent_profiles.get(session.agent_id).revision
                    or session.parent_session_id != goal.ref.session_id):
                raise ValueError("delegation_nested_scope_changed")
            parent = self._handles.get(goal.parent_run_id)
            if (parent is None or parent.phase is not RunPhase.RUNNING
                    or parent._cancellation.is_set() or self._refs.get(parent.run_id) != goal.ref
                    or (parent.deadline is not None and now >= parent.deadline)):
                raise ValueError("delegation_nested_scope_changed")
            self.provider_choice.assert_current(self._provider_epochs[parent.run_id])
            if parent.run_id not in self.product.non_model_runs:
                self._adapter.bridge.assert_can_execute(parent.run_id)
            parent_binding = self._private_delegation_binding(owner, parent.run_id)
            if (binding["parent_session_id"] != goal.ref.session_id
                    or binding["workspace_id"] != parent_binding["workspace_id"]):
                raise ValueError("delegation_nested_scope_changed")
            run_id, binding = parent.run_id, parent_binding
        return source

    def _nested_delegation_allowed(self, run_id):
        if self._delegation_depth(run_id) != 1:
            return False
        try:
            binding = self._assert_nested_lineage(run_id)
        except (RpcError, StateError, ValueError):
            return False
        return binding["depth"] < self.product.coordination.limits.max_depth

    @profile_background("coordination.execution")
    async def _run_goal_handle(self, goal, handle):
        handle._entered = True
        handle._phase = RunPhase.RUNNING
        result = RunResult(handle.run_id, "failed", None, (), "coordination_failed")
        try:
            await self._execute_goal(goal, handle._cancellation)
            result = RunResult(handle.run_id, goal.status, None, (), goal.error_code)
        except asyncio.CancelledError:
            result = RunResult(handle.run_id, "cancelled", None, ())
        except Exception:
            result = RunResult(handle.run_id, "failed", None, (), "coordination_failed")
        finally:
            confirmed = True
            for child in goal.children:
                try:
                    receipt = self._run_value(
                        SessionRef(child["session_id"], goal.ref.temporary), child["run_id"])
                    confirmed = confirmed and receipt["cleanup_confirmed"]
                except StateError:
                    confirmed = False
            result = replace(result, cleanup_confirmed=confirmed)
            self._active_goals.pop(goal.goal_id, None)
            handle._phase = RunPhase.SETTLED
            handle._settled.set_result(result)

    async def _execute_goal(self, goal, cancellation, *, assert_launch=None):
        try:
            for index, row in enumerate(goal.spec["children"]):
                if cancellation.is_set():
                    raise asyncio.CancelledError
                if asyncio.get_running_loop().time() >= goal.deadline:
                    raise TimeoutError
                self._assert_run_client(goal.parent_run_id)
                if assert_launch is not None:
                    assert_launch()
                if self.agent_profiles.get(row["agent_id"]).revision != row["expected_revision"]:
                    raise RpcError(-32012, "El agente delegado cambió antes de iniciar.")
                child = self.store.create_session(
                    "Tarea " + str(index + 1) + ": " + goal.spec["objective"][:80],
                    temporary=goal.ref.temporary, agent_id=row["agent_id"],
                    parent_session_id=goal.ref.session_id)
                link = {"index": index, "agent_id": row["agent_id"],
                        "agent_revision": row["expected_revision"],
                        "session_id": child.ref.session_id, "run_id": uuid4().hex,
                        "max_steps": row["max_steps"]}
                goal.children.append(link)
                self.store.append_event(goal.ref, goal.parent_run_id, "coordination.child", {
                    "goal_id": goal.goal_id, **link,
                    "message_sha256": hashlib.sha256(row["message"].encode()).hexdigest()})
                if asyncio.get_running_loop().time() >= goal.deadline:
                    raise TimeoutError
                budget_token = self._run_budget.set(
                    RunBudget(row["max_steps"], deadline_at=goal.deadline))
                tool_token = self._run_offered_tools.set(None)
                client_token = authenticated_client.set(self._run_clients.get(goal.parent_run_id))
                workspace_token = self._product_workspace_context.set(
                    self._run_workspaces.get(goal.parent_run_id))
                collectors = self.delegation_tools.structured.collectors
                if "output_schema" in row:
                    collectors[link["run_id"]] = OutputCollector(row["output_schema"])
                self._delegated_child_runs[link["run_id"]] = goal
                try:
                    await self.start_run({"session_id": child.ref.session_id,
                                          "temporary": child.ref.temporary,
                                          "message": row["message"],
                                          "request_id": link["run_id"]})
                finally:
                    self._run_budget.reset(budget_token)
                    self._run_offered_tools.reset(tool_token)
                    authenticated_client.reset(client_token)
                    self._product_workspace_context.reset(workspace_token)
                    if link["run_id"] not in self._handles:
                        collectors.pop(link["run_id"], None)
                goal.changed.set()
            await self._wait_children(goal, goal.deadline)
            snapshot = self._goal_snapshot(goal.ref, goal.parent_run_id, goal.goal_id)
            goal.status = ("completed" if all(row["status"] == "completed"
                                            for row in snapshot["children"]) else "failed")
            if goal.status == "failed":
                goal.error_code = "coordination_child_failed"
        except asyncio.CancelledError:
            goal.status = "cancelled"
            goal.error_code = "coordination_cancelled"
            raise
        except TimeoutError:
            goal.status = "failed"
            goal.error_code = "coordination_deadline"
        except Exception:
            goal.status = "failed"
            goal.error_code = "coordination_failed"
            raise
        finally:
            final_status = goal.status
            if final_status != "completed":
                goal.status = "cancelling"
                for row in goal.children:
                    handle = self._handles.get(row["run_id"])
                    if handle is not None:
                        handle.cancel()
            # No early release of the parent's ownership, even if another Stop
            # arrives while a child is finalizing or its SQL receipt is pending.
            cleanup = asyncio.create_task(self._wait_children(goal, None))
            try:
                try:
                    while not cleanup.done():
                        try:
                            await asyncio.shield(cleanup)
                        except asyncio.CancelledError:
                            final_status = "cancelled"
                            goal.error_code = "coordination_cancelled"
                    cleanup.result()
                except StateError:
                    goal.status = "cancelled" if final_status == "cancelled" else "failed"
                    goal.error_code = "coordination_child_receipt_unconfirmed"
                    raise
                else:
                    goal.status = final_status
                finally:
                    self.store.append_event(goal.ref, goal.parent_run_id, "coordination.finished", {
                        "goal_id": goal.goal_id, "status": goal.status,
                        "error_code": goal.error_code, "permits_replay": False})
            finally:
                for row in goal.children:
                    self._delegated_child_runs.pop(row["run_id"], None)
                goal.changed.set()

    async def _wait_children(self, goal, deadline):
        unconfirmed = False
        for row in goal.children:
            run_id = row["run_id"]
            handle = self._handles.get(run_id)
            ref = SessionRef(row["session_id"], goal.ref.temporary)
            if handle is not None:
                async with asyncio.timeout_at(deadline):
                    receipt = await self._await_run_receipt(ref, handle)
                unconfirmed = unconfirmed or receipt is None
            else:
                try:
                    record = self.store.get_run(ref, run_id)
                except StateError as error:
                    if error.code != "run_not_found":
                        unconfirmed = True
                else:
                    unconfirmed = (unconfirmed or record.status not in _TERMINAL
                                   or record.receipt_json is None)
            goal.changed.set()
        if unconfirmed:
            raise StateError("coordination_child_receipt_unconfirmed")

    def _goal_events(self, ref, parent_run_id):
        records, after = [], 0
        while True:
            page = self.store.list_events(ref, parent_run_id, after=after, limit=500)
            records.extend((row.kind, json.loads(row.payload_json)) for row in page
                           if row.kind.startswith("coordination."))
            if len(page) < 500:
                return records
            after = page[-1].sequence

    def _goal_creation(self, ref, parent_run_id, goal_id):
        _identity(parent_run_id)
        _identity(goal_id)
        created = [payload for kind, payload in self._goal_events(ref, parent_run_id)
                   if kind == "coordination.created" and payload.get("goal_id") == goal_id]
        if len(created) != 1:
            raise RpcError(-32012, "El objetivo no pertenece a esta ejecución.")
        return created[0]

    def _goal_snapshot(self, ref, parent_run_id, goal_id):
        created = self._goal_creation(ref, parent_run_id, goal_id)
        events = self._goal_events(ref, parent_run_id)
        parent = self.store.get_run(ref, parent_run_id)
        finished = [payload for kind, payload in events if kind == "coordination.finished"
                    and payload.get("goal_id") == goal_id]
        goal = self._active_goals.get(goal_id)
        status = (goal.status if goal else finished[-1]["status"] if finished else
                  "interrupted" if parent.status in _TERMINAL else "unknown")
        children = []
        for kind, row in events:
            if kind != "coordination.child" or row.get("goal_id") != goal_id:
                continue
            child_ref = SessionRef(row["session_id"], ref.temporary)
            session = self.store.get_session(child_ref)
            if session.parent_session_id != ref.session_id or session.agent_id != row["agent_id"]:
                raise RpcError(-32012, "La identidad del hijo ya no coincide con su objetivo.")
            try:
                run = self._run_value(child_ref, row["run_id"])
                outcome = self.store.get_run(child_ref, row["run_id"]).outcome
            except StateError as error:
                if error.code != "run_not_found":
                    raise
                run = {"status": "interrupted", "answer": None, "answer_source": None,
                       "action_receipts": []}
                outcome = "unknown"
            handle = self._handles.get(row["run_id"])
            children.append({key: row[key] for key in (
                "index", "agent_id", "agent_revision", "session_id", "run_id", "max_steps")}
                | {"status": run["status"], "outcome": outcome,
                   "phase": handle.phase.value if handle else "settled",
                   "settled": run["status"] in _TERMINAL} | _bounded_report(run))
            if run.get("structured_output") is not None:
                children[-1]["structured_output"] = run["structured_output"]
            if run["status"] in _TERMINAL and (
                outcome == "unknown" or not run.get("cleanup_confirmed")
            ):
                children[-1]["unknown_effects"] = True
        result = {"goal_id": goal_id, "parent_session_id": ref.session_id,
                "parent_run_id": parent_run_id, "temporary": ref.temporary,
                "objective": created["objective"], "status": status,
                "max_steps": created["max_steps"], "reserved_steps": created["reserved_steps"],
                "timeout_seconds": created["timeout_seconds"], "created_ns": created["created_ns"],
                "children": children, "error_code": (
                    goal.error_code if goal else finished[-1].get("error_code") if finished
                    else "coordination_interrupted" if status == "interrupted" else None),
                "background": created.get("background", False),
                "parent_settled": parent.status in _TERMINAL,
                "parent_outcome": parent.outcome,
                "settled": parent.status in _TERMINAL and all(
                    row["settled"] for row in children),
                "permits_replay": False, "snapshot_truncated": any(
                    row["answer_truncated"] or row["action_receipts_truncated"]
                    or any(receipt.get("output_truncated") for receipt in row["action_receipts"])
                    for row in children)}
        if len(json.dumps(result, ensure_ascii=True).encode()) > 65536:
            for child in children:
                child["action_receipts_truncated"] = bool(child["action_receipts_total"])
                child["action_receipts"] = []
            result["snapshot_truncated"] = True
        return result

    async def get_delegation(self, value):
        _params(value, _BASE, {"session_id", "parent_run_id", "goal_id"})
        ref = self._ref(value)
        snapshot = self._goal_snapshot(ref, value["parent_run_id"], value["goal_id"])
        snapshot["approval_descendants"] = self._delegation_approval_descendants(ref, snapshot)
        return {"goal": snapshot}

    def _delegation_approval_descendants(self, ref, snapshot):
        owner = authenticated_client.get()
        root = self._active_goals.get(snapshot["goal_id"])
        if (owner is None or root is None or root.depth != 0 or root.ref != ref
                or root.parent_run_id != snapshot["parent_run_id"]
                or self._run_clients.get(root.parent_run_id) != owner):
            return []
        descendants = []
        for nested in self._active_goals.values():
            if self._delegated_child_runs.get(nested.parent_run_id) is not root:
                continue
            for child in nested.children:
                run_id = child["run_id"]
                handle = self._handles.get(run_id)
                if (handle is None or handle._cancellation.is_set()
                        or handle.phase in {RunPhase.CLEANING, RunPhase.SETTLED}):
                    continue
                try:
                    self._assert_nested_lineage(run_id)
                except (RpcError, StateError, ValueError):
                    continue
                descendants.append({"parent_run_id": nested.parent_run_id,
                                    "session_id": child["session_id"], "run_id": run_id})
        return descendants

    async def list_delegations(self, value):
        _params(value, {"session_id", "temporary", "offset", "limit"}, {"session_id"})
        ref = self._ref(value)
        offset = _integer(value.get("offset", 0), 0, 1000000)
        limit = _integer(value.get("limit", 20), 1, 100)
        records = self.store.list_coordination_events(ref, limit=limit, offset=offset)
        goals = []
        for row in records:
            created = json.loads(row.payload_json)
            snapshot = self._goal_snapshot(ref, row.run_id, created["goal_id"])
            # A list is a light preview, with details available by exact get.
            for child in snapshot["children"]:
                if child["answer"] is not None:
                    child["answer"] = _prefix(child["answer"], 256)
                    child["answer_truncated"] = child["answer_bytes"] > len(
                        child["answer"].encode())
                child["action_receipts"] = []
                child["action_receipts_truncated"] = bool(child["action_receipts_total"])
            snapshot["snapshot_truncated"] = any(
                child["answer_truncated"] or child["action_receipts_truncated"]
                for child in snapshot["children"])
            if goals and len(json.dumps([*goals, snapshot], ensure_ascii=True).encode()) > 524288:
                break
            goals.append(snapshot)
        return {"goals": goals, "has_more": len(records) == limit or len(goals) < len(records),
                "next_offset": offset + len(goals)}

    async def lookup_delegation(self, value):
        _params(value, {"session_id", "temporary", "request_id"}, {"session_id", "request_id"})
        ref, identity = self._ref(value), _identity(value["request_id"])
        try:
            self.store.get_run(ref, identity)
        except StateError as error:
            if error.code != "run_not_found":
                raise
            goal = None
        else:
            goal = self._goal_snapshot(ref, identity, identity)
        return {"goal": goal, "permits_replay": False, "historical_ack_established": False}

    async def wait_delegation(self, value):
        _params(value, _BASE | {"timeout_seconds"}, {"session_id", "parent_run_id", "goal_id"})
        timeout = _integer(value.get("timeout_seconds", 0), 0, 30)
        ref = self._ref(value)
        snapshot = self._goal_snapshot(ref, value["parent_run_id"], value["goal_id"])
        goal = self._active_goals.get(snapshot["goal_id"])
        if goal is not None and timeout and snapshot["status"] not in _TERMINAL:
            goal.changed.clear()
            try:
                async with asyncio.timeout(min(timeout, 25)):
                    await goal.changed.wait()
            except TimeoutError:
                pass
            snapshot = self._goal_snapshot(ref, value["parent_run_id"], value["goal_id"])
        return {"goal": snapshot}

    async def cancel_delegation(self, value):
        _params(value, _BASE, {"session_id", "parent_run_id", "goal_id"})
        ref = self._ref(value)
        snapshot = self._goal_snapshot(ref, value["parent_run_id"], value["goal_id"])
        goal = self._active_goals.get(snapshot["goal_id"])
        accepted = False
        if goal is not None:
            handle = self._handles.get(goal.parent_run_id)
            accepted = handle.cancel().accepted if handle else False
            if accepted:
                goal.status = "cancelling"
                self.store.set_run_status(ref, goal.parent_run_id, "cancelling")
            goal.changed.set()
        return {"goal_id": snapshot["goal_id"], "accepted": accepted,
                "settled": snapshot["settled"]}

    async def steer_delegation(self, value):
        _params(value, _BASE | {"child_run_id", "request_id", "message"},
                {"session_id", "parent_run_id", "goal_id", "child_run_id", "request_id", "message"})
        ref = self._ref(value)
        snapshot = self._goal_snapshot(ref, value["parent_run_id"], value["goal_id"])
        matches = [row for row in snapshot["children"] if row["run_id"] == value["child_run_id"]]
        if len(matches) != 1:
            raise RpcError(-32012, "El hijo no pertenece a este objetivo.")
        return await self.steer_run({
            "session_id": matches[0]["session_id"], "temporary": ref.temporary,
            "run_id": value["child_run_id"], "request_id": value["request_id"],
            "message": value["message"]})

    async def steer_run(self, value, *, assert_dispatch_current=None, provenance=None):
        _params(value, {"session_id", "temporary", "run_id", "request_id", "message"},
                {"session_id", "run_id", "request_id", "message"})
        ref = self._ref(value)
        run_id, identity = _identity(value["run_id"]), _identity(value["request_id"])
        message = _text(value["message"], 8000)
        digest = hashlib.sha256(message.encode()).hexdigest()
        events, after = [], 0
        while True:
            page = self.store.list_events(ref, run_id, after=after, limit=500)
            events.extend(page)
            if len(page) < 500:
                break
            after = page[-1].sequence
        for row in events:
            payload = json.loads(row.payload_json)
            if row.kind == "steering.intent" and payload.get("request_id") == identity:
                if payload.get("message_sha256") != digest:
                    raise RpcError(-32012, "La corrección ya corresponde a otro texto.")
                return {"run_id": run_id, "request_id": identity, "status": "unknown",
                        "permits_replay": False}
        handle = self._handles.get(run_id)
        session = self.store.get_session(ref)
        if (handle is None or self._refs.get(run_id) != ref
                or handle.phase is not RunPhase.RUNNING or handle._cancellation.is_set()):
            raise RpcError(-32011, "La ejecución no admite una corrección ahora.")
        self._assert_run_client(run_id)
        epoch = self._provider_epochs[run_id]
        self.provider_choice.assert_current(epoch)
        thread = session.provider_thread_id
        turn = self.provider.active_turn_id(thread) if thread and hasattr(
            self.provider, "active_turn_id") else None
        if not turn or not hasattr(self.provider, "steer"):
            raise RpcError(-32011, "El proveedor no tiene un turno activo para corregir.")
        if assert_dispatch_current is not None:
            assert_dispatch_current()
        self.store.append_event(ref, run_id, "steering.intent", {
            "request_id": identity, "message_sha256": digest, "message": message,
            "thread_id": thread, "turn_id": turn, "permits_replay": False,
            **({"session_send": provenance} if provenance is not None else {})})
        status = "unknown"
        token = self._provider_context.set(epoch)
        client_token = authenticated_client.set(self._run_clients.get(run_id))
        dispatch_token = self._provider_steer_guard.set(assert_dispatch_current)
        try:
            if assert_dispatch_current is not None:
                assert_dispatch_current()
            result = await self.provider.steer(thread, turn, message, request_id=identity)
            if result == {"turn_id": turn, "accepted": True}:
                status = "accepted"
        except Exception:
            pass
        finally:
            self._provider_steer_guard.reset(dispatch_token)
            authenticated_client.reset(client_token)
            self._provider_context.reset(token)
        # A model can finish while the ACK is in flight. Its immutable terminal
        # receipt stays untouched; the retained intent is then conservatively unknown.
        try:
            self.store.append_event(ref, run_id, "steering.receipt", {
                "request_id": identity, "status": status, "permits_replay": False})
        except StateError:
            status = "unknown"
        return {"run_id": run_id, "request_id": identity, "status": status,
                "permits_replay": False}

    async def enqueue_run(self, value):
        _params(value, {"session_id", "temporary", "request_id", "message"},
                {"session_id", "request_id", "message"})
        ref = self._ref(value)
        _identity(value["request_id"])
        _text(value["message"], 32000)
        try:
            self.store.get_run(ref, value["request_id"])
            existing = True
        except StateError as error:
            if error.code != "run_not_found":
                raise
            existing = False
        caller = authenticated_client.get()
        predecessors = [identity for identity, previous in self._refs.items()
                        if previous == ref and not self._parallel_background(identity, caller)]
        active = [handle for identity, handle in self._handles.items()
                  if self._refs.get(identity) == ref and handle.phase is RunPhase.QUEUED]
        if len(active) >= 4 or len(self._handles) >= 32:
            raise RpcError(-32011, "La cola está llena; espera o cancela una entrada.")
        token = self._allow_enqueue.set(True)
        try:
            result = await self.start_run(dict(value))
            if not existing:
                try:
                    self.store.append_event(ref, result["run_id"], "queue.enqueued", {
                        "predecessors": predecessors, "permits_replay": False})
                except BaseException:
                    handle = self._handles.get(result["run_id"])
                    if handle is not None:
                        handle.cancel()
                    self._closing = True
                    raise
            return result
        finally:
            self._allow_enqueue.reset(token)

    async def before_run_start(self, context):
        """A queued successor waits for durable settlement, not just a Runtime ACK."""
        ref = self._refs[context.run_id]
        dependencies = []
        for event in self.store.list_events(ref, context.run_id, limit=500):
            if event.kind == "queue.enqueued":
                dependencies.extend(json.loads(event.payload_json)["predecessors"])
        for identity, previous_ref in tuple(self._refs.items()):
            if identity == context.run_id:
                break
            if (previous_ref != ref
                    or self._parallel_background(identity, self._run_clients.get(context.run_id))):
                continue
            dependencies.append(identity)
        for identity in dict.fromkeys(dependencies):
            try:
                previous = self._handles.get(identity)
                if previous is not None:
                    await previous.await_settled()
                observer = self._settlers.get(identity)
                if observer is not None:
                    await asyncio.shield(observer)
            except Exception:
                self.store.append_event(ref, context.run_id, "queue.blocked", {
                    "reason": "queued_predecessor_cleanup_unconfirmed",
                    "predecessor_run_id": identity,
                    "predecessor_receipt_sha256": None, "permits_replay": False})
                raise StateError("queued_predecessor_cleanup_unconfirmed") from None
            reason = None
            try:
                record = self.store.get_run(ref, identity)
                receipt = json.loads(record.receipt_json) if record.receipt_json else None
                if record.status not in _TERMINAL or not isinstance(receipt, dict):
                    reason = "queued_predecessor_unsettled"
                elif record.outcome == "unknown" or any(
                        row.get("effect_status") == "unknown"
                        for row in receipt.get("action_receipts", []) if isinstance(row, dict)):
                    reason = "queued_predecessor_unknown"
            except StateError:
                reason = "queued_predecessor_missing"
                record = None
            if reason:
                self.store.append_event(ref, context.run_id, "queue.blocked", {
                    "reason": reason, "predecessor_run_id": identity,
                    "predecessor_receipt_sha256": hashlib.sha256(
                        record.receipt_json.encode()).hexdigest() if record and record.receipt_json
                        else None, "permits_replay": False})
                raise StateError(reason)
        self.native_broker.assert_settled(ref.session_id)
