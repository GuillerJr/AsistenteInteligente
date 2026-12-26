"""Reviewed schedules bound to the current private conversation."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from jarvis_core.automation_flows import AutomationFlowError, chat_steps
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scheduler import (
    CONTINUATION_MAX_DELAY,
    CONTINUATION_MIN_DELAY,
    ContinuationTarget,
    JobOccurrence,
    RecurringChatTarget,
    SchedulerError,
    ScheduleSpec,
    continuation_delay,
)
from jarvis_core.state import StateError
from jarvis_core.tools import ToolError, ToolSpec, check_tool_authority

AUTOMATIONS_TOOL = "automations"
# One page contains up to eight plans or ten occurrence records.
AUTOMATION_RECEIPT_BYTES = 4096
_SCHEDULE = "schedule_continuation"
_REARM = "next_check"
_READ = {"status", "list", "get", "runs", "flow_list", "flow_get"}
_TARGET = {"schedule_id", "expected_revision", "expected_title"}
_FLOW = {"flow_id", "expected_revision", "expected_title"}
_JOB = {"title", "prompt", "kind", "enabled"}
_FIELDS = {
    _SCHEDULE: {"title", "prompt", "delay_seconds"},
    _REARM: {"schedule_id", "expected_revision", "delay_seconds"},
    "status": set(), "list": set(), "get": {"schedule_id"}, "runs": {"schedule_id"},
    "add": _JOB, "update": _TARGET | _JOB, "pause": _TARGET, "remove": _TARGET,
    "resume": _TARGET | {"expected_prompt"}, "run": _TARGET | {"expected_prompt"},
    "flow_list": set(), "flow_get": {"flow_id"},
    "flow_create": {"title", "steps", "enabled"}, "flow_update": _FLOW | {"steps"},
    "flow_pause": _FLOW, "flow_resume": _FLOW | {"steps"}, "flow_cancel": _FLOW,
}
_TIMING = {"once": {"delay_seconds"}, "interval": {"interval_seconds"},
           "daily": {"local_time", "timezone"}, "cron": {"cron_expression", "timezone"}}
_MANUAL = [action for action in _FIELDS if action != _REARM]
_PROPERTIES = {
    "title": {"type": "string", "maxLength": 512},
    "prompt": {"type": "string", "maxLength": 8000},
    "expected_title": {"type": "string", "maxLength": 512},
    "expected_prompt": {"type": "string", "maxLength": 8000},
    "kind": {"type": "string", "enum": list(_TIMING)},
    "enabled": {"type": "boolean"},
    "schedule_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
    "flow_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
    "steps": {"type": "array", "minItems": 2, "maxItems": 16,
              "items": {"type": "object", "required": ["prompt", "pause_after"],
                        "additionalProperties": False, "properties": {
                            "prompt": {"type": "string", "minLength": 1, "maxLength": 8000},
                            "pause_after": {"type": "boolean"}}}},
    "expected_revision": {"type": "integer", "minimum": 1, "maximum": 2**52 - 1},
    "delay_seconds": {"type": "integer", "minimum": CONTINUATION_MIN_DELAY,
                      "maximum": CONTINUATION_MAX_DELAY},
    "interval_seconds": {"type": "integer", "minimum": 60, "maximum": 31536000},
    "local_time": {"type": "string", "description": "HH:mm"},
    "timezone": {"type": "string", "description": "Zona IANA"},
    "cron_expression": {"type": "string", "description": "Cinco campos"},
    "offset": {"type": "integer", "minimum": 0, "maximum": 4096},
}


def _schema(action=None):
    actions = [_REARM] if action == _REARM else (_MANUAL if action else list(_FIELDS))
    fields = sorted(_FIELDS[_REARM] if action == _REARM else _PROPERTIES)
    properties = {"action": {"type": "string", "enum": actions},
                  **{key: _PROPERTIES[key] for key in fields}}
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": sorted(properties) if action == _REARM else ["action"]}


def _validate(arguments):
    action = arguments.get("action") if isinstance(arguments, Mapping) else None
    if not isinstance(action, str) or action not in _FIELDS:
        raise ToolError("automation_arguments_invalid")
    fields = _FIELDS[action] | {"action"}
    if action in {"add", "update"}:
        kind = arguments.get("kind")
        if not isinstance(kind, str) or kind not in _TIMING:
            raise ToolError("automation_arguments_invalid")
        fields |= _TIMING[kind]
    if action in {"list", "runs", "flow_list"} and "offset" in arguments:
        fields.add("offset")
    if set(arguments) != fields:
        raise ToolError("automation_arguments_invalid")
    for key in fields - {"action"}:
        spec, value = _PROPERTIES[key], arguments[key]
        if spec["type"] == "integer":
            valid = type(value) is int and spec["minimum"] <= value <= spec["maximum"]
        elif spec["type"] == "boolean":
            valid = type(value) is bool
        elif key == "steps":
            if (not isinstance(value, (list, tuple)) or not 2 <= len(value) <= 16
                    or not all(isinstance(item, Mapping) for item in value)):
                raise ToolError("automation_steps_invalid")
            try:
                chat_steps([dict(item) for item in value])
            except AutomationFlowError:
                raise ToolError("automation_steps_invalid") from None
            continue
        elif key in {"schedule_id", "flow_id"}:
            valid = isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value)
        else:
            valid = (isinstance(value, str) and value.strip() and "\0" not in value
                     and len(value.encode()) <= spec.get("maxLength", 256))
        if not valid:
            raise ToolError("automation_arguments_invalid")
    if "delay_seconds" in arguments:
        continuation_delay(arguments["delay_seconds"])
    if "kind" in arguments and arguments["kind"] != "once":
        try:
            _rule(arguments)
        except SchedulerError as error:
            raise ToolError(error.code) from None


def _rule(arguments, *, target=None, now=None):
    kind = arguments.get("kind", "once")
    if kind == "once":
        return ScheduleSpec(kind, at=now + arguments["delay_seconds"], continuation=target)
    return ScheduleSpec(kind, **{key: arguments[key] for key in _TIMING[kind]},
                        continuation=target)


def _summary(row, *, detail=False):
    result = {"schedule_id": row.schedule_id, "revision": row.revision,
              "title": row.title, "enabled": row.enabled, "next_at": row.next_at,
              "spec": {k: v for k, v in asdict(row.spec).items()
                       if k != "continuation" and v is not None}}
    if detail:
        result["prompt"] = row.prompt
    return result


def _result(**payload):
    return ToolResult(AUTOMATIONS_TOOL, True, True, output=json.dumps(payload, ensure_ascii=False))


def automation_receipt_summary(payload: dict) -> dict:
    """Keep plan identity and progress without persisting titles or step instructions."""
    result = {key: payload[key] for key in (
        "runner_active", "next_offset", "active", "total", "enabled", "removed",
        "occurrence_id", "schedule_id", "status", "permits_replay", "delay_seconds",
    ) if key in payload}

    def project(row, fields):
        return {key: row[key] for key in fields if key in row}

    for kind, fields in (
        ("flow", ("flow_id", "revision", "status", "outcome", "cursor", "step_count",
                  "expires_at", "error_code")),
        ("schedule", ("schedule_id", "revision", "enabled", "next_at")),
    ):
        if kind in payload:
            result[kind] = project(payload[kind], fields)
        page = kind + "s"
        if page in payload:
            result[page] = [project(row, fields) for row in payload[page]]
    if "runs" in payload:
        fields = ("occurrence_id", "schedule_revision", "scheduled_at", "status",
                  "outcome", "error_code", "run_id")
        result["runs"] = [project(row, fields) for row in payload["runs"]]
    return result


@dataclass
class ContinuationRun:
    occurrence: JobOccurrence
    single_use: bool = True
    rearm_after: int | None = None
    approval_version: int | None = None


class AutomationContinuationTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (ToolDefinition(AUTOMATIONS_TOOL, _validate, self.execute, True,
                               confirmation_predicate=lambda args: args["action"] not in _READ),)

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
            return _REARM if service._continuation_runs[run_id].single_use else None
        if (not service._delegation_wait_allowed(run_id)
                or run_id in service.session_sends.steered_runs
                or service.telegram_uses_session(service._refs[run_id])):
            return None
        return _SCHEDULE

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
                "Solo tareas de este chat. status, list, get y runs consultan sin modificar. "
                "get y runs requieren schedule_id. list y runs admiten offset. "
                "schedule_continuation programa una vez con title, prompt y delay_seconds. "
                "add/update indican title, prompt, enabled y kind: once con delay_seconds, "
                "interval con interval_seconds, daily con local_time y timezone o cron con "
                "cron_expression y timezone. Cada cambio exige aprobación. Para update, "
                "pause, resume, run o remove usa schedule_id, expected_revision y expected_title "
                "exactos de get. run y resume requieren también expected_prompt. run adelanta "
                "la tarea única o añade una ejecución de la periódica. Nunca concede permisos."
                " Para secuencias usa flow_create con title, enabled y steps (2 a 16 objetos con "
                "prompt y pause_after, máximo total 8000 bytes, último pause_after false). "
                "flow_list y flow_get con flow_id consultan secuencias del chat. flow_pause, "
                "flow_cancel, flow_update y flow_resume exigen flow_id, expected_revision y "
                "expected_title de flow_get. Para editar en pausa envía los steps y conserva "
                "los completados. Para reanudar repite los steps exactos. Iniciar o reanudar "
                "requiere el motor de eventos activo y una aprobación nueva."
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
            mode = self._action(run_id)
            action = arguments["action"]
            if mode is None or (action == _REARM) != (mode == _REARM):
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
            if action.startswith("flow_"):
                return self._flow(arguments, operation, session.agent_id, workspace.workspace_id,
                                  target)
            recurring = RecurringChatTarget(**asdict(target))
            return self._manage(arguments, operation, session.agent_id, workspace.workspace_id,
                                target, recurring)
        except PrivateJsonError:
            return ToolResult(AUTOMATIONS_TOOL, False, False, error="automation_store_unavailable",
                              effect_status="unknown")
        except (SchedulerError, AutomationFlowError) as error:
            uncertain = error.code == "scheduler_unavailable"
            return ToolResult(AUTOMATIONS_TOOL, False, False, error=error.code,
                              effect_status="unknown" if uncertain else "known")
        except RpcError as error:
            code = ("automation_capacity_exceeded" if error.code == -32033
                    else "automation_scope_unavailable")
            return ToolResult(AUTOMATIONS_TOOL, False, False, error=code)
        except (StateError, ToolError, ValueError):
            return ToolResult(AUTOMATIONS_TOOL, False, False, error="automation_scope_unavailable")

    def _flow(self, args, operation, agent, workspace, target):
        service, action = self.service, args["action"]
        store = service.automation_flows
        scope = asdict(target), agent, workspace

        def visible(row):
            return row["source"] == "chat" and (
                row["payload"], row["agent_id"], row["workspace_id"]) == scope

        def summary(row):
            keys = ("flow_id", "revision", "title", "status", "outcome", "cursor",
                    "expires_at", "error_code")
            return {key: row[key] for key in keys} | {"step_count": len(row["steps"])}

        ready = service.automation_runner.running and service._automation_runner_owner == (
            target.owner_id)
        if action == "flow_list":
            offset = args.get("offset", 0)
            rows = [r for r in reversed(store.list_flows()) if visible(r)]
            return _result(flows=[summary(r) for r in rows[offset:offset + 8]],
                           next_offset=offset + 8 if len(rows) > offset + 8 else None,
                           runner_active=ready)

        steps = [dict(item) for item in args["steps"]] if "steps" in args else None
        if action != "flow_create":
            row = store.get_flow(args["flow_id"])
            if not visible(row):
                raise AutomationFlowError("automation_not_found")
            if action == "flow_get":
                return _result(flow={**summary(row), "steps": row["steps"],
                                     "receipts": row["receipts"]}, runner_active=ready)
            if (row["revision"] != args["expected_revision"]
                    or row["title"] != args["expected_title"]):
                raise AutomationFlowError("automation_revision_conflict")
        if not ready and (action == "flow_resume" or args.get("enabled")):
            raise AutomationFlowError("automation_runner_not_active")
        check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
        activation = {"run_id": operation.run_id, "operation_id": operation.operation_id}
        if action == "flow_create":
            result = store.create_chat_flow(
                title=args["title"], agent_id=agent, workspace_id=workspace, steps=steps,
                target=scope[0], enabled=args["enabled"], activation=activation)
        else:
            result = store.control_chat_flow(
                args["flow_id"], args["expected_revision"], action.removeprefix("flow_"),
                chat=scope, steps=steps, activation=activation if action == "flow_resume" else None)
        service.automation_runner.wake()
        return _result(flow=summary(result))

    def _manage(self, args, operation, agent, workspace, target, recurring):
        service, action = self.service, args["action"]
        store = service.schedule_store

        def visible(row):
            return (row.spec.continuation in (target, recurring)
                    and row.agent_id == agent and row.workspace_id == workspace)

        offset = args.get("offset", 0)
        if action in {"list", "status"}:
            rows = [row for row in store.list(limit=32) if visible(row)]
            if action == "status":
                return _result(active=True, total=len(rows), enabled=sum(r.enabled for r in rows))
            return _result(schedules=[_summary(r) for r in rows[offset:offset+8]],
                           next_offset=offset+8 if len(rows) > offset+8 else None)

        if action in {_SCHEDULE, "add", "update"}:
            grant = target if args.get("kind", "once") == "once" else recurring
            rule = _rule(args, target=grant, now=store.clock())
            if action != "update":
                check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
                row = service._create_schedule_record(args["title"], args["prompt"], agent,
                    workspace, rule, enabled=args.get("enabled", True))
                service.scheduler.wake()
                return _result(schedule=_summary(row))

        row = store.get(args["schedule_id"])
        if not visible(row):
            raise SchedulerError("scheduler_not_found")
        if action == "get":
            return _result(schedule=_summary(row, detail=True))
        if action == "runs":
            history = store.history(row.schedule_id, limit=11, offset=offset)
            fields = ("occurrence_id", "schedule_revision", "scheduled_at", "status",
                      "outcome", "error_code", "run_id")
            return _result(runs=[{k: getattr(r, k) for k in fields} for r in history[:10]],
                           next_offset=offset+10 if len(history) > 10 else None)
        if (row.revision != args["expected_revision"] or args["expected_title"] != row.title
                or ("expected_prompt" in args and args["expected_prompt"] != row.prompt)):
            raise SchedulerError("scheduler_revision_conflict")
        identity = row.schedule_id, row.revision
        if action == "update":
            if row.spec.continuation != grant:
                raise SchedulerError("scheduler_continuation_definition_fixed")
            rows = service._schedule_snapshot()[0]
            for item in rows:
                if item["schedule_id"] == row.schedule_id:
                    item.update(title=args["title"], prompt=args["prompt"], spec=asdict(rule),
                                revision=row.revision+1, next_at=253402214399.0,
                                updated_at=253402214399.0, enabled=args["enabled"])
            service._schedule_wire_budget(rows)
            check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
            changed = store.update(*identity, title=args["title"], prompt=args["prompt"],
                                   spec=rule, enabled=args["enabled"], reviewed_chat=grant)
        elif action == "run":
            check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
            occurrence = store.wake(*identity, event_id=operation.operation_id,
                                    reviewed_chat=row.spec.continuation)
            service.scheduler.wake()
            return _result(occurrence_id=occurrence.occurrence_id, schedule_id=row.schedule_id,
                           status=occurrence.status, permits_replay=False)
        elif action == "remove":
            check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
            if not store.remove(*identity):
                raise SchedulerError("scheduler_not_found")
            service._cancel_schedule_runs(row.schedule_id)
            return _result(removed=row.schedule_id)
        else:
            enable = action == "resume"
            if row.enabled == enable:
                raise SchedulerError("scheduler_revision_conflict")
            check_tool_authority(AUTOMATIONS_TOOL, args, commit=True)
            changed = store.update(*identity, enabled=enable)
            if not enable:
                service._cancel_schedule_runs(row.schedule_id)
        service.scheduler.wake()
        return _result(schedule=_summary(changed))
