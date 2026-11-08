"""One owner-reviewed goal for the current durable Jarvis conversation."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping

from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.state import (
    SESSION_GOAL_MAX_TOKEN_BUDGET,
    SESSION_GOAL_NOTE_BYTES,
    SESSION_GOAL_OBJECTIVE_BYTES,
    SESSION_GOAL_UPDATE_STATUSES,
    StateError,
)
from jarvis_core.tools import ToolError, ToolSpec, check_tool_authority

_CREATE, _GET, _UPDATE = "create_goal", "get_goal", "update_goal"
SESSION_GOAL_TOOL_NAMES = frozenset({_CREATE, _GET, _UPDATE})
SESSION_GOAL_FRESH_APPROVALS = frozenset({_CREATE, _UPDATE})


def session_goal_tools_allowed(service, run_id):
    owner = service._run_clients.get(run_id)
    ref = service._refs.get(run_id)
    if (owner is None or ref is None or ref.temporary or not service.product.enabled
            or run_id in service._delegated_child_runs
            or run_id in service._automation_run_guards
            or run_id in service._telegram_run_context):
        return False
    try:
        service.client_authority.lookup(owner, scope="owner")
        return service.product.binding(owner, ref)["owner_id"] == owner
    except (CoordinationError, StateError, ValueError):
        return False


def _validate(name, arguments):
    def exact(required, optional=()):
        if (not isinstance(arguments, Mapping) or set(required) - arguments.keys()
                or set(arguments) - (set(required) | set(optional))):
            raise ToolError("session_goal_arguments_invalid")

    def text(value, maximum):
        if (not isinstance(value, str) or not value.strip() or "\0" in value
                or len(value.encode()) > maximum):
            raise ToolError("session_goal_arguments_invalid")

    def integer(value, maximum):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ToolError("session_goal_arguments_invalid")

    if name == _GET:
        exact(())
    elif name == _CREATE:
        exact(("objective",), ("token_budget",))
        text(arguments["objective"], SESSION_GOAL_OBJECTIVE_BYTES)
        if arguments.get("token_budget") is not None:
            integer(arguments["token_budget"], SESSION_GOAL_MAX_TOKEN_BUDGET)
    else:
        exact(("expected_revision", "status"), ("note",))
        integer(arguments["expected_revision"], 3)
        status = arguments["status"]
        if status not in SESSION_GOAL_UPDATE_STATUSES:
            raise ToolError("session_goal_arguments_invalid")
        if "note" in arguments or status == "blocked":
            text(arguments.get("note"), SESSION_GOAL_NOTE_BYTES)


class SessionGoalTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return tuple(ToolDefinition(
            name, lambda arguments, name=name: _validate(name, arguments),
            lambda arguments, cancellation, name=name: self.execute(name, arguments, cancellation),
            requires_confirmation=name in SESSION_GOAL_FRESH_APPROVALS,
        ) for name in (_CREATE, _GET, _UPDATE))

    @staticmethod
    def specs():
        return (
            ToolSpec(_CREATE,
                "Registra un objetivo de esta conversación tras una solicitud explícita y "
                "una aprobación nueva del dueño. El presupuesto de tokens es informativo.", {
                    "type": "object", "additionalProperties": False, "required": ["objective"],
                    "properties": {
                        "objective": {"type": "string", "minLength": 1,
                                      "maxLength": SESSION_GOAL_OBJECTIVE_BYTES},
                        "token_budget": {"type": ["integer", "null"], "minimum": 1,
                                         "maximum": SESSION_GOAL_MAX_TOKEN_BUDGET},
                    },
                }),
            ToolSpec(_GET, "Consulta el objetivo vigente de esta conversación.", {
                "type": "object", "additionalProperties": False, "properties": {},
            }),
            ToolSpec(_UPDATE,
                "Solicita al dueño registrar el objetivo como completado o bloqueado. Usa la "
                "revisión actual. Marca completo si el trabajo requerido se verificó. Para "
                "bloqueado explica el impedimento que persiste tras al menos tres turnos.", {
                    "type": "object", "additionalProperties": False,
                    "required": ["expected_revision", "status"],
                    "properties": {
                        "expected_revision": {"type": "integer", "minimum": 1, "maximum": 3},
                        "status": {"type": "string", "enum": list(SESSION_GOAL_UPDATE_STATUSES)},
                        "note": {"type": "string", "minLength": 1,
                                 "maxLength": SESSION_GOAL_NOTE_BYTES},
                    },
                }),
        )

    async def execute(self, name, arguments, cancellation):
        _validate(name, arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        service = self.service
        try:
            operation, _ = service._model_control_scope(name)
            if not session_goal_tools_allowed(service, operation.run_id):
                raise ToolError("session_goal_owner_required")
            ref = service._refs[operation.run_id]
            if name in SESSION_GOAL_FRESH_APPROVALS:
                check_tool_authority(name, arguments, commit=True)
            if name == _CREATE:
                goal = service.store.create_session_goal(ref, operation.run_id, **arguments)
            elif name == _UPDATE:
                goal = service.store.update_session_goal(ref, operation.run_id, **arguments)
            else:
                goal = service.store.get_session_goal(ref)
        except StateError as error:
            uncertain = error.code == "state_unavailable" and name in SESSION_GOAL_FRESH_APPROVALS
            return ToolResult(name, False, False, error=error.code,
                              effect_status="unknown" if uncertain else "known")
        except ValueError:
            return ToolResult(name, False, False, error="session_goal_scope_unavailable")
        if goal is not None:
            goal = {**goal, "tokens_used": None, "budget_enforced": False}
        return ToolResult(name, True, True, output=json.dumps({"goal": goal}, ensure_ascii=False))
