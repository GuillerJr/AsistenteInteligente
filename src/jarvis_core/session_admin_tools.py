"""Owner-reviewed organization for durable sessions in the current workspace."""

from __future__ import annotations

import asyncio
import json

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.host_profile import HostProfileError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scoped_tools import scoped_tools_allowed
from jarvis_core.session_administration import (
    ADMIN_GROUP_LIMIT,
    ADMIN_OFFSET_LIMIT,
    validate_admin_action,
)
from jarvis_core.session_coordination_types import CoordinationError, identity, integer, text
from jarvis_core.state import StateError
from jarvis_core.tools import (
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)
from jarvis_core.workspace import WorkspaceError

SESSIONS_TOOL = "sessions"
_SCOPE = {"workspace_id", "security_generation"}
_ACTIONS = ("list", "patch_many", "order", "group_create", "group_rename", "group_delete",
            "group_order", "group_defaults", "group_join", "assign_owner",
            "group_folders", "group_workspace", "group_start")
_MAX_INTEGER = 2**53 - 1
_ID = {"type": "string", "pattern": r"^[a-f0-9]{32}(?![\s\S])"}
_REVISION = {"type": "integer", "minimum": 1, "maximum": _MAX_INTEGER}
_GENERATION = {**_REVISION, "minimum": 0}
_GROUP = {"type": "string", "minLength": 1, "maxLength": 128}


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


_TARGET = _object({"session_id": _ID, "expected_revision": _REVISION,
                   "expected_title": {"type": "string", "minLength": 1, "maxLength": 512}},
                  ("session_id", "expected_revision", "expected_title"))
_ASSIGNEE = _object({"kind": {"type": "string", "enum": ["client", "agent"]},
                     "id": {"type": "string", "minLength": 1, "maxLength": 64}}, ("kind", "id"))
_SCHEMA = _object({
    "action": {"type": "string", "enum": list(_ACTIONS)},
    "offset": {"type": "integer", "minimum": 0, "maximum": ADMIN_OFFSET_LIMIT},
    "limit": {"type": "integer", "minimum": 1, "maximum": 8},
    "group_name": _GROUP,
    "workspace_id": _ID,
    "security_generation": _GENERATION,
    "targets": {"type": "array", "maxItems": 8, "items": _TARGET},
    "changes": _object({"pinned": {"type": "boolean"}, "group": {**_GROUP,
                        "type": ["string", "null"]}}, ()),
    "name": _GROUP,
    "new_name": _GROUP,
    "group_id": {**_ID, "type": ["string", "null"]},
    "expected_group_revision": _GENERATION,
    "groups": {"type": "array", "minItems": 1, "maxItems": ADMIN_GROUP_LIMIT,
               "items": _object({"name": _GROUP, "group_id": _ID,
                                  "expected_group_revision": _REVISION},
                                 ("name", "group_id", "expected_group_revision"))},
    "default_pinned": {"type": ["boolean", "null"]},
    "title": {"type": "string", "minLength": 1, "maxLength": 128},
    "directory": {**_object({"workspace_id": _ID, "name": _GROUP, "revision": _REVISION,
                             "worktree": {"type": "boolean"}},
                            ("workspace_id", "name", "revision", "worktree")),
                  "type": ["object", "null"]},
    "target": _TARGET,
    "assignee": {**_ASSIGNEE, "type": ["object", "null"]},
}, ("action",))


def _validate(arguments):
    if type(arguments) is not dict or type(arguments.get("action")) is not str:
        raise ToolError("session_admin_arguments_invalid")
    if arguments == {"action": "group_folders"}:
        return
    if arguments["action"] == "list":
        if arguments.keys() - {"action", "offset", "limit", "group_name"}:
            raise ToolError("session_admin_arguments_invalid")
        integer(arguments.get("offset", 0), maximum=ADMIN_OFFSET_LIMIT)
        integer(arguments.get("limit", 8), minimum=1, maximum=8)
        if "group_name" in arguments:
            text(arguments["group_name"], 128)
        return
    identity(arguments.get("workspace_id"))
    integer(arguments.get("security_generation"))
    validate_admin_action({key: value for key, value in arguments.items() if key not in _SCOPE})


def _owner_scope(service, run_id):
    if (not scoped_tools_allowed(service, run_id) or not service.product.enabled
            or service.host_tools.get(run_id) is not None
            or run_id in service._continuation_runs):
        return None
    ref = service._refs.get(run_id)
    if ref is None or ref.temporary:
        return None
    owner = service._run_clients[run_id]
    try:
        service.client_authority.lookup(owner, scope="owner")
        binding = service.product.binding(owner, ref)
        if (binding["owner_id"] == owner and not binding["members"]
                and not service.store.get_session(ref).archived
                and not service.telegram_uses_session(ref)):
            return owner, ref
    except (ClientIdentityError, CoordinationError, StateError, RpcError):
        pass
    return None


def sessions_tool_allowed(service, run_id):
    return _owner_scope(service, run_id) is not None


def _discard_unbound_creation(coordination, state, created):
    # State and coordination commit independently. Rollback is a host operation:
    # a revoked requester can no longer read a binding, including a missing one.
    ref = created.ref
    try:
        with coordination._transaction(False) as connection, state._mutex:
            if (connection.execute("SELECT 1 FROM session_links WHERE session_id=?",
                                   (ref.session_id,)).fetchone() is not None
                    or state.get_session(ref) != created
                    or state.latest_session_run(ref) is not None
                    or state.list_messages(ref, limit=1)):
                raise CoordinationError("coordination_unavailable")
            state.delete_session(ref)
    except (CoordinationError, StateError, OSError):
        # An uncertain binding or cleanup must never result in an automatic retry.
        raise CoordinationError("coordination_unavailable") from None


class SessionAdminTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (ToolDefinition(SESSIONS_TOOL, _validate, self.execute, requires_confirmation=True),)

    @staticmethod
    def specs():
        return (ToolSpec(SESSIONS_TOOL,
            "Organiza conversaciones duraderas propias del espacio actual desde un chat privado. "
            "Cada consulta y cambio exige aprobación. Empieza con list para obtener el espacio, "
            "generación y revisiones. list con group_name obtiene los miembros exactos del grupo. "
            "patch_many aplica changes (pinned y/o group) a hasta ocho chats inactivos; indica "
            "group_id al elegir un grupo por nombre. order adelanta targets en el orden dado, "
            "respetando secciones y fijaciones. Para cada destino copia session_id, "
            "expected_revision y expected_title. group_create usa name. group_rename y "
            "group_delete exigen name, group_id, expected_group_revision y todos los targets. "
            "Para renombrar añade new_name. group_order exige groups con todos los grupos con ID "
            "en orden, cada uno con name, group_id y expected_group_revision. group_defaults "
            "guarda para ese grupo default_pinned (true fijar, false desfijar, null conservar). "
            "group_join usa esos mismos cuatro campos y targets para aplicar esa preferencia. "
            "group_folders lista las carpetas propias admitidas. group_workspace usa name, "
            "group_id, expected_group_revision y directory (carpeta de group_folders más "
            "worktree booleano, o null para quitar). true exige un proyecto Git registrado "
            "en esa carpeta. group_start usa los mismos campos con directory guardada, title "
            "y default_pinned del grupo para crear un chat vacío, sin enviar mensajes ni "
            "crear ramas. Si cambia de espacio, la etiqueta pertenece al destino. "
            "assign_owner usa target y assignee (kind client o "
            "agent e id, o null para retirar la responsabilidad) y conserva el acceso. "
            "En todo cambio copia workspace_id y security_generation de list. Usa "
            "otro chat privado para cambiar la conversación activa.", _SCHEMA),)

    def _assert_assignee(self, assignee):
        if assignee["kind"] == "client":
            self.service.client_authority.lookup(assignee["id"])
        else:
            self.service.agent_profiles.get(assignee["id"])

    async def execute(self, arguments, cancellation):
        service = self.service
        mutating = arguments["action"] not in {"list", "group_folders"}
        try:
            operation, _ = service._model_control_scope(SESSIONS_TOOL)
            run_id = operation.run_id
            scope = _owner_scope(service, run_id)
            if scope is None or operation.session_id != scope[1].session_id:
                raise ToolError("session_admin_owner_required")
            owner, ref = scope

            def guard():
                if cancellation.is_set():
                    raise asyncio.CancelledError
                service.profile_lease.assert_current()
                # The coordination store checks the private binding inside its
                # transaction. Reopening it from this callback would nest a write.
                if (service._refs.get(run_id) != ref or service._run_clients.get(run_id) != owner
                        or service.telegram_uses_session(ref)):
                    raise ToolError("session_admin_scope_changed")
                service.client_authority.lookup(owner, scope="owner")
                service.provider_choice.assert_current(service._provider_epochs[run_id])
                service._adapter.bridge.assert_can_execute(run_id)
                revalidate_committed_tool_authority(SESSIONS_TOOL, arguments)

            check_tool_authority(SESSIONS_TOOL, arguments, commit=True)
            store = service.product.coordination
            values = json.loads(operation.arguments_json)
            guard()
            if mutating:
                origin = {key: values.pop(key) for key in _SCOPE}
                created = None

                def create(title):
                    nonlocal created
                    service._title(title)
                    guard()
                    created = service.store.create_session(
                        title, agent_id=service.store.get_session(ref).agent_id)
                    return created.ref

                try:
                    result = store.admin_apply(owner, ref, values, guard=guard,
                                               assert_assignee=self._assert_assignee,
                                               expected_origin=origin,
                                               projects=service.product.projects, create=create)
                except BaseException:
                    if created is not None:
                        _discard_unbound_creation(store, service.store, created)
                    raise
            elif values["action"] == "group_folders":
                rows = store.list_workspaces(owner)
                guard()
                if _owner_scope(service, run_id) != scope:
                    raise ToolError("session_admin_scope_changed")
                result = {"action": "group_folders", "directories": [
                    {key: row[key] for key in ("workspace_id", "name", "revision")}
                    for row in rows if row["owner_id"] == owner]}
            else:
                values.pop("action")
                result = {"action": "list", **store.admin_list(owner, ref, guard=guard, **values)}
        except CoordinationError as error:
            uncertain = mutating and error.code == "coordination_unavailable"
            return ToolResult(SESSIONS_TOOL, False, False, error=error.code,
                              effect_status="unknown" if uncertain else "known")
        except ToolError as error:
            return ToolResult(SESSIONS_TOOL, False, False, error=str(error))
        except (ClientIdentityError, StateError, RpcError, HostProfileError, WorkspaceError,
                ValueError, OSError):
            return ToolResult(SESSIONS_TOOL, False, False, error="session_admin_scope_unavailable")
        return ToolResult(SESSIONS_TOOL, True, True, output=json.dumps(result, ensure_ascii=False))
