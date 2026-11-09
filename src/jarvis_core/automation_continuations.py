"""Owner-approved continuation of the current private conversation."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass

from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scheduler import (
    CONTINUATION_MAX_DELAY,
    CONTINUATION_MIN_DELAY,
    ContinuationTarget,
    JobOccurrence,
    SchedulerError,
    ScheduleSpec,
    continuation_delay,
)
from jarvis_core.state import StateError
from jarvis_core.tools import ToolError, ToolSpec, check_tool_authority

AUTOMATIONS_TOOL = "automations"
_SCHEDULE = "schedule_continuation"
_REARM = "next_check"
_COMMON = {
    "action": {"type": "string", "enum": [_SCHEDULE, _REARM]},
    "delay_seconds": {"type": "integer", "minimum": CONTINUATION_MIN_DELAY,
                      "maximum": CONTINUATION_MAX_DELAY},
}
_FIELDS = {
    _SCHEDULE: {"title": {"type": "string", "minLength": 1, "maxLength": 512},
                "prompt": {"type": "string", "minLength": 1, "maxLength": 8000}},
    _REARM: {"schedule_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
             "expected_revision": {"type": "integer", "minimum": 1, "maximum": 2**52 - 1}},
}


def _schema(action=None):
    properties = dict(_COMMON)
    if action is None:
        properties.update(_FIELDS[_SCHEDULE] | _FIELDS[_REARM])
    else:
        properties["action"] = {"type": "string", "enum": [action]}
        properties.update(_FIELDS[action])
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": sorted(properties if action else _COMMON)}


def _validate(arguments):
    action = arguments.get("action") if isinstance(arguments, Mapping) else None
    if not isinstance(action, str) or action not in _FIELDS or set(arguments) != set(
            _COMMON.keys() | _FIELDS[action].keys()):
        raise ToolError("automation_arguments_invalid")
    continuation_delay(arguments["delay_seconds"])
    if action == _REARM:
        identity, revision = arguments["schedule_id"], arguments["expected_revision"]
        if (not isinstance(identity, str) or len(identity) != 32
                or any(char not in "0123456789abcdef" for char in identity)
                or type(revision) is not int or not 1 <= revision < 2**52):
            raise ToolError("automation_arguments_invalid")
    else:
        for field, spec in _FIELDS[_SCHEDULE].items():
            value = arguments[field]
            if (not isinstance(value, str) or not value.strip() or "\0" in value
                    or len(value.encode()) > spec["maxLength"]):
                raise ToolError("automation_arguments_invalid")


@dataclass
class ContinuationRun:
    occurrence: JobOccurrence
    rearm_after: int | None = None
    approval_version: int | None = None


class AutomationContinuationTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (ToolDefinition(AUTOMATIONS_TOOL, _validate, self.execute, True),)

    @staticmethod
    def specs():
        return (ToolSpec(AUTOMATIONS_TOOL, "Programa una continuación privada revisada.",
                         _schema()),)

    def _action(self, run_id):
        service = self.service
        if (service._closing or service._maintenance or not service.scheduler.running
                or service.scheduler.suspended or service._run_clients.get(run_id) is None
                or service._run_clients[run_id] != service.scheduler.continuation_owner):
            return None
        if run_id in service._continuation_runs:
            return _REARM
        return _SCHEDULE if service._delegation_wait_allowed(run_id) else None

    def for_run(self, run_id, spec):
        action = self._action(run_id)
        if action is None:
            return None
        if action == _REARM:
            job = self.service._continuation_runs[run_id].occurrence
            description = (
                f"Propón con next_check otro vencimiento para esta misma tarea {job.schedule_id} "
                f"(expected_revision={job.schedule_revision}). Requiere una aprobación nueva. "
                "Se aplicará después de un cierre satisfactorio y conservará el chat y el prompt."
            )
        else:
            description = (
                "Programa con schedule_continuation un turno futuro en este chat privado. "
                "El dueño revisará el título, el prompt y la demora. La aprobación de programar "
                "el turno no autoriza herramientas en el turno futuro."
            )
        return {**spec, "description": description, "inputSchema": _schema(action)}

    async def execute(self, arguments, cancellation):
        _validate(arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        service = self.service
        try:
            operation, _ = service._model_control_scope(AUTOMATIONS_TOOL)
            run_id = operation.run_id
            if arguments["action"] != self._action(run_id):
                raise ValueError("automation_scope_unavailable")
            if arguments["action"] == _REARM:
                current = service._continuation_runs[run_id]
                job = current.occurrence
                if (arguments["schedule_id"] != job.schedule_id
                        or arguments["expected_revision"] != job.schedule_revision
                        or current.rearm_after is not None):
                    return ToolResult(AUTOMATIONS_TOOL, False, False,
                                      error="automation_next_check_conflict")
                check_tool_authority(AUTOMATIONS_TOOL, arguments, commit=True)
                current.approval_version = service.authority.session_revocation_version(
                    operation.session_id)
                current.rearm_after = arguments["delay_seconds"]
                return ToolResult(AUTOMATIONS_TOOL, True, False, output=json.dumps({
                    "schedule_id": job.schedule_id, "status": "proposed",
                    "delay_seconds": current.rearm_after,
                }))
            ref = service._refs[run_id]
            owner = service._run_clients[run_id]
            session = service.store.get_session(ref)
            binding = service.product.binding(owner, ref)
            workspace = service.bind_product_workspace(owner, ref)
            if session.archived or workspace is None:
                raise ValueError("automation_scope_unavailable")
            target = ContinuationTarget(ref.session_id, owner, binding["workspace_id"],
                                        binding["security_generation"],
                                        service.agent_profiles.get(session.agent_id).revision)
            due = service.schedule_store.clock() + arguments["delay_seconds"]
            rule = ScheduleSpec("once", at=due, continuation=target)
            check_tool_authority(AUTOMATIONS_TOOL, arguments, commit=True)
            row = service._create_schedule_record(arguments["title"], arguments["prompt"],
                                                  session.agent_id, workspace.workspace_id, rule,
                                                  enabled=True)
        except SchedulerError as error:
            uncertain = error.code == "scheduler_unavailable"
            return ToolResult(AUTOMATIONS_TOOL, False, False, error=error.code,
                              effect_status="unknown" if uncertain else "known")
        except RpcError as error:
            code = ("automation_capacity_exceeded" if error.code == -32033
                    else "automation_scope_unavailable")
            return ToolResult(AUTOMATIONS_TOOL, False, False, error=code)
        except (StateError, ToolError, ValueError):
            return ToolResult(AUTOMATIONS_TOOL, False, False, error="automation_scope_unavailable")
        return ToolResult(AUTOMATIONS_TOOL, True, True, output=json.dumps({"schedule": {
            "schedule_id": row.schedule_id, "revision": row.revision,
            "next_at": row.next_at, "enabled": row.enabled, "spec": {"kind": row.spec.kind},
        }}))
