"""The profile owner's reviewed theme operations and signed native snapshot."""

from __future__ import annotations

import asyncio
import json

from jarvis_core.config import ConfigError
from jarvis_core.profile_themes import (
    COLOR_PATTERN,
    FONTS,
    ID_PATTERN,
    MAX_REVISION,
    MODES,
    PALETTE_KEYS,
    ThemeError,
    theme_entry,
    validate_theme_request,
)
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.theme_imports import ThemeImports
from jarvis_core.tools import ToolSpec, check_tool_authority

THEME_TOOL = "theme"
THEME_STATUS = "themes.status"
_MUTATIONS = ("set", "import")
_ID_SCHEMA = {"type": "string", "pattern": f"^{ID_PATTERN}$"}
_PALETTE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": list(PALETTE_KEYS),
    "properties": {key: {"type": "string", "pattern": f"^{COLOR_PATTERN}$"}
                   for key in PALETTE_KEYS},
}
_DEFINITION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["name", "description", "light", "dark"],
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 80},
        "description": {"type": "string", "minLength": 1, "maxLength": 256},
        "light": _PALETTE_SCHEMA, "dark": _PALETTE_SCHEMA,
        "font": {"type": "string", "enum": list(FONTS)},
    },
}


def _change_requested(arguments):
    return arguments["action"] in _MUTATIONS


def _selection(state):
    return {key: state[key] for key in ("revision", "selection")}


def theme_receipt_summary(result):
    """Keep the selected and inspected IDs distinct, without copying palettes or names."""
    summary = _selection(result)
    if "themes" in result:
        summary["theme_ids"] = [row["id"] for row in result["themes"]]
    else:
        summary["theme_id"] = result["theme"]["id"] if result["theme"] else None
    if "application" in result:
        summary.update(application=result["application"], permits_replay=result["permits_replay"])
    return summary


class ThemeTools:
    def __init__(self, service):
        self.service = service
        self.imports = ThemeImports(self)

    def definition(self):
        return ToolDefinition(THEME_TOOL, validate_theme_request, self.execute,
                              requires_confirmation=True, confirmation_predicate=_change_requested)

    @staticmethod
    def spec():
        return ToolSpec(
            THEME_TOOL,
            "Gestiona la apariencia del perfil local en el chat privado del dueño. "
            "list consulta el catálogo y su revisión. get inspecciona el tema activo o id. "
            "import guarda un id nuevo con las dos paletas completas y colores hex; "
            "apply:true lo selecciona en el mismo guardado. set selecciona id y mode "
            "(id:null usa la apariencia nativa). Usa expected_revision de list/get para "
            "set e import. Ambas operaciones exigen aprobación nueva. "
            "El guardado no acredita cómo se renderiza una ventana.",
            {"type": "object", "additionalProperties": False, "required": ["action"],
             "properties": {
                 "action": {"type": "string", "enum": ["list", "get", "set", "import"]},
                 "id": {"anyOf": [_ID_SCHEMA, {"type": "null"}]},
                 "mode": {"type": "string", "enum": list(MODES)},
                 "definition": _DEFINITION_SCHEMA, "apply": {"type": "boolean"},
                 "expected_revision": {"type": "integer", "minimum": 0, "maximum": MAX_REVISION},
             }},
        )

    def _assert_owner(self, owner):
        service = self.service
        if owner is None:
            raise RpcError(-32003, "La apariencia pertenece al dueño del perfil.")
        service.client_authority.lookup(owner, scope="owner")
        primary = next((row["client_id"] for row in
                        service.client_authority.document.read()["clients"]
                        if row["scope"] == "owner" and not row["revoked"]), None)
        if owner != primary:
            raise RpcError(-32003, "La apariencia pertenece al dueño del perfil.")
        if service._closing:
            raise RpcError(-32011, "La apariencia se podrá consultar al volver a abrir el perfil.")

    def allowed(self, run_id):
        service = self.service
        if (not service._delegation_wait_allowed(run_id)
                or run_id in service.session_sends.steered_runs):
            return False
        try:
            ref = service._refs[run_id]
            if service.store.get_session(ref).archived or service.telegram_uses_session(ref):
                return False
            self._assert_owner(service._run_clients.get(run_id))
        except (RpcError, ValueError):
            return False
        return True

    def _assert_scope(self):
        operation, _ = self.service._model_control_scope(THEME_TOOL)
        if not self.allowed(operation.run_id):
            raise ThemeError("theme_scope_unavailable")

    async def status(self, value):
        if value != {}:
            raise RpcError(-32602, "La consulta de apariencia no admite parámetros.")
        self._assert_owner(authenticated_client.get())
        state = self.service.config.theme_state()
        return {**_selection(state),
                "themes": [theme_entry(state, identity) for identity in sorted(state["themes"])]}

    async def execute(self, arguments, cancellation):
        action = arguments["action"]
        try:
            self._assert_scope()
            if action in _MUTATIONS:
                def before_publish():
                    if cancellation.is_set():
                        raise asyncio.CancelledError
                    self._assert_scope()
                    check_tool_authority(THEME_TOOL, arguments, commit=True)

                check_tool_authority(THEME_TOOL, arguments)
                state = self.service._write_configuration(lambda: self.service.config.change_theme(
                    arguments, before_publish=before_publish))
                result = {**_selection(state), "theme": theme_entry(state, arguments["id"]),
                          "application": "saved", "permits_replay": False}
            else:
                state = self.service.config.theme_state()
                if action == "list":
                    result = {**_selection(state), "themes": [
                        {"id": identity, "name": definition["name"],
                         "description": definition["description"]}
                        for identity, definition in sorted(state["themes"].items())]}
                else:
                    identity = arguments.get("id", state["selection"]["id"])
                    result = {**_selection(state), "theme": theme_entry(state, identity)}
        except ThemeError as error:
            return ToolResult(THEME_TOOL, False, False, error=str(error))
        except ConfigError as error:
            uncertain = "uncertain" in str(error)
            return ToolResult(THEME_TOOL, False, False,
                              error="theme_save_unconfirmed" if uncertain else "theme_unavailable",
                              effect_status="unknown" if uncertain else "known")
        except (RpcError, ValueError):
            return ToolResult(THEME_TOOL, False, False, error="theme_scope_unavailable")
        return ToolResult(THEME_TOOL, True, True, output=json.dumps(result, ensure_ascii=False))
