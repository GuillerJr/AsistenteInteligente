"""Model entry points for the current Jarvis conversation and its agent."""

from __future__ import annotations

import asyncio
import json

from jsonschema import Draft202012Validator, ValidationError

from jarvis_core.private_json import PrivateJsonError
from jarvis_core.product_interactions import ProductInteractionError
from jarvis_core.profiles import ProfileError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult, current_dispatch_operation
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.skill_workshop import (
    SKILL_WORKSHOP_TOOL,
    WORKSHOP_DESCRIPTION,
    WORKSHOP_READS,
    WORKSHOP_SCHEMA,
    SkillWorkshop,
    validate_workshop,
)
from jarvis_core.skills import SkillError
from jarvis_core.state import SessionRef, StateError
from jarvis_core.tools import (
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)

ID = {"type": "string", "pattern": r"^[0-9a-f]{32}(?![\s\S])"}
SKILL_ID = {"type": "string", "pattern": r"^skill_[0-9a-f]{32}(?![\s\S])"}
HASH = {"type": "string", "pattern": r"^[0-9a-f]{64}(?![\s\S])"}
REVISION = {"type": "integer", "minimum": 1, "maximum": 2**52 - 1}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 16}
CURSOR = {"type": "integer", "minimum": 0, "maximum": 2**52 - 1}


def _string(maximum, *, empty=False):
    return {"type": "string", "maxLength": maximum, "minLength": 0 if empty else 1}


# Scope is always obtained from the dispatched run, never from tool arguments.
_CONTRACTS = {
    "session_status": (
        {"session_id": ID}, (),
        "Consultar estado y metadatos de esta conversación o una hija admitida.",
    ),
    "sessions_list": (
        {"limit": LIMIT}, (),
        "Listar esta conversación y sus hijas visibles en el espacio actual.",
    ),
    "sessions_history": (
        {"session_id": ID, "after": CURSOR, "limit": LIMIT}, (),
        "Leer una página del historial de Jarvis de esta conversación.",
    ),
    "sessions_search": (
        {"session_id": ID, "query": _string(256), "limit": LIMIT}, ("query",),
        "Buscar texto literal entre los últimos 100 mensajes de esta conversación.",
    ),
    "sessions_create": (
        {"title": _string(256)}, ("title",),
        "Crear una conversación hija vacía en el mismo espacio, sin heredar permisos.",
    ),
    "skills_search": (
        {"query": _string(256, empty=True), "limit": LIMIT}, (),
        "Buscar habilidades activadas para el agente de esta conversación.",
    ),
    "skills_read": (
        {"skill_id": SKILL_ID, "revision": REVISION, "sha256": HASH},
        ("skill_id", "revision", "sha256"),
        "Leer el texto de una habilidad habilitada con revisión y huella exactas.",
    ),
    "personal_instructions": (
        {"instructions": _string(8000, empty=True), "expected_revision": REVISION},
        ("instructions", "expected_revision"),
        "Revisar con el dueño el reemplazo de las instrucciones del agente de este chat.",
    ),
    "dismiss_task": (
        {"suggestion_id": ID, "expected_revision": REVISION},
        ("suggestion_id", "expected_revision"),
        "Retirar la tarjeta de sugerencias de esta ejecución por ID y revisión.",
    ),
    "goals_status": (
        {"goal_id": ID}, ("goal_id",),
        "Consultar el estado del objetivo de delegación de esta ejecución.",
    ),
}
SCOPED_TOOL_NAMES = frozenset(_CONTRACTS) | {SKILL_WORKSHOP_TOOL}
SCOPED_FRESH_APPROVALS = frozenset({
    "sessions_create", "personal_instructions", SKILL_WORKSHOP_TOOL,
})


def scoped_tools_allowed(service, run_id):
    return (service._run_clients.get(run_id) is not None
            and run_id not in service._automation_run_guards
            and run_id not in service._delegated_child_runs
            and run_id not in service._telegram_run_context)


def _bounded_text(value, limit):
    raw = value.encode("utf-8")
    return raw[:limit].decode("utf-8", "ignore"), len(raw) > limit


def _preview(record):
    text, clipped = _bounded_text(record.text, 768)
    return {"sequence": record.sequence, "role": record.role, "text": text, "truncated": clipped}


def _session(record):
    return {"session_id": record.ref.session_id, "title": record.title,
            "temporary": record.ref.temporary, "agent_id": record.agent_id,
            "archived": record.archived}


def _skill(record):
    description, _ = _bounded_text(record.description, 384)
    return {"skill_id": record.skill_id, "name": record.name, "description": description,
            "revision": record.revision, "sha256": record.sha256}


class ScopedTools:
    def __init__(self, service):
        self.service = service
        self.schemas = {name: {"type": "object", "properties": fields, "required": list(required),
                               "additionalProperties": False}
                        for name, (fields, required, _) in _CONTRACTS.items()}
        self.validators = {name: Draft202012Validator(schema)
                           for name, schema in self.schemas.items()}
        self.schemas[SKILL_WORKSHOP_TOOL] = WORKSHOP_SCHEMA
        self.workshop = SkillWorkshop(service)

    def definitions(self):
        return tuple(ToolDefinition(
            name,
            lambda arguments, name=name: self.validate(name, arguments),
            lambda arguments, cancellation, name=name: self.execute(name, arguments, cancellation),
            requires_confirmation=name in SCOPED_FRESH_APPROVALS,
        ) for name in self.schemas)

    def specs(self):
        return (
            *(ToolSpec(name, _CONTRACTS[name][2], self.schemas[name]) for name in _CONTRACTS),
            ToolSpec(SKILL_WORKSHOP_TOOL, WORKSHOP_DESCRIPTION, WORKSHOP_SCHEMA),
        )

    def validate(self, name, arguments):
        try:
            values = dict(arguments)
            if name == SKILL_WORKSHOP_TOOL:
                validate_workshop(values)
                return
            self.validators[name].validate(values)
            for item in values.values():
                if type(item) is str and ("\0" in item or len(item.encode("utf-8")) > 8192):
                    raise ValueError
            if any(key in values and not values[key].strip() for key in ("title", "text")):
                raise ValueError
            if name == "sessions_search" and not values["query"].strip():
                raise ValueError
        except (ValidationError, ValueError, TypeError):
            raise ToolError("scoped_tool_invalid_arguments") from None

    async def execute(self, name, arguments, cancellation):
        operation = current_dispatch_operation()
        service = self.service
        if (operation is None or operation.tool_name != name
                or not scoped_tools_allowed(service, operation.run_id)):
            raise ToolError("scoped_tool_run_required")
        run_id = operation.run_id
        ref = service._refs.get(run_id)
        if ref is None or ref.session_id != operation.session_id:
            raise ToolError("scoped_tool_session_changed")
        owner = service._run_clients[run_id]
        values = json.loads(operation.arguments_json)

        def guard():
            if cancellation.is_set():
                raise asyncio.CancelledError
            service._native_guard(run_id)
            service.profile_lease.assert_current()

        try:
            guard()
            if name in SCOPED_FRESH_APPROVALS or service.host_tools.get(run_id) is not None:
                check_tool_authority(name, arguments, commit=True)

                def committed_guard():
                    guard()
                    revalidate_committed_tool_authority(name, arguments)
            else:
                committed_guard = guard
            committed_guard()
            if name == SKILL_WORKSHOP_TOOL:
                agent_id = service.store.get_session(ref).agent_id
                output = self.workshop.execute(
                    values, ref, run_id, agent_id, operation.operation_id,
                    committed_guard, self._assert_agent_idle,
                )
            else:
                output = await self._execute(name, values, ref, run_id, owner, committed_guard)
        except PrivateJsonError as error:
            if name != SKILL_WORKSHOP_TOOL:
                raise
            code = error.code
            mutating = values.get("action") not in WORKSHOP_READS
            uncertain = mutating and (getattr(error, "owner", None) is not None or code in {
                "registry_durability_uncertain", "registry_unavailable", "registry_cleanup_pending",
            })
            return ToolResult(name, False, False, error=code,
                              effect_status="unknown" if uncertain else "known")
        except (CoordinationError, StateError, SkillError, ProfileError, ProductInteractionError
                ) as error:
            return ToolResult(name, False, False, error=error.code)
        except ToolError as error:
            return ToolResult(name, False, False, error=str(error))
        except RpcError:
            return ToolResult(name, False, False, error="scoped_tool_access_changed")
        return ToolResult(name, True, True, output=json.dumps(output, ensure_ascii=False))

    async def _execute(self, name, values, ref, run_id, owner, guard):
        service = self.service
        if name in {"session_status", "sessions_list", "sessions_history", "sessions_search"}:
            return self._sessions(name, values, ref, owner)
        if name == "sessions_create":
            if not service.product.enabled:
                raise ToolError("scoped_tool_workspace_required")
            row = service.product.binding(owner, ref)
            return await service.create_session(
                {"title": values["title"], "temporary": ref.temporary,
                 "agent_id": service.store.get_session(ref).agent_id,
                 "workspace_id": row["workspace_id"]},
                parent_ref=ref,
            )
        agent_id = service.store.get_session(ref).agent_id
        if name == "personal_instructions":
            self._assert_agent_idle(ref, run_id, agent_id)
            record = service.agent_profiles.update(agent_id, **values, assert_current=guard)
            return {"agent_id": agent_id, "revision": record.revision, "applies": "next_run"}
        if name.startswith("skills_"):
            return self._skills(name, values, agent_id)
        if name == "goals_status":
            view = service._goal_snapshot(ref, run_id, values["goal_id"])
            return {key: view[key] for key in ("goal_id", "status", "children", "budget")
                    if key in view}
        if name == "dismiss_task":
            _, scope, actor = service.product.context(
                {"session_id": ref.session_id, "temporary": ref.temporary, "run_id": run_id},
                identity=owner,
            )
            interactions = service.product.interactions
            identity = values["suggestion_id"]
            if interactions.get(scope, actor, identity)["kind"] != "suggestions":
                raise ToolError("scoped_tool_suggestion_required")
            row = interactions.cancel(scope, actor, identity, values["expected_revision"])
            return {
                "suggestion_id": row["id"], "status": row["status"], "revision": row["revision"],
            }
        raise ToolError("scoped_tool_unknown")

    def _children(self, ref, owner):
        product = self.service.product
        if not product.enabled:
            return []
        try:
            binding = product.binding(owner, ref)
        except CoordinationError as error:
            if error.code == "coordination_session_unbound":
                return []
            raise
        rows = product.coordination.list_sessions(
            owner, temporary=ref.temporary, workspace_id=binding["workspace_id"])
        parent_readers = {member["client_id"] for member in binding["members"]}
        return [
            SessionRef(row["session_id"], ref.temporary) for row in rows
            if row["parent_session_id"] == ref.session_id and row["owner_id"] == binding["owner_id"]
            and parent_readers.issubset(member["client_id"] for member in row["members"])
        ]

    def _sessions(self, name, values, ref, owner):
        store = self.service.store
        limit = values.get("limit", 12)
        if name == "sessions_list":
            refs = [ref, *self._children(ref, owner)]
            return {"sessions": [_session(store.get_session(row)) for row in refs[:limit]],
                    "has_more": len(refs) > limit}
        target = SessionRef(values.get("session_id", ref.session_id), ref.temporary)
        if target != ref:
            if name != "session_status" or target not in self._children(ref, owner):
                raise ToolError("scoped_tool_session_unavailable")
        if name == "session_status":
            session = store.get_session(target)
            runs = store.list_runs(target, limit=1)
            latest = ({"run_id": runs[0].run_id, "status": runs[0].status,
                       "outcome": runs[0].outcome} if runs else None)
            result = {"session": _session(session), "latest_run": latest}
            if target == ref:
                profile = self.service.agent_profiles.get(session.agent_id)
                result["agent_revision"] = profile.revision
            return result
        if name == "sessions_history":
            after = values.get("after", 0)
            rows = store.list_messages(target, after=after, limit=limit + 1)
            page = rows[:limit]
            return {"session_id": target.session_id, "messages": [_preview(row) for row in page],
                    "next_after": page[-1].sequence if page else after,
                    "has_more": len(rows) > limit, "source": "jarvis_session"}
        query = values["query"].strip().casefold()
        rows = store.list_recent_messages(target, limit=100)
        matches = [row for row in reversed(rows) if query in row.text.casefold()]
        return {"session_id": target.session_id, "matches": [_preview(row)
                for row in matches[:limit]], "has_more": len(matches) > limit,
                "recent_messages_examined": len(rows), "source": "jarvis_session"}

    def _assert_agent_idle(self, ref, run_id, agent_id):
        service = self.service
        if ref.temporary or any(
                key != run_id and service.store.get_session(other).agent_id == agent_id
                for key, other in service._refs.items()):
            raise ToolError("scoped_tool_agent_not_idle")

    def _skills(self, name, values, agent_id):
        store = self.service.skills
        if name == "skills_search":
            query = values.get("query", "").strip().casefold()
            rows = [row for row in store.list(agent_id)
                    if row.enabled and query in (row.name + " " + row.description).casefold()]
            limit = values.get("limit", 12)
            return {"skills": [_skill(row) for row in rows[:limit]], "has_more": len(rows) > limit}
        content = store.get(agent_id, values["skill_id"])
        if not content.record.enabled:
            raise ToolError("scoped_tool_skill_unavailable")
        if (content.record.revision != values["revision"]
                or content.record.sha256 != values["sha256"]):
            raise ToolError("scoped_tool_skill_changed")
        manifest, clipped = _bounded_text(content.text, 8000)
        return {"skill": _skill(content.record), "text": manifest, "truncated": clipped,
                "source": "installed_skill_context"}
