"""Owner-scoped model tools over the existing paired-device control plane."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
from contextvars import copy_context

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.device_node_contract import (
    CANVAS_COMMANDS,
    CANVAS_MAX_REVISION,
    DeviceNodeError,
    canvas_url,
    exact,
    hex_value,
    identifier,
    integer,
    label,
)
from jarvis_core.device_node_effects import (
    NODE_EFFECT_FIELDS,
    NODES_TOOL,
    NodeEffects,
    validate_node_effect,
)
from jarvis_core.host_profile import HostProfileError
from jarvis_core.node_gateway import LIMIT, METHODS, PROTOCOL, NodeGatewayError
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.runtime import ToolDefinition, ToolResult, current_dispatch_operation
from jarvis_core.service_restart import LOCAL_ACTIONS
from jarvis_core.state import StateError
from jarvis_core.tools import (
    ToolCancelled,
    ToolError,
    ToolSpec,
    check_tool_authority,
    current_tool_operation,
    revalidate_committed_tool_authority,
)

_HASH = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_DESTINATION = {
    "node_id": _HASH,
    "node_session_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,80}$"},
    "target": _HASH,
}
_CANVAS_ACTION_FIELDS = {
    "present": ("url",),
    "navigate": ("canvas_ref", "expected_revision", "url"),
    "hide": ("canvas_ref", "expected_revision"),
}
_CANVAS_REQUIRED = ("action", *_DESTINATION)
_GATEWAY_FIELDS = {
    "listener": "Listener privado IPv4, sin devolver su dirección o puerto.",
    "discovery": "Si el gateway está anunciando el servicio localmente.",
    "protocol": "Protocolo, autenticación y límite de tamaño de las tramas.",
}
_GATEWAY_PATH = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?\Z")
_GATEWAY_QUERY_ACTIONS = ("config.get", "config.schema.lookup")


def _gateway_section(description, properties):
    return {"description": description, "type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


_GATEWAY_SCHEMA = {
    "listener": _gateway_section(_GATEWAY_FIELDS["listener"], {
        "running": {"type": "boolean", "description": "Si el listener está activo."},
        "scope": {"type": "string", "const": "private_ipv4",
                  "description": "El listener se limita a redes IPv4 privadas."},
    }),
    "discovery": _gateway_section(_GATEWAY_FIELDS["discovery"], {
        "advertised": {"type": "boolean", "description": "Si se anuncia el servicio por Bonjour."},
    }),
    "protocol": _gateway_section(_GATEWAY_FIELDS["protocol"], {
        "name": {"type": "string", "description": "Nombre y versión del protocolo de nodos."},
        "transport": {"type": "string", "const": "tls",
                      "description": "Transporte cifrado del listener."},
        "signed_requests": {"type": "boolean", "const": True,
                            "description": "Las operaciones node.request exigen firma."},
        "max_frame_bytes": {"type": "integer", "minimum": 1,
                            "description": "Límite de bytes de una trama."},
    }),
    "peer_access": _gateway_section("Superficie admitida del protocolo de nodos.", {
        "methods": {"type": "array", "items": {"type": "string"}, "uniqueItems": True,
                    "description": "Métodos que admite el listener remoto."},
        "certificate_pin_required": {
            "type": "boolean", "const": True,
            "description": "El cliente verifica la huella elegida antes de enviar datos.",
        },
    }),
    "maintenance": _gateway_section("Revisiones públicas para el mantenimiento del gateway.", {
        "restart_generation": {
            "type": ["string", "null"], "pattern": "^[0-9a-f]{32}$",
            "description": "Revisión opaca del reinicio disponible para este dueño.",
        },
        "cleanup_generation": {
            "type": ["string", "null"], "pattern": "^[0-9a-f]{32}$",
            "description": "Revisión opaca de la limpieza disponible para este dueño.",
        },
        "service_restart_generation": {
            "type": ["string", "null"], "pattern": "^[0-9a-f]{32}$",
            "description": "Revisión de la solicitud de reinicio del servicio local de este chat.",
        },
        "local_update_generation": {
            "type": ["string", "null"], "pattern": "^[0-9a-f]{32}$",
            "description": "Revisión para proponer una actualización local desde este chat.",
        },
        "local_rollback_generation": {
            "type": ["string", "null"], "pattern": "^[0-9a-f]{32}$",
            "description": "Revisión para proponer volver a la versión local anterior.",
        },
    }),
}
_CONTRACTS = {
    "nodes_status": ("Consulta el estado y las capacidades de los nodos vinculados.", {}),
    "node_describe": (
        "Consulta capacidades y referencias temporales para avisos, canvas y device_targets "
        "de este nodo exacto. Cada device_target sólo sirve para su orden en este chat.",
        {"node_id": _HASH},
    ),
    NODES_TOOL: (
        "Usa node_describe.device_targets para una orden exacta. camera.snapshot pide camera_id "
        "e importa una foto, screen.snapshot pide surface_id e importa una imagen, "
        "location.current consulta ubicación una vez, file.read usa selection_id y deja los "
        "bytes disponibles para el dueño en el recibo, file.write usa selection_id más "
        "attachment_id y sha256 de un adjunto de este chat de hasta 96 KiB. Los códigos de "
        "selección los comparte el dueño desde Dispositivo Mac. Cada efecto requiere "
        "aprobación nueva en este chat y en el Mac. Los resultados son reportes del nodo.",
        {**_DESTINATION, "command": {"type": "string", "enum": list(NODE_EFFECT_FIELDS)},
         "camera_id": _HASH, "surface_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
         "selection_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
         "attachment_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"}, "sha256": _HASH},
    ),
    "node_notify": (
        "Solicita mostrar un aviso en una sesión del Mac elegido. Usa notification_targets de "
        "node_describe en este chat. El dueño aprueba aquí y en el Mac destinatario. El recibo "
        "de entrega es un informe del Mac y no confirma que el dueño haya leído el aviso.",
        {**_DESTINATION, "title": {"type": "string", "minLength": 1, "maxLength": 80},
         "body": {"type": "string", "minLength": 1, "maxLength": 500}},
    ),
    "canvas": (
        "Muestra, navega u oculta un canvas en el Mac elegido. Usa canvas_targets de "
        "node_describe y una URL HTTPS pública para present. Para navigate usa además "
        "canvas_ref y expected_revision de la última operación; para hide omite url. "
        "Cada orden requiere aprobación nueva en este chat y en el nodo destinatario.",
        {"action": {"type": "string", "enum": list(_CANVAS_ACTION_FIELDS)}, **_DESTINATION,
         "canvas_ref": {"type": "string", "pattern": "^[0-9a-f]{96}$"},
         "expected_revision": {"type": "integer", "minimum": 1,
                               "maximum": CANVAS_MAX_REVISION - 1},
         "url": {"type": "string", "maxLength": 2048}},
    ),
    "gateway_status": ("Consulta si el gateway de nodos del perfil está activo.", {}),
    "gateway_config": (
        "Consulta valores públicos efectivos con config.get. Omite path para ver todo el "
        "catálogo público o elige una sección o un campo como protocol.max_frame_bytes. "
        "Usa config.schema.lookup con path para consultar tipos y significado. "
        "También admite la forma anterior con sólo section. No devuelve endpoints ni credenciales.",
        {"section": {"type": "string", "enum": list(_GATEWAY_FIELDS)},
         "action": {"type": "string", "enum": list(_GATEWAY_QUERY_ACTIONS)},
         "path": {"type": "string", "minLength": 1, "maxLength": 64,
                  "pattern": r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?$"}},
    ),
    "gateway": (
        "Reinicia el listener TLS de nodos del perfil o cierra sus recursos de red retenidos. "
        "Consulta gateway_config con config.get y path maintenance. Usa restart_generation "
        "para restart o cleanup_generation para cleanup como expected_generation. "
        "Para el servicio local completo usa restart_service con service_restart_generation. "
        "Solo programa una solicitud. Termina el turno e indica al dueño que confirme en "
        "Ajustes → Servicio → Consultar solicitud en cinco minutos. Nunca afirmes que reinició. "
        "Usa update_local con local_update_generation o rollback_local con "
        "local_rollback_generation para proponer un cambio de versión. No aceptes rutas. "
        "Termina el turno e indica al dueño que consulte la propuesta en Ajustes → "
        "Recuperación en cinco minutos, elija los archivos y revise una copia actual. "
        "La propuesta no instala ni ejecuta nada. Cada acción necesita una aprobación nueva.",
        {"action": {"enum": ["restart", "cleanup", *LOCAL_ACTIONS]},
         "expected_generation": {"type": "string", "pattern": "^[0-9a-f]{32}$"}},
    ),
}
_TOOL_REQUIRED = {"canvas": _CANVAS_REQUIRED, "gateway_config": (),
                  NODES_TOOL: ("command", *_DESTINATION)}
DEVICE_MODEL_TOOL_NAMES = frozenset(_CONTRACTS)
DEVICE_FRESH_APPROVAL_TOOLS = frozenset({"node_notify", "canvas", "gateway", NODES_TOOL})
_UNAVAILABLE = (ClientIdentityError, HostProfileError, PrivateJsonError, StateError, ToolError)
_ACTIVE = {"queued", "claimed", "dispatching"}


def device_model_tools_allowed(service, run_id):
    owner = service._run_clients.get(run_id)
    if (owner is None or run_id in service._automation_run_guards
            or run_id in service._delegated_child_runs or run_id in service._telegram_run_context):
        return False
    try:
        service.device_management._assert_owner(owner)
    except _UNAVAILABLE:
        return False
    return True


def node_effects_allowed(service, run_id):
    ref = service._refs.get(run_id)
    host = getattr(service, "host_tools", None)
    return (getattr(ref, "temporary", None) is False
            and (host is None or host.get(run_id) is None)
            and device_model_tools_allowed(service, run_id))


def _node_view(row):
    return {key: row[key] for key in (
        "node_id", "platform", "capabilities", "available_capabilities", "presence",
    )}


def _validate_gateway_query(data):
    if type(data) is not dict:
        raise DeviceNodeError("gateway_query_invalid")
    if data.keys() == {"section"}:
        if type(data["section"]) is not str or data["section"] not in _GATEWAY_FIELDS:
            raise DeviceNodeError("gateway_section_invalid")
        return
    action = data.get("action")
    if action not in _GATEWAY_QUERY_ACTIONS:
        raise DeviceNodeError("gateway_query_invalid")
    if action == "config.get" and "path" not in data:
        exact(data, "action")
        return
    exact(data, "action", "path")
    path = data["path"]
    if type(path) is not str or len(path) > 64 or _GATEWAY_PATH.fullmatch(path) is None:
        raise DeviceNodeError("gateway_path_invalid")


def _validate(name, data):
    try:
        if name == NODES_TOOL:
            validate_node_effect(data)
        elif name == "canvas":
            action = data.get("action") if type(data) is dict else None
            if type(action) is not str or action not in _CANVAS_ACTION_FIELDS:
                raise DeviceNodeError("canvas_action_invalid")
            exact(data, *_CANVAS_REQUIRED, *_CANVAS_ACTION_FIELDS[action])
            if action != "hide":
                canvas_url(data["url"])
            if action != "present":
                hex_value(data["canvas_ref"], 96)
                integer(data["expected_revision"], 1, CANVAS_MAX_REVISION - 1)
        elif name == "gateway_config":
            _validate_gateway_query(data)
        else:
            exact(data, *_CONTRACTS[name][1])
        if name in {"node_describe", "node_notify", "canvas"}:
            hex_value(data["node_id"], 64)
        if name in {"node_notify", "canvas"}:
            identifier(data["node_session_id"])
            hex_value(data["target"], 64)
        if name == "node_notify":
            label(data["title"], 80)
            label(data["body"], 500)
        if name == "gateway":
            if data["action"] not in ("restart", "cleanup", *LOCAL_ACTIONS):
                raise DeviceNodeError("gateway_action_invalid")
            hex_value(data["expected_generation"], 32)
    except DeviceNodeError:
        raise ToolError("device_model_arguments_invalid") from None


def _work_receipt(name, row, canvas_ref=None):
    reported = row["status"] == "reported" and row["result"] is not None
    if name == "node_notify":
        reported = reported and row["result"] == {"delivered": True}
    uncertain = row["effect"] == "unknown" or (
        row["effect"] == "reported_unverified" and not reported
    )
    payload = {
        "work_id": row["work_id"], "node_id": row["node_id"],
        "node_session_id": row["session_id"], "status": row["status"],
        "effect": row["effect"],
    }
    if name == "node_notify":
        payload["node_reported_delivery"] = reported
    elif reported:
        payload.update(canvas_ref=canvas_ref, revision=row["result"]["revision"],
                       visible=row["result"]["visible"], url=row["result"]["url"])
    error = "node_notification_not_confirmed" if name == "node_notify" else "canvas_not_confirmed"
    return ToolResult(name, reported, False, output=json.dumps(payload),
                      error=None if reported else error,
                      effect_status="unknown" if uncertain else "known")


def _gateway_maintenance_values(device, owner, generations):
    return {"restart_generation": device.restart_generation(owner),
            "cleanup_generation": device.cleanup_generation(owner),
            **{field: (generations or {}).get(field) for field in LOCAL_ACTIONS.values()}}


def _gateway_values(device, owner, section=None, generations=None):
    if section == "maintenance":
        return _gateway_maintenance_values(device, owner, generations)
    status = device.gateway.status()
    endpoint = status["endpoint"]
    values = {
        "listener": {"running": status["running"], "scope": "private_ipv4"},
        "discovery": {"advertised": bool(endpoint and endpoint.get("advertised") is True)},
        "protocol": {"name": PROTOCOL, "transport": "tls", "signed_requests": True,
                     "max_frame_bytes": LIMIT},
        "peer_access": {"methods": sorted(METHODS), "certificate_pin_required": True},
    }
    if section is not None:
        return values[section]
    values["maintenance"] = _gateway_maintenance_values(device, owner, generations)
    return values


def _gateway_config(device, owner, data, generations=None):
    if "section" in data:
        section = data["section"]
        return {"section": section, "description": _GATEWAY_FIELDS[section],
                "values": _gateway_values(device, owner, section), "owner_controlled": True}
    path = data.get("path")
    if path is None:
        return {"value": _gateway_values(device, owner, generations=generations),
                "owner_controlled": True}
    section, _, field = path.partition(".")
    schema = _GATEWAY_SCHEMA.get(section)
    schema_only = data["action"] == "config.schema.lookup"
    if schema is None or (field and field not in schema["properties"]):
        raise DeviceNodeError("gateway_schema_path_not_found" if schema_only
                              else "gateway_config_path_not_found")
    if schema_only:
        return {"path": path, "schema": schema["properties"][field] if field else schema,
                "owner_controlled": True}
    value = _gateway_values(device, owner, section, generations)
    return {"path": path, "value": value[field] if field else value, "owner_controlled": True}


class DeviceModelTools:
    def __init__(self, service):
        self.service = service
        self.effects = NodeEffects(service)

    def definitions(self):
        return tuple(ToolDefinition(
            name, lambda data, name=name: _validate(name, data),
            lambda data, cancelled, name=name: self.execute(name, data, cancelled),
            requires_confirmation=name in DEVICE_FRESH_APPROVAL_TOOLS,
        ) for name in _CONTRACTS)

    def specs(self):
        return tuple(ToolSpec(name, description, {
            "type": "object", "properties": properties,
            "required": list(_TOOL_REQUIRED.get(name, properties)),
            "additionalProperties": False,
        }) for name, (description, properties) in _CONTRACTS.items())

    def approval_destination(self, operation, client_id):
        service = self.service
        if (operation.tool_name != NODES_TOOL or client_id is None
                or client_id != service._run_clients.get(operation.run_id)
                or not node_effects_allowed(service, operation.run_id)):
            return None
        try:
            ref = service._refs[operation.run_id]
            if ref.session_id != operation.session_id:
                return None
            data = json.loads(operation.arguments_json)
            validate_node_effect(data)
            destination, _ = self.effects.review(operation, client_id, data)
            return destination
        except (StateError, ValueError):
            return None

    async def execute(self, name, arguments, cancelled):
        service = self.service
        operation = current_dispatch_operation()
        if operation is None or operation.tool_name != name:
            return ToolResult(name, False, False, error="device_model_run_required")
        ref = service._refs.get(operation.run_id)
        if (ref is None or ref.session_id != operation.session_id
                or not device_model_tools_allowed(service, operation.run_id)):
            return ToolResult(name, False, False, error="device_model_owner_required")
        if name == NODES_TOOL and not node_effects_allowed(service, operation.run_id):
            return ToolResult(name, False, False, error="node_effect_chat_required")
        owner = service._run_clients[operation.run_id]
        device = service.device_management
        data = json.loads(operation.arguments_json)
        _validate(name, data)
        try:
            service._native_guard(operation.run_id)
            if cancelled.is_set():
                raise asyncio.CancelledError()
            if name in {"node_notify", "canvas", NODES_TOOL}:
                return await self._dispatch_work(operation, owner, arguments, data, cancelled)
            if name == "gateway":
                return await self._dispatch_gateway(operation, owner, arguments, data, cancelled)
            if name == "gateway_status":
                result = {"running": device.gateway.status()["running"], "transport": "tls"}
            elif name == "gateway_config":
                restart = getattr(service, "service_restart", None)
                generations = None
                if (restart and data.get("action") == "config.get"
                        and data.get("path") in {None, "maintenance",
                                                *("maintenance." + field
                                                  for field in LOCAL_ACTIONS.values())}
                        and node_effects_allowed(service, operation.run_id)):
                    generations = restart.generations(owner, ref)
                result = _gateway_config(device, owner, data, generations)
            elif name == "nodes_status":
                rows = device.store.owner_rpc(owner, "nodes.list", {})["nodes"]
                result = {
                    "nodes": [_node_view(row) for row in rows if row["presence"] != "revoked"],
                }
            else:
                params = {"node_id": data["node_id"]}
                result = _node_view(device.store.owner_rpc(owner, "nodes.describe", params))
                result["notification_targets"] = device.store.model_notification_targets(
                    owner, data["node_id"], operation.session_id)
                result["canvas_targets"] = device.store.model_targets(
                    owner, data["node_id"], CANVAS_COMMANDS)
                result["device_targets"] = device.store.model_effect_targets(
                    owner, data["node_id"], operation.session_id,
                ) if node_effects_allowed(service, operation.run_id) else []
            return ToolResult(name, True, True, output=json.dumps(result))
        except DeviceNodeError as error:
            return ToolResult(name, False, False, error=error.code)
        except (StateError, ValueError):
            return ToolResult(name, False, False, error="device_model_unavailable")

    async def _dispatch_gateway(self, operation, owner, arguments, data, cancelled):
        name = operation.tool_name
        device = self.service.device_management
        committed = False

        def guard():
            nonlocal committed
            if cancelled.is_set():
                raise NodeGatewayError("gateway_authority_stale")
            try:
                self.service._native_guard(operation.run_id)
                if current_tool_operation() != operation:
                    raise ToolError("tool_authority_mismatch")
                if committed:
                    revalidate_committed_tool_authority(name, arguments)
                else:
                    check_tool_authority(name, arguments, commit=True)
                    committed = True
            except (*_UNAVAILABLE, ValueError):
                raise NodeGatewayError("gateway_authority_stale") from None

        try:
            if data["action"] in LOCAL_ACTIONS:
                restart = getattr(self.service, "service_restart", None)
                if not restart or not node_effects_allowed(self.service, operation.run_id):
                    raise NodeGatewayError("gateway_local_request_unavailable")
                result = restart.schedule(operation, owner, data["action"],
                                          data["expected_generation"], guard)
            else:
                action = (device.restart_for_model if data["action"] == "restart"
                          else device.cleanup_for_model)
                result = await action(owner, data["expected_generation"], guard)
        except NodeGatewayError as error:
            return ToolResult(name, False, False, error=error.code,
                              effect_status=error.effect_status)
        return ToolResult(name, True, True, output=json.dumps(result))

    def _canvas_work(self, operation, owner, data):
        action = data["action"]
        canvas_id = (operation.operation_id if action == "present" else data["canvas_ref"][:32])
        device = self.service.device_management
        scope = [owner, operation.session_id, data["node_id"], data["node_session_id"],
                 data["target"], canvas_id]
        signature = hmac.digest(device._canvas_key, json.dumps(scope).encode(), "sha256").hex()
        reference = canvas_id + signature
        if action != "present" and not hmac.compare_digest(data["canvas_ref"], reference):
            raise DeviceNodeError("canvas_reference_changed")
        payload = {key: data[key] for key in ("expected_revision", "url") if key in data}
        return reference, {
            **{key: data[key] for key in _DESTINATION},
            "command": f"canvas.{action}",
            "arguments": {"canvas_id": canvas_id, **payload},
        }

    async def _dispatch_work(self, operation, owner, arguments, data, cancelled):
        name = operation.tool_name
        service = self.service
        store = service.device_management.store
        if current_tool_operation() != operation:
            raise ToolError("tool_authority_mismatch")

        def check_live():
            if cancelled.is_set():
                raise DeviceNodeError("node_model_authority_stale")
            try:
                service._native_guard(operation.run_id)
            except (Exception, asyncio.CancelledError):
                raise DeviceNodeError("node_model_authority_stale") from None

        def check_current():
            check_live()
            try:
                revalidate_committed_tool_authority(name, arguments)
            except ToolError:
                raise DeviceNodeError("node_model_authority_stale") from None

        reference, recheck_source = None, None
        if name == NODES_TOOL:
            check_tool_authority(name, arguments)
            work, recheck_source = self.effects.prepare(
                operation, owner, data, cancelled, check_live)
        elif name == "canvas":
            reference, work = self._canvas_work(operation, owner, data)
        else:
            work = {**{key: data[key] for key in _DESTINATION},
                    "command": "notification.show",
                    "model_scope": operation.session_id,
                    "arguments": {key: data[key] for key in ("title", "body")}}
        check_tool_authority(name, arguments, commit=True)

        # Signed peer requests use another task. It rechecks the exact live
        # lease in the captured context immediately before its dispatch ACK.
        authority_context = copy_context()

        def check_peer():
            check_current()
            if recheck_source is not None:
                try:
                    recheck_source()
                except (StateError, ValueError):
                    raise DeviceNodeError("node_source_attachment_changed") from None

        def peer_guard():
            authority_context.run(check_peer)

        row = store.submit_model_work(
            owner, operation_id=operation.operation_id, assert_current=peer_guard, **work)
        work_id = row["work_id"]
        error = None
        try:
            while row["status"] in _ACTIVE:
                check_current()
                try:
                    await asyncio.wait_for(cancelled.wait(), timeout=0.25)
                except TimeoutError:
                    pass
                if cancelled.is_set():
                    raise asyncio.CancelledError()
                row = store.owner_rpc(owner, "nodes.work.get", {"work_id": work_id})
        except (asyncio.CancelledError, DeviceNodeError, *_UNAVAILABLE) as failure:
            error = failure
        finally:
            try:
                row = store.close_model_work(work_id)
            except (DeviceNodeError, *_UNAVAILABLE):
                row = dict(row, status="unknown", effect="unknown", result=None)
        if name == NODES_TOOL:
            receipt = self.effects.receipt(
                operation, row, cancelled, check_current, with_result=error is None)
        else:
            receipt = _work_receipt(name, row, reference)
        if isinstance(error, asyncio.CancelledError):
            error_name = {NODES_TOOL: "node_effect_cancelled", "canvas": "canvas_cancelled",
                          "node_notify": "node_notification_cancelled"}[name]
            cancelled_receipt = ToolResult(name, False, False, output=receipt.output,
                                           error=error_name,
                                           effect_status=receipt.effect_status)
            raise ToolCancelled(cancelled_receipt) from None
        if error is not None and receipt.succeeded:
            return ToolResult(name, False, False, error="device_model_unavailable",
                              effect_status="unknown")
        return receipt
