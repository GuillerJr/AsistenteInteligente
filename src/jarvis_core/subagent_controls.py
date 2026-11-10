"""Review and control direct children from their private source chat."""

from __future__ import annotations

import asyncio
import json

from jarvis_core.delegation import _TERMINAL, _digest, _identity, _integer, _params, _text
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import RunPhase, ToolDefinition, ToolResult
from jarvis_core.state import SessionRef, StateError
from jarvis_core.tools import (
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)

SUBAGENTS_TOOL = "subagents"
_BASE = {"action", "parent_run_id", "goal_id"}
_CHILD = _BASE | {"child_run_id"}
_STEER = _CHILD | {"message", "expected_turn_sha256"}
_WAIT_MAX = 25
_ID = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
_SHA = {"type": "string", "pattern": "^[a-f0-9]{64}$"}


def _validate(arguments):
    _params(arguments, _STEER | {"timeout_seconds"}, _BASE)
    action = arguments["action"]
    if action == "list":
        _params(arguments, _BASE, _BASE)
    elif action == "wait":
        _params(arguments, _CHILD | {"timeout_seconds"}, _CHILD)
        _integer(arguments.get("timeout_seconds", 15), 0, _WAIT_MAX)
    elif action == "stop":
        _params(arguments, _CHILD, _CHILD)
    elif action == "steer":
        _params(arguments, _STEER, _STEER)
        _text(arguments["message"], 8000)
        digest = arguments["expected_turn_sha256"]
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)):
            raise ToolError("subagent_turn_invalid")
    else:
        raise ToolError("subagent_action_invalid")
    for key in ("parent_run_id", "goal_id", "child_run_id"):
        if key in arguments:
            _identity(arguments[key])


class SubagentControls:
    def __init__(self, service):
        self.service = service

    def definition(self):
        return ToolDefinition(SUBAGENTS_TOOL, _validate, self.execute, True)

    @staticmethod
    def spec():
        return ToolSpec(
            SUBAGENTS_TOOL,
            "Controla hijos directos de un objetivo ya delegado en este chat privado. "
            "Cada operación necesita una nueva aprobación. list devuelve identidades y estado "
            "sin tareas ni respuestas. wait consulta o espera sólo al hijo indicado "
            "(0 a 25 segundos) y no lo cancela. stop solicita cancelar ese hijo y sus "
            "descendientes. steer añade message al turno activo y exige expected_turn_sha256 "
            "obtenido de list. El acuse de steer no acredita una respuesta del hijo.",
            {"type": "object", "additionalProperties": False, "required": sorted(_BASE),
             "properties": {"action": {"type": "string",
                                       "enum": ["list", "wait", "steer", "stop"]},
                            "parent_run_id": _ID, "goal_id": _ID, "child_run_id": _ID,
                            "message": {"type": "string", "minLength": 1, "maxLength": 8000},
                            "expected_turn_sha256": _SHA,
                            "timeout_seconds": {"type": "integer", "minimum": 0,
                                                "maximum": _WAIT_MAX}}},
        )

    def _scope(self, arguments):
        service = self.service
        operation, handle = service._model_control_scope(SUBAGENTS_TOOL)
        if handle.phase is not RunPhase.RUNNING or handle._cancellation.is_set():
            raise ToolError("subagent_source_inactive")
        ref = service._refs[operation.run_id]
        parent, goal = arguments["parent_run_id"], arguments["goal_id"]
        service._assert_wait_scope(operation.run_id, ref, parent, goal)
        owner = service._run_clients[operation.run_id]
        rows = []
        for kind, row in service._goal_events(ref, parent):
            if kind != "coordination.child" or row.get("goal_id") != goal:
                continue
            child = SessionRef(row["session_id"], ref.temporary)
            binding = service.product.binding(owner, child)
            session = service.store.get_session(child)
            if (binding["members"] or session.archived
                    or session.parent_session_id != ref.session_id
                    or session.agent_id != row["agent_id"] or child in service._retiring_sessions):
                raise ToolError("subagent_child_scope_changed")
            rows.append(row)
        return operation, ref, rows

    def _turn_sha(self, ref, run_id, handle):
        provider = self.service.provider
        if (handle is None or handle.phase is not RunPhase.RUNNING or handle._cancellation.is_set()
                or not hasattr(provider, "active_turn_id") or not hasattr(provider, "steer")):
            return None
        thread = self.service.store.get_session(ref).provider_thread_id
        turn = provider.active_turn_id(thread) if thread else None
        return _digest([run_id, thread, turn]) if turn else None

    def _metadata(self, row):
        service = self.service
        ref, run_id = SessionRef(row["session_id"]), row["run_id"]
        record = service.store.get_run(ref, run_id)
        handle = service._handles.get(run_id)
        return {key: row[key] for key in ("index", "agent_id", "agent_revision", "run_id")} | {
            "status": record.status,
            "phase": handle.phase.value if handle else "settled",
            "outcome": record.outcome,
            "settled": record.status in _TERMINAL and record.receipt_json is not None,
            "turn_sha256": self._turn_sha(ref, run_id, handle),
        }

    @staticmethod
    def _select(rows, arguments):
        matches = [row for row in rows if row["run_id"] == arguments["child_run_id"]]
        if len(matches) != 1:
            raise ToolError("subagent_child_unavailable")
        return matches[0]

    def _live_child(self, arguments):
        service = self.service
        operation, origin, rows = self._scope(arguments)
        row = self._select(rows, arguments)
        goal = service._active_goals.get(arguments["goal_id"])
        parent = service._handles.get(arguments["parent_run_id"])
        ref, run_id = SessionRef(row["session_id"]), row["run_id"]
        handle = service._handles.get(run_id)
        if (goal is None or goal.ref != origin or goal.parent_run_id != arguments["parent_run_id"]
                or goal.status != "running" or parent is None or parent._cancellation.is_set()
                or asyncio.get_running_loop().time() >= goal.deadline
                or service._delegated_child_runs.get(run_id) is not goal
                or service._refs.get(run_id) != ref
                or service._run_clients.get(run_id) != service._run_clients[operation.run_id]
                or handle is None or handle._cancellation.is_set()
                or handle.phase in {RunPhase.CLEANING, RunPhase.SETTLED}):
            raise ToolError("subagent_child_inactive")
        service._assert_run_client(parent.run_id)
        service._assert_run_client(run_id)
        if (arguments["action"] == "steer" and self._turn_sha(ref, run_id, handle)
                != arguments["expected_turn_sha256"]):
            raise ToolError("subagent_turn_changed")
        return ref, handle

    async def execute(self, arguments, cancellation):
        service = self.service
        check_tool_authority(SUBAGENTS_TOOL, arguments)
        action = arguments["action"]
        result = {key: arguments[key] for key in _BASE}
        result["permits_replay"] = False
        try:
            operation, _, rows = self._scope(arguments)
            if action == "list":
                check_tool_authority(SUBAGENTS_TOOL, arguments, commit=True)
                result["children"] = [self._metadata(row) for row in rows]
            elif action == "wait":
                row = self._select(rows, arguments)
                handle = service._handles.get(row["run_id"])
                timeout = arguments.get("timeout_seconds", 15)
                timed_out = False
                if handle is not None and timeout:
                    try:
                        async with asyncio.timeout(timeout):
                            await service._await_run_receipt(SessionRef(row["session_id"]), handle)
                    except TimeoutError:
                        timed_out = True
                if cancellation.is_set():
                    raise asyncio.CancelledError
                check_tool_authority(SUBAGENTS_TOOL, arguments, commit=True)
                _, _, rows = self._scope(arguments)
                child = self._metadata(self._select(rows, arguments))
                result.update(child=child, timed_out=timed_out and not child["settled"])
            else:
                ref, handle = self._live_child(arguments)
                check_tool_authority(SUBAGENTS_TOOL, arguments, commit=True)
                result["child_run_id"] = handle.run_id
                if action == "stop":
                    try:
                        stopped = await service.cancel_run({"session_id": ref.session_id,
                                                            "run_id": handle.run_id})
                    except (RpcError, StateError, ValueError):
                        if not handle._cancellation.is_set():
                            raise
                        result["status"] = "unknown"
                        return ToolResult(SUBAGENTS_TOOL, False, False,
                                          output=json.dumps(result),
                                          error="subagent_cancellation_unconfirmed",
                                          effect_status="unknown")
                    if not stopped["accepted"]:
                        raise ToolError("subagent_child_inactive")
                    result["status"] = "cancellation_requested"
                else:
                    def guard():
                        revalidate_committed_tool_authority(SUBAGENTS_TOOL, arguments)
                        self._live_child(arguments)

                    steered = await service.steer_run({
                        "session_id": ref.session_id, "run_id": handle.run_id,
                        "request_id": operation.operation_id, "message": arguments["message"],
                    }, assert_dispatch_current=guard)
                    result.update(status=steered["status"], reply_attributed_to_steering=False)
                    if steered["status"] != "accepted":
                        return ToolResult(SUBAGENTS_TOOL, False, False,
                                          output=json.dumps(result),
                                          error="subagent_steering_unconfirmed",
                                          effect_status="unknown")
        except (RpcError, StateError, ValueError):
            return ToolResult(SUBAGENTS_TOOL, False, False, error="subagent_control_unavailable")
        return ToolResult(SUBAGENTS_TOOL, True, True, output=json.dumps(result))
