"""Approved Telegram effects on exact admitted destinations and observed messages."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from jarvis_core.media_documents import MediaError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.speech_audio import SPEECH_MAX_BYTES, speech_wav
from jarvis_core.state import StateError
from jarvis_core.telegram import TELEGRAM_REACTION_EMOJIS, TelegramError, TelegramRoute, _text
from jarvis_core.telegram_content import MAX_ATTACHMENT_BYTES
from jarvis_core.telegram_conversation_tools import _digest
from jarvis_core.telegram_tools import TelegramReplyTools
from jarvis_core.tools import (
    ToolCancelled,
    ToolError,
    ToolSpec,
    check_tool_authority,
    current_tool_review_digest,
)
from jarvis_core.tts_tools import TTS_SOURCE

MESSAGE = "message"
TARGETS = "message_targets"
HISTORY = "message_history"
TELEGRAM_MESSAGE_TOOLS = frozenset({MESSAGE, TARGETS, HISTORY})
_DESTINATION = re.compile(r"tgdest_[a-f0-9]{32}")
_MESSAGE_REF = re.compile(r"tgmsg_[a-f0-9]{32}")
_MAX_HISTORY = 32
_MAX_TARGETS = 32 * 9
_MAX_RECENT = 512
_FIELDS = {
    "send": {"text"},
    "reply": {"message_ref", "text"},
    "poll": {"question", "options"},
    "send_attachment": {"attachment_id", "sha256"},
    "send_tts": {"attachment_id", "sha256"},
    "edit": {"message_ref", "text"},
    "delete": {"message_ref"},
    "react": {"message_ref", "emoji"},
    "pin": {"message_ref"},
    "unpin": {"message_ref"},
}
_NEW = {"send": "text", "reply": "text", "poll": "poll", "send_attachment": "attachment",
        "send_tts": "attachment"}


def _validate_page(arguments, *, history=False):
    required = {"destination_ref"} if history else set()
    allowed = required | ({"limit"} if history else {"limit", "offset", "chat_id"})
    if not isinstance(arguments, Mapping) or not required <= set(arguments) <= allowed:
        raise ToolError("telegram_message_arguments_invalid")
    limit, offset = arguments.get("limit", _MAX_HISTORY), arguments.get("offset", 0)
    if (type(limit) is not int or not 1 <= limit <= _MAX_HISTORY
            or type(offset) is not int or not 0 <= offset <= _MAX_TARGETS):
        raise ToolError("telegram_message_arguments_invalid")
    if history:
        _reference(arguments["destination_ref"], _DESTINATION)
    elif "chat_id" in arguments:
        chat_id = arguments["chat_id"]
        if type(chat_id) is not int or chat_id == 0 or abs(chat_id) >= 2**52:
            raise ToolError("telegram_message_arguments_invalid")
    return limit, offset


def _reference(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ToolError("telegram_message_arguments_invalid")


def _literal(value, units):
    _text(value, units * 4)
    if len(value.encode("utf-16-le")) // 2 > units:
        raise ToolError("telegram_message_arguments_invalid")


def _validate_action(arguments):
    if not isinstance(arguments, Mapping):
        raise ToolError("telegram_message_arguments_invalid")
    action = arguments.get("action")
    if not isinstance(action, str) or action not in _FIELDS:
        raise ToolError("telegram_message_arguments_invalid")
    required = {"action", "destination_ref"} | _FIELDS[action]
    optional = {"caption", "delivery"} if action == "send_attachment" else set()
    if not required <= set(arguments) <= required | optional:
        raise ToolError("telegram_message_arguments_invalid")
    _reference(arguments["destination_ref"], _DESTINATION)
    if "message_ref" in arguments:
        _reference(arguments["message_ref"], _MESSAGE_REF)
    if "text" in arguments:
        _literal(arguments["text"], 4096)
    if action == "poll":
        _literal(arguments["question"], 300)
        options = arguments["options"]
        if not isinstance(options, (tuple, list)) or not 2 <= len(options) <= 12:
            raise ToolError("telegram_message_arguments_invalid")
        for value in options:
            _literal(value, 100)
        if len(set(options)) != len(options):
            raise ToolError("telegram_message_arguments_invalid")
    if action == "react" and arguments["emoji"] is not None:
        emoji = arguments["emoji"]
        if not isinstance(emoji, str) or emoji not in TELEGRAM_REACTION_EMOJIS:
            raise ToolError("telegram_message_arguments_invalid")
    if action in {"send_attachment", "send_tts"}:
        TelegramReplyTools.validate({key: arguments[key] for key in arguments
                                     if key not in {"action", "destination_ref"}})


@dataclass(frozen=True)
class _Target:
    reference: str
    route: TelegramRoute
    thread_id: int | None

    @classmethod
    def create(cls, conversation_ref, route, thread_id):
        return cls("tgdest_" + _digest([conversation_ref, thread_id])[:32], route, thread_id)


@dataclass(frozen=True)
class _Observed:
    message_id: int
    direction: str
    kind: str

    @property
    def actions(self):
        common = ["reply", "pin", "unpin"]
        if self.direction == "outgoing" and self.kind != "observed":
            common.append("delete")
            if self.kind == "text":
                common.extend(("edit", "react"))
        return common


def _message_ref(target, entry):
    return "tgmsg_" + _digest([target.reference, entry.direction, entry.message_id])[:32]


class TelegramMessageTools:
    def __init__(self, service):
        self.service = service
        self._activation = None
        self._recent = {}

    def definitions(self):
        return (ToolDefinition(TARGETS, _validate_page, self.targets),
                ToolDefinition(HISTORY, lambda args: _validate_page(args, history=True),
                               self.history),
                ToolDefinition(MESSAGE, _validate_action, self.execute, requires_confirmation=True))

    @staticmethod
    def specs():
        target = {"type": "string", "pattern": "^tgdest_[a-f0-9]{32}$"}
        limit = {"type": "integer", "minimum": 1, "maximum": _MAX_HISTORY}
        return (
            ToolSpec(TARGETS, "Lista destinos Telegram admitidos y temas de sólo salida. "
                     "Usa chat_id sólo si el dueño indicó un ID concreto. Devuelve referencias "
                     "de la activación actual, sin consultar Telegram.",
                     {"type": "object", "properties": {"limit": limit,
                         "chat_id": {"type": "integer"}, "offset": {
                         "type": "integer", "minimum": 0, "maximum": _MAX_TARGETS}},
                      "additionalProperties": False}),
            ToolSpec(HISTORY, "Lista referencias de mensajes observados por Jarvis en un destino "
                     "de message_targets. Devuelve metadatos y acciones, sin texto ni historial "
                     "remoto.", {"type": "object", "properties": {
                         "destination_ref": target, "limit": limit},
                         "required": ["destination_ref"], "additionalProperties": False}),
            ToolSpec(MESSAGE,
                     "Opera en un destination_ref de message_targets con aprobación nueva. "
                     "send/reply/edit usan text. reply/edit/delete/react/pin/unpin usan "
                     "message_ref de message_history. react usa emoji o null para retirar. "
                     "poll usa question y options para una encuesta anónima. send_attachment "
                     "usa attachment_id y sha256 del chat local, caption y delivery opcionales. "
                     "send_tts envía el WAV generado por tts en este chat privado como archivo "
                     "una sola vez por destino con adjuntos habilitados. Usa exclusivamente "
                     "action, destination_ref, attachment_id y sha256. Requiere otra aprobación. "
                     "El acuse de Telegram es externo. No repitas un resultado incierto.",
                     {"type": "object", "properties": {
                         "action": {"enum": list(_FIELDS)}, "destination_ref": target,
                         "message_ref": {"type": "string", "pattern": "^tgmsg_[a-f0-9]{32}$"},
                         "text": {"type": "string", "minLength": 1, "maxLength": 4096},
                         "question": {"type": "string", "minLength": 1, "maxLength": 300},
                         "options": {"type": "array", "minItems": 2, "maxItems": 12,
                                     "uniqueItems": True, "items": {"type": "string",
                                         "minLength": 1, "maxLength": 100}},
                         "emoji": {"enum": [None, *sorted(TELEGRAM_REACTION_EMOJIS)]},
                         "attachment_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                         "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                         "caption": {"type": "string", "maxLength": 1024},
                         "delivery": {"enum": ["document", "voice"]},
                     }, "required": ["action", "destination_ref"], "additionalProperties": False}),
        )

    def _targets(self, run_id):
        channel, routes = self.service.telegram_conversations._routes(run_id)
        self._pin_activation(channel)
        return channel, [
            _Target.create(reference, route, thread)
            for reference, route in routes
            for thread in (route.message_thread_id, *route.outbound_thread_ids)
        ]

    def _pin_activation(self, channel):
        if self._activation != channel._activation_id:
            self._activation = channel._activation_id
            self._recent.clear()

    def _resolve(self, run_id, reference):
        channel, targets = self._targets(run_id)
        matches = [target for target in targets if target.reference == reference]
        if len(matches) != 1:
            raise TelegramError("telegram_message_destination_unavailable")
        return channel, matches[0]

    def _remember(self, channel, target, entry, *, removed=False):
        if channel._activation_id is None:
            return
        self._pin_activation(channel)
        key = target.reference, entry.message_id
        self._recent.pop(key, None)
        self._recent[key] = None if removed else entry
        if len(self._recent) > _MAX_RECENT:
            self._recent.pop(next(iter(self._recent)))

    def _observed(self, channel, target):
        recent = {message_id: entry for (reference, message_id), entry in reversed(
            self._recent.items()) if reference == target.reference}
        if target.thread_id == target.route.message_thread_id:
            route = target.route
            for row in channel.journal.history(limit=100):
                if (row["chat_id"] != route.chat_id or row["session_id"] != route.session_id
                        or row["agent_id"] != route.agent_id or row["status"] == "ignored"
                        or row["route_revision"] != route.revision
                        or row.get("message_thread_id") != target.thread_id
                        or row.get("chat_type", "private") != route.chat_type
                        or (route.chat_type != "private"
                            and row.get("sender_id") not in route.allowed_sender_ids)):
                    continue
                outgoing = row["outgoing_message_id"]
                if (outgoing is not None and row["status"] == "completed"
                        and row["outcome"] == "known"):
                    recent.setdefault(outgoing, _Observed(outgoing, "outgoing", "observed"))
                incoming = row["message_id"]
                recent.setdefault(incoming, _Observed(incoming, "incoming", "message"))
        return {_message_ref(target, entry): entry
                for entry in recent.values() if entry is not None}

    def _message(self, channel, target, arguments):
        if "message_ref" not in arguments:
            return None
        entry = self._observed(channel, target).get(arguments["message_ref"])
        if entry is None or arguments["action"] not in entry.actions:
            raise TelegramError("telegram_message_not_admitted")
        return entry

    def _review_speech(self, operation, ref, channel, target, row, *, claim=False):
        if (not self.service.tts_tools.private_chat(operation.run_id)
                or row.source != TTS_SOURCE or row.source_kind != "audio"
                or row.kind != "audio" or row.mime != "audio/wav"
                or row.ingress_run_id is None or row.byte_length > SPEECH_MAX_BYTES
                or row.name != f"voz-{row.attachment_id[:12]}.wav"):
            raise TelegramError("tts_delivery_source_unconfirmed")
        # Route references intentionally expire. A delivery must stay consumed
        # for the same bot, chat and topic even if the channel reconnects.
        destination = _digest([channel.client.identity.bot_id, target.route.chat_id,
                               target.thread_id])
        self.service.store.review_speech_dispatch(
            ref, operation.run_id, synthesis_run_id=row.ingress_run_id,
            attachment_id=row.attachment_id, sha256=row.sha256, byte_length=row.byte_length,
            destination_hash=destination, claim_operation=operation.operation_id if claim else None,
        )

    def _manifest(self, operation, ref, channel, target, arguments):
        if arguments["action"] not in {"send_attachment", "send_tts"}:
            return None
        if not target.route.allow_attachments:
            raise TelegramError("telegram_message_attachments_disabled")
        store = self.service._media_store()
        scope = self.service._media_scope(ref)
        for row in store.list(scope, guard=self.service._assert_workspace_current):
            if (row.attachment_id == arguments["attachment_id"] and not row.revoked
                    and row.sha256 == arguments["sha256"]
                    and 1 <= row.byte_length <= MAX_ATTACHMENT_BYTES):
                if arguments.get("delivery") == "voice" and (
                        row.kind != "audio" or row.mime != "audio/ogg"):
                    raise TelegramError("telegram_voice_format_invalid")
                if row.source == TTS_SOURCE or arguments["action"] == "send_tts":
                    self._review_speech(operation, ref, channel, target, row)
                return row
        raise TelegramError("telegram_attachment_identity_changed")

    def approval_destination(self, operation, client_id):
        if (operation.tool_name != MESSAGE or client_id is None
                or client_id != self.service._run_clients.get(operation.run_id)):
            return None
        try:
            ref = self.service._refs[operation.run_id]
            if ref.session_id != operation.session_id:
                return None
            args = json.loads(operation.arguments_json)
            _validate_action(args)
            channel, target = self._resolve(operation.run_id, args["destination_ref"])
            entry = self._message(channel, target, args)
            manifest = self._manifest(operation, ref, channel, target, args)
        except (KeyError, StateError, ValueError):
            return None
        return self._destination(operation, args, channel, target, entry, manifest)

    @staticmethod
    def _destination(operation, args, channel, target, entry, manifest):
        identity, route = channel.client.identity, target.route
        attachment = None if manifest is None else {
            "attachment_id": manifest.attachment_id, "sha256": manifest.sha256,
            "name": manifest.name, "bytes": manifest.byte_length, "mime": manifest.mime,
        }
        if manifest is not None and manifest.source == TTS_SOURCE:
            attachment.update(source=TTS_SOURCE, tts_run_id=manifest.ingress_run_id)
        value = {
            "destination_ref": target.reference, "action": args["action"],
            "chat_id": route.chat_id, "chat_type": route.chat_type,
            "message_thread_id": target.thread_id, "bot_id": identity.bot_id,
            "bot_username": identity.username, "route_revision": route.revision,
            "message_id": entry.message_id if entry else None, "attachment": attachment,
        }
        value["digest"] = _digest([operation.digest, channel._activation_id, value])
        return value

    async def targets(self, arguments, cancellation):
        limit, offset = _validate_page(arguments)
        try:
            operation, _ = self.service._model_control_scope(TARGETS)
            _, targets = self._targets(operation.run_id)
            chat_id = arguments.get("chat_id")
            rows = [{"destination_ref": item.reference, "chat_type": item.route.chat_type,
                     "message_thread_id": item.thread_id,
                     "outbound_only": item.thread_id != item.route.message_thread_id,
                     "attachments": item.route.allow_attachments} for item in targets
                    if chat_id is None or item.route.chat_id == chat_id]
            if cancellation.is_set():
                raise asyncio.CancelledError
            return ToolResult(TARGETS, True, True, output=json.dumps({
                "destinations": rows[offset:offset + limit], "has_more": len(rows) > offset + limit,
            }))
        except (StateError, ValueError):
            return ToolResult(TARGETS, False, False,
                              error="telegram_message_destination_unavailable")

    async def history(self, arguments, cancellation):
        limit, _ = _validate_page(arguments, history=True)
        try:
            operation, _ = self.service._model_control_scope(HISTORY)
            channel, target = self._resolve(operation.run_id, arguments["destination_ref"])
            rows = [{"message_ref": reference, "direction": entry.direction, "kind": entry.kind,
                     "actions": entry.actions}
                    for reference, entry in self._observed(channel, target).items()]
            if cancellation.is_set():
                raise asyncio.CancelledError
            return ToolResult(HISTORY, True, True, output=json.dumps({
                "messages": rows[:limit], "has_more": len(rows) > limit,
            }))
        except (StateError, ValueError):
            return ToolResult(HISTORY, False, False,
                              error="telegram_message_destination_unavailable")

    async def execute(self, arguments, cancellation):
        _validate_action(arguments)
        action, reference = arguments["action"], arguments["destination_ref"]
        channel, dispatched, speech = None, False, {}

        def failure(error, unknown):
            if unknown and channel is not None:
                channel.error_code = "telegram_message_effect_unconfirmed"
                channel._stop.set()
                channel._send_tickets.clear()
            return ToolResult(MESSAGE, False, False, error=error,
                              output=json.dumps(speech) if dispatched and speech else "",
                              effect_status="unknown" if unknown else "known")

        try:
            operation, _ = self.service._model_control_scope(MESSAGE)
            check_tool_authority(MESSAGE, arguments)
            ref = self.service._refs[operation.run_id]
            channel, target = self._resolve(operation.run_id, reference)
            entry = self._message(channel, target, arguments)
            manifest = self._manifest(operation, ref, channel, target, arguments)
            review_digest = current_tool_review_digest()

            def require_review():
                destination = self._destination(
                    operation, arguments, channel, target, entry, manifest)
                if destination["digest"] != review_digest:
                    raise TelegramError("telegram_message_review_changed")

            def guard():
                if cancellation.is_set():
                    raise asyncio.CancelledError
                self.service._model_control_scope(MESSAGE)
                check_tool_authority(MESSAGE, arguments)
                if self._resolve(operation.run_id, reference) != (channel, target):
                    raise TelegramError("telegram_message_destination_unavailable")
                if entry != self._message(channel, target, arguments):
                    raise TelegramError("telegram_message_not_admitted")
                require_review()

            guard()
            parameters = {key: arguments[key] for key in ("text", "question", "options", "emoji")
                          if key in arguments}
            if entry is not None:
                parameters["message_id"] = entry.message_id
            if manifest is not None:
                store, scope = self.service._media_store(), self.service._media_scope(ref)
                source = store.read(scope, manifest.attachment_id, manifest.sha256,
                                    guard=guard, cancellation=cancellation)
                if source.manifest != manifest:
                    raise TelegramError("telegram_attachment_identity_changed")
                if manifest.source == TTS_SOURCE:
                    speech_wav(source.payload)
                    speech = {"attachment_id": manifest.attachment_id, "sha256": manifest.sha256,
                              "tts_run_id": manifest.ingress_run_id, "permits_replay": False}
                parameters.update(payload=source.payload, name=manifest.name, mime=manifest.mime,
                                  caption=arguments.get("caption", ""),
                                  delivery=arguments.get("delivery", "document"))

            def before_dispatch():
                nonlocal dispatched
                guard()
                if manifest is not None:
                    current = store.read(scope, manifest.attachment_id, manifest.sha256,
                                         guard=guard, cancellation=cancellation)
                    if current.manifest != manifest or current.payload != source.payload:
                        raise TelegramError("telegram_attachment_identity_changed")
                check_tool_authority(MESSAGE, arguments, commit=True)
                if speech:
                    self._review_speech(operation, ref, channel, target, manifest, claim=True)
                dispatched = True

            result = await channel.perform_message_action(
                target.route, target.thread_id, "send_attachment" if speech else action,
                parameters, before_dispatch=before_dispatch,
            )
            if not dispatched or (action in _NEW and (type(result) is not int
                    or not 1 <= result < 2**31)) or (action not in _NEW and result is not True):
                return failure("telegram_message_ack_invalid", True)
            if action in _NEW:
                entry = _Observed(result, "outgoing", _NEW[action])
                self._remember(channel, target, entry)
            if action == "delete":
                self._remember(channel, target, entry, removed=True)
            return ToolResult(MESSAGE, True, False, output=json.dumps({
                "action": action, "destination_ref": reference, "delivery": "telegram_api_ack",
                "independently_verified": False, "message_ref": _message_ref(target, entry),
                **speech,
            }, separators=(",", ":")))
        except asyncio.CancelledError as error:
            receipt = failure("telegram_message_cancelled",
                              dispatched or getattr(error, "effect_status", "known") == "unknown")
            if cancellation.is_set() or asyncio.current_task().cancelling():
                raise ToolCancelled(receipt) from None
            return receipt
        except TelegramError as error:
            return failure(error.code, error.effect_status == "unknown")
        except StateError as error:
            return failure(error.code, dispatched)
        except (MediaError, ToolError) as error:
            return failure(str(error), dispatched)
        except Exception:
            return failure("telegram_message_effect_unconfirmed" if dispatched
                           else "telegram_message_destination_unavailable", dispatched)
