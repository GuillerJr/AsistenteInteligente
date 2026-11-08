"""Model metadata and one-operation text delivery on reviewed Telegram routes."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Mapping

from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.state import StateError
from jarvis_core.telegram import TelegramError, TelegramRoute, _text
from jarvis_core.tools import ToolCancelled, ToolError, ToolSpec, check_tool_authority

NAME = "conversations_list"
SEND_NAME = "conversations_send"
_MAX_ROUTES = 32
_REFERENCE = re.compile(r"conv_[a-f0-9]{32}")


def telegram_conversations_allowed(service, run_id):
    owner = service._run_clients.get(run_id)
    ref = service._refs.get(run_id)
    channel = service._telegram_channel
    if (owner is None or owner != service._telegram_owner or ref is None or ref.temporary
            or run_id in service._delegated_child_runs
            or run_id in service._automation_run_guards
            or run_id in service._telegram_run_context
            or service.host_tools.get(run_id) is not None
            or channel is None or not channel.running or channel.client.closed
            or channel.client.identity is None or channel._activation_id is None
            or service._telegram_workspace_id != service._workspace_id):
        return False
    try:
        service.client_authority.lookup(owner, scope="owner")
    except ValueError:
        return False
    return True


def _limit(arguments):
    if not isinstance(arguments, Mapping) or set(arguments) - {"limit"}:
        raise ToolError("telegram_conversations_arguments_invalid")
    limit = arguments.get("limit", _MAX_ROUTES)
    if type(limit) is not int or not 1 <= limit <= _MAX_ROUTES:
        raise ToolError("telegram_conversations_arguments_invalid")
    return limit


def _validate_send(arguments):
    if (not isinstance(arguments, Mapping) or set(arguments) != {"conversation_ref", "text"}
            or not isinstance(arguments["conversation_ref"], str)
            or not _REFERENCE.fullmatch(arguments["conversation_ref"])):
        raise ToolError("telegram_conversations_arguments_invalid")
    text = _text(arguments["text"], 16384)
    if len(text.encode("utf-16-le")) // 2 > 4096:
        raise ToolError("telegram_reply_limit")


def _digest(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


class TelegramConversationTools:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (ToolDefinition(NAME, _limit, self.list),
                ToolDefinition(SEND_NAME, _validate_send, self.send, requires_confirmation=True))

    @staticmethod
    def specs():
        return (
            ToolSpec(NAME,
                "Enumera referencias opacas de rutas de Telegram ya revisadas y activas para "
                "el dueño de este turno. Sólo devuelve tipo de chat y si tiene tema. "
                "La consulta no obtiene mensajes, no contacta Telegram ni concede permisos.",
                {"type": "object", "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": _MAX_ROUTES},
                }, "additionalProperties": False}),
            ToolSpec(SEND_NAME,
                "Envía texto literal a una referencia vigente de conversations_list con una "
                "aprobación nueva del dueño para ese destino y texto. No responde a un mensaje "
                "previo ni espera respuesta. El acuse es un reporte externo de Telegram.",
                {"type": "object", "properties": {
                    "conversation_ref": {"type": "string", "pattern": "^conv_[a-f0-9]{32}$"},
                    "text": {"type": "string", "minLength": 1, "maxLength": 4096},
                }, "required": ["conversation_ref", "text"], "additionalProperties": False}),
        )

    def _routes(self, run_id):
        service = self.service
        if not telegram_conversations_allowed(service, run_id):
            raise TelegramError("telegram_conversations_unavailable")
        service._assert_run_client(run_id)
        service._assert_workspace_current()
        channel = service._telegram_channel
        channel._guard_configuration()
        rows, reviewed_hash, _ = service._telegram_configuration()
        if reviewed_hash != channel._reviewed_hash:
            raise TelegramError("telegram_conversations_unavailable")
        owner = service._run_clients[run_id]
        routes = []
        for row in rows:
            if not row["enabled"]:
                continue
            route = TelegramRoute(**{**row, "allowed_sender_ids": tuple(row.get(
                "allowed_sender_ids", ()))})
            try:
                service._telegram_validate_route(route)
            except (StateError, ValueError):
                continue
            identity = ["telegram", service.client_authority.server_id, owner,
                        channel._activation_id, channel.client.identity.bot_id,
                        route.session_id, route.revision, route.chat_id, route.message_thread_id]
            routes.append(("conv_" + _digest(identity)[:32], route))
        return channel, routes

    def _resolve(self, run_id, reference):
        channel, routes = self._routes(run_id)
        matches = [route for selected, route in routes if selected == reference]
        if len(matches) != 1:
            raise TelegramError("telegram_route_unavailable")
        return channel, matches[0]

    def approval_destination(self, operation, client_id):
        service = self.service
        if (operation.tool_name != SEND_NAME or client_id is None
                or client_id != service._run_clients.get(operation.run_id)):
            return None
        try:
            if service._refs[operation.run_id].session_id != operation.session_id:
                return None
            arguments = json.loads(operation.arguments_json)
            _validate_send(arguments)
            channel, route = self._resolve(operation.run_id, arguments["conversation_ref"])
        except (KeyError, StateError, ValueError):
            return None
        identity = channel.client.identity
        return {
            "conversation_ref": arguments["conversation_ref"], "chat_id": route.chat_id,
            "chat_type": route.chat_type, "message_thread_id": route.message_thread_id,
            "bot_id": identity.bot_id, "bot_username": identity.username,
            "route_revision": route.revision,
            "digest": _digest([operation.digest, channel._activation_id, identity.bot_id,
                               route.chat_id, route.chat_type, route.message_thread_id,
                               route.revision]),
        }

    async def list(self, arguments, cancellation):
        limit = _limit(arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        service = self.service
        try:
            operation, _ = service._model_control_scope(NAME)
            _, routes = self._routes(operation.run_id)
        except (StateError, ValueError):
            return ToolResult(NAME, False, False, error="telegram_conversations_unavailable")

        rows = [{"conversation_ref": reference, "channel": "telegram",
                 "chat_type": route.chat_type, "threaded": route.message_thread_id is not None}
                for reference, route in routes]
        rows.sort(key=lambda row: row["conversation_ref"])
        return ToolResult(NAME, True, True, output=json.dumps({
            "conversations": rows[:limit], "has_more": len(rows) > limit,
        }))

    async def send(self, arguments, cancellation):
        _validate_send(arguments)
        operation, _ = self.service._model_control_scope(SEND_NAME)
        reference = arguments["conversation_ref"]
        dispatched, channel = False, None

        def before_dispatch():
            nonlocal dispatched
            if cancellation.is_set():
                raise asyncio.CancelledError
            self.service._model_control_scope(SEND_NAME)
            if self._resolve(operation.run_id, reference) != (channel, route):
                raise TelegramError("telegram_route_unavailable")
            check_tool_authority(SEND_NAME, arguments, commit=True)
            dispatched = True

        def pause_if_unknown(unknown):
            if unknown and channel is not None:
                channel.error_code = "telegram_direct_delivery_unconfirmed"
                channel._stop.set()
                channel._send_tickets.clear()

        try:
            if cancellation.is_set():
                raise asyncio.CancelledError
            check_tool_authority(SEND_NAME, arguments)
            channel, route = self._resolve(operation.run_id, reference)
            sent = await channel.send_route_text(route, arguments["text"],
                                                 before_dispatch=before_dispatch)
            if not dispatched:
                raise TelegramError("telegram_delivery_ack_invalid", effect_status="unknown")
            return ToolResult(SEND_NAME, True, False, output=json.dumps({
                "delivery": "telegram_api_ack", "independently_verified": False,
                "conversation_ref": reference, "message_id": sent,
            }))
        except asyncio.CancelledError as error:
            unknown = dispatched or getattr(error, "effect_status", "known") == "unknown"
            pause_if_unknown(unknown)
            receipt = ToolResult(
                SEND_NAME, False, False, error="telegram_direct_delivery_cancelled",
                effect_status="unknown" if unknown else "known",
            )
            if cancellation.is_set() or asyncio.current_task().cancelling():
                raise ToolCancelled(receipt) from None
            return receipt
        except TelegramError as error:
            pause_if_unknown(error.effect_status == "unknown")
            return ToolResult(SEND_NAME, False, False, error=error.code,
                              effect_status=error.effect_status)
        except (StateError, ValueError):
            pause_if_unknown(dispatched)
            return ToolResult(SEND_NAME, False, False, error="telegram_route_unavailable",
                              effect_status="unknown" if dispatched else "known")
