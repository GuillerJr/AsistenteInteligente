"""Owner-scoped model tools over the existing paired-device control plane."""

from __future__ import annotations

import asyncio
import json
from contextvars import copy_context

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.device_node_contract import DeviceNodeError, exact, hex_value, identifier, label
from jarvis_core.host_profile import HostProfileError
from jarvis_core.node_gateway import LIMIT, PROTOCOL
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.runtime import ToolDefinition, ToolResult, current_dispatch_operation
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
_GATEWAY_FIELDS = {
    "listener": "Listener privado IPv4, sin devolver su dirección o puerto.",
    "discovery": "Si el gateway está anunciando el servicio localmente.",
    "protocol": "Protocolo, autenticación y límite de tamaño de las tramas.",
}
_CONTRACTS = {
    "nodes_status": ("Consulta el estado y las capacidades de los nodos vinculados.", {}),
    "node_describe": (
        "Consulta capacidades y referencias temporales para avisar a este nodo exacto.",
        {"node_id": _HASH},
    ),
    "node_notify": (
        "Solicita mostrar un aviso en una sesión del Mac elegido. Usa el destino vigente de "
        "node_describe. El dueño debe aprobar en este chat y en el Mac destinatario.",
        {"node_id": _HASH,
         "node_session_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,80}$"},
         "target": _HASH, "title": {"type": "string", "minLength": 1, "maxLength": 80},
         "body": {"type": "string", "minLength": 1, "maxLength": 500}},
    ),
    "gateway_status": ("Consulta si el gateway de nodos del perfil está activo.", {}),
    "gateway_config": (
        "Consulta una sección del esquema de red y sus valores públicos efectivos. "
        "Las direcciones, credenciales y cambios de configuración son controles del dueño.",
        {"section": {"type": "string", "enum": list(_GATEWAY_FIELDS)}},
    ),
}
DEVICE_MODEL_TOOL_NAMES = frozenset(_CONTRACTS)
DEVICE_FRESH_APPROVAL_TOOLS = frozenset({"node_notify"})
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


def _node_view(row):
    return {key: row[key] for key in (
        "node_id", "platform", "capabilities", "available_capabilities", "presence",
    )}


def _validate(name, data):
    try:
        exact(data, *_CONTRACTS[name][1])
        if name in {"node_describe", "node_notify"}:
            hex_value(data["node_id"], 64)
        if name == "node_notify":
            identifier(data["node_session_id"])
            hex_value(data["target"], 64)
            label(data["title"], 80)
            label(data["body"], 500)
        if name == "gateway_config" and (
                type(data["section"]) is not str or data["section"] not in _GATEWAY_FIELDS):
            raise DeviceNodeError("gateway_section_invalid")
    except DeviceNodeError:
        raise ToolError("device_model_arguments_invalid") from None


def _work_receipt(row):
    delivered = row["status"] == "reported" and row["result"] == {"delivered": True}
    uncertain = row["effect"] == "unknown" or (
        row["effect"] == "reported_unverified" and not delivered
    )
    output = json.dumps({
        "work_id": row["work_id"], "node_id": row["node_id"],
        "node_session_id": row["session_id"], "status": row["status"],
        "effect": row["effect"], "node_reported_delivery": delivered,
    })
    return ToolResult("node_notify", delivered, False, output=output,
                      error=None if delivered else "node_notification_not_confirmed",
                      effect_status="unknown" if uncertain else "known")


def _gateway_config(gateway, section):
    status = gateway.status()
    endpoint = status["endpoint"]
    values = {
        "listener": {"running": status["running"], "scope": "private_ipv4"},
        "discovery": {"advertised": bool(endpoint and endpoint.get("advertised") is True)},
        "protocol": {"name": PROTOCOL, "transport": "tls", "signed_requests": True,
                     "max_frame_bytes": LIMIT},
    }
    return {"section": section, "description": _GATEWAY_FIELDS[section],
            "values": values[section], "owner_controlled": True}


class DeviceModelTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return tuple(ToolDefinition(
            name, lambda data, name=name: _validate(name, data),
            lambda data, cancelled, name=name: self.execute(name, data, cancelled),
            requires_confirmation=name in DEVICE_FRESH_APPROVAL_TOOLS,
        ) for name in _CONTRACTS)

    def specs(self):
        return tuple(ToolSpec(name, description, {
            "type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False,
        }) for name, (description, properties) in _CONTRACTS.items())

    async def execute(self, name, arguments, cancelled):
        service = self.service
        operation = current_dispatch_operation()
        if operation is None or operation.tool_name != name:
            return ToolResult(name, False, False, error="device_model_run_required")
        ref = service._refs.get(operation.run_id)
        if (ref is None or ref.session_id != operation.session_id
                or not device_model_tools_allowed(service, operation.run_id)):
            return ToolResult(name, False, False, error="device_model_owner_required")
        owner = service._run_clients[operation.run_id]
        device = service.device_management
        data = json.loads(operation.arguments_json)
        _validate(name, data)
        try:
            service._native_guard(operation.run_id)
            if cancelled.is_set():
                raise asyncio.CancelledError()
            if name == "node_notify":
                return await self._notify(operation, owner, arguments, data, cancelled)
            if name == "gateway_status":
                result = {"running": device.gateway.status()["running"], "transport": "tls"}
            elif name == "gateway_config":
                result = _gateway_config(device.gateway, data["section"])
            elif name == "nodes_status":
                rows = device.store.owner_rpc(owner, "nodes.list", {})["nodes"]
                result = {
                    "nodes": [_node_view(row) for row in rows if row["presence"] != "revoked"],
                }
            else:
                params = {"node_id": data["node_id"]}
                result = _node_view(device.store.owner_rpc(owner, "nodes.describe", params))
                result["notification_targets"] = device.store.model_notification_targets(
                    owner, data["node_id"])
            return ToolResult(name, True, True, output=json.dumps(result))
        except DeviceNodeError as error:
            return ToolResult(name, False, False, error=error.code)
        except (StateError, ValueError):
            return ToolResult(name, False, False, error="device_model_unavailable")

    async def _notify(self, operation, owner, arguments, data, cancelled):
        name = operation.tool_name
        service = self.service
        store = service.device_management.store
        if current_tool_operation() != operation:
            raise ToolError("tool_authority_mismatch")
        check_tool_authority(name, arguments, commit=True)

        def check_current():
            if cancelled.is_set():
                raise DeviceNodeError("node_model_authority_stale")
            try:
                service._native_guard(operation.run_id)
                revalidate_committed_tool_authority(name, arguments)
            except (Exception, asyncio.CancelledError):
                raise DeviceNodeError("node_model_authority_stale") from None

        # Signed peer requests use another task. It rechecks the exact live
        # lease in the captured context immediately before its dispatch ACK.
        authority_context = copy_context()

        def peer_guard():
            authority_context.run(check_current)

        row = store.submit_model_notification(
            owner, operation_id=operation.operation_id, assert_current=peer_guard, **data)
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
                row = store.close_model_notification(work_id)
            except (DeviceNodeError, *_UNAVAILABLE):
                row = dict(row, status="unknown", effect="unknown", result=None)
        receipt = _work_receipt(row)
        if isinstance(error, asyncio.CancelledError):
            cancelled_receipt = ToolResult(name, False, False, output=receipt.output,
                                           error="node_notification_cancelled",
                                           effect_status=receipt.effect_status)
            raise ToolCancelled(cancelled_receipt) from None
        if error is not None and receipt.succeeded:
            return ToolResult(name, False, False, error="device_model_unavailable",
                              effect_status="unknown")
        return receipt
