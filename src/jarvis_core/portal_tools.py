"""Model portal controls using the existing exact Runtime approval lease."""

from __future__ import annotations

import asyncio
import json

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.portal_assets import PORTAL_ASSET_PATH_LIMIT, PORTAL_MAX_ASSETS
from jarvis_core.portal_transport import (
    PORTAL_MAX_REDIRECTS,
    PORTAL_REDIRECT_PATH_LIMIT,
    PortalTransportError,
)
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scoped_tools import scoped_tools_allowed
from jarvis_core.session_portals import (
    PORTAL_MAX_TTL,
    PORTAL_MIN_TTL,
    PortalError,
    portal_id,
    portal_target,
)
from jarvis_core.tools import (
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)

PORTAL_TOOL = "portal"
PORTAL_LIST_TOOL = "portal_list"
PORTAL_MODEL_TOOLS = frozenset({PORTAL_TOOL, PORTAL_LIST_TOOL})
# Fits one complete descriptor with all reviewed paths and an escaped label.
PORTAL_RECEIPT_BYTES = 4096


def portal_tools_allowed(service, run_id):
    if (not scoped_tools_allowed(service, run_id) or run_id not in service._refs
            or service.host_tools.get(run_id) is not None):
        return False
    try:
        service.client_authority.lookup(service._run_clients[run_id], scope="owner")
    except ClientIdentityError:
        return False
    return True


def _action(arguments):
    action = arguments.get("action")
    if action == "open":
        return portal_target({key: value for key, value in arguments.items() if key != "action"})
    if action == "close" and set(arguments) == {"action", "portal_id"}:
        return portal_id(arguments["portal_id"])
    raise PortalError("portal_arguments_invalid")


def _empty(arguments):
    if arguments:
        raise PortalError("portal_arguments_invalid")


class PortalTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (
            ToolDefinition(PORTAL_TOOL, _action, self.execute, requires_confirmation=True),
            ToolDefinition(PORTAL_LIST_TOOL, _empty, self.list),
        )

    def specs(self):
        return (
            ToolSpec(PORTAL_TOOL, "Abre o cierra un enlace local de este chat con una "
                     "aprobación nueva. open requiere label, target_port, path y ttl_seconds; "
                     "close requiere portal_id de portal_list. El destino es 127.0.0.1 y "
                     "sólo se leen rutas aprobadas por GET. Si hay redirecciones, incluye en "
                     "redirects los destinos exactos en orden, hasta 4 rutas que empiezan por / "
                     "sin repetir la inicial ni los recursos. Para HTML estático puedes incluir "
                     "subresources con hasta 8 rutas absolutas únicas de CSS, PNG o JPEG "
                     "del mismo puerto, sin parámetros. Para leer texto en vivo de un WebSocket "
                     "local usa websocket=true sin redirects ni subresources. Cada lectura "
                     "dura hasta 60 s, 256 mensajes o 1 MiB. La URL es privada y se abre en "
                     "el panel Portales por el dueño. Cerrar no detiene el servicio.",
                     {"type": "object", "additionalProperties": False,
                      "properties": {"action": {"enum": ["open", "close"]},
                                     "label": {"type": "string", "maxLength": 120},
                                     "target_port": {"type": "integer", "minimum": 1024,
                                                     "maximum": 65535},
                                     "path": {"type": "string", "maxLength": 1024},
                                     "websocket": {"type": "boolean", "enum": [True]},
                                     "redirects": {"type": "array", "minItems": 1,
                                                   "maxItems": PORTAL_MAX_REDIRECTS,
                                                   "uniqueItems": True,
                                                   "items": {
                                                       "type": "string",
                                                       "maxLength": PORTAL_REDIRECT_PATH_LIMIT,
                                                   }},
                                     "subresources": {"type": "array", "minItems": 1,
                                                       "maxItems": PORTAL_MAX_ASSETS,
                                                       "items": {
                                                           "type": "string",
                                                           "maxLength": PORTAL_ASSET_PATH_LIMIT,
                                                       }},
                                     "ttl_seconds": {"type": "integer", "minimum": PORTAL_MIN_TTL,
                                                     "maximum": PORTAL_MAX_TTL},
                                     "portal_id": {"type": "string",
                                                   "pattern": "^[a-f0-9]{32}$"}},
                      "required": ["action"]}),
            ToolSpec(PORTAL_LIST_TOOL, "Lista los portales vigentes del chat actual sin "
                     "sus URL privadas. Usa portal_id para mostrarlo con screen o pedir el cierre.",
                     {"type": "object", "properties": {}, "additionalProperties": False}),
        )

    def _context(self, name, cancellation):
        service = self.service
        operation, _ = service._model_control_scope(name)
        if not portal_tools_allowed(service, operation.run_id):
            raise ToolError("portal_owner_chat_required")

        def guard():
            if cancellation.is_set():
                raise asyncio.CancelledError
            service._native_guard(operation.run_id)

        guard()
        return service._run_clients[operation.run_id], service._refs[operation.run_id], guard

    async def list(self, arguments, cancellation):
        _empty(arguments)
        try:
            owner, ref, _ = self._context(PORTAL_LIST_TOOL, cancellation)
            rows = self.service.portals.list(owner, ref)
        except (PortalError, ToolError, ClientIdentityError, ValueError) as error:
            return ToolResult(PORTAL_LIST_TOOL, False, False,
                              error=getattr(error, "code", "portal_unavailable"))
        return ToolResult(PORTAL_LIST_TOOL, True, True, output=json.dumps({"portals": rows}))

    async def execute(self, arguments, cancellation):
        try:
            owner, ref, current = self._context(PORTAL_TOOL, cancellation)
            portals = self.service.portals
            selected = _action(arguments)
            committed = False

            def guard():
                current()
                if committed:
                    revalidate_committed_tool_authority(PORTAL_TOOL, arguments)
                else:
                    check_tool_authority(PORTAL_TOOL, arguments)

            def commit():
                nonlocal committed
                current()
                check_tool_authority(PORTAL_TOOL, arguments, commit=True)
                committed = True

            if arguments["action"] == "open":
                row = await portals.open(owner, ref, selected, guard=guard, commit=commit)
                output = {"portal": row, "reachability": "not_checked"}
            else:
                row = portals._get(owner, ref, selected)
                commit()
                output = await portals.close(row)
        except (PortalError, PortalTransportError, ToolError, ClientIdentityError,
                ValueError, OSError) as error:
            return ToolResult(PORTAL_TOOL, False, False,
                              error=getattr(error, "code", "portal_unavailable"),
                              effect_status="unknown" if getattr(error, "uncertain", False)
                              else "known")
        return ToolResult(PORTAL_TOOL, True, False, output=json.dumps(output))
