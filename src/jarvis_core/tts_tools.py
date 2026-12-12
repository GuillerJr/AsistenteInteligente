"""Review local speech and publish one verified audio attachment."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Mapping

from jarvis_core.media_documents import MediaError
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.speech_audio import (
    SPEECH_COMMAND,
    SPEECH_MAX_BYTES,
    SPEECH_SCHEMA,
    SPEECH_SECONDS,
    speech_wav,
)
from jarvis_core.tools import ToolError, ToolSpec, revalidate_committed_tool_authority

TTS_TOOL = "tts"
TTS_SOURCE = "local_tts"
TTS_DEFAULT_LOCALE = "es-ES"
TTS_TEXT_BYTES = 1200
_LOCALE = r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{2,8})*"


def _validate(arguments):
    if (not isinstance(arguments, Mapping) or set(arguments) - {"text", "locale"}
            or "text" not in arguments):
        raise ToolError("tts_arguments_invalid")
    text = arguments["text"]
    if (not isinstance(text, str) or not text.strip() or "\0" in text
            or len(text.encode()) > TTS_TEXT_BYTES):
        raise ToolError("tts_text_invalid")
    locale = arguments.get("locale", TTS_DEFAULT_LOCALE)
    if not isinstance(locale, str) or len(locale) > 64 or re.fullmatch(_LOCALE, locale) is None:
        raise ToolError("tts_locale_invalid")


class TTSTools:
    def __init__(self, service):
        self.service = service

    def definition(self):
        return ToolDefinition(TTS_TOOL, _validate, self.execute, requires_confirmation=True)

    @staticmethod
    def spec():
        return ToolSpec(
            TTS_TOOL, "Sintetiza texto con una voz instalada de macOS y adjunta un WAV a "
            "este chat privado. Requiere aprobación nueva del texto y del idioma. "
            "Máximo 1200 bytes de texto, 45 segundos y 2 MiB. locale por defecto es-ES; "
            "requiere una voz de ese idioma exacto. No reproduce ni envía el archivo. "
            "Si el dueño solicita enviarlo a Telegram, usa message_targets y después "
            "message con action=send_tts, attachment_id y sha256 de este resultado. "
            "El envío del WAV requiere otra aprobación.",
            {"type": "object", "properties": {
                "text": {"type": "string", "minLength": 1, "maxLength": TTS_TEXT_BYTES},
                "locale": {"type": "string", "maxLength": 64, "pattern": f"^{_LOCALE}$"},
            }, "required": ["text"], "additionalProperties": False},
        )

    def private_chat(self, run_id):
        service = self.service
        if (service._closing or service._maintenance or not service._delegation_wait_allowed(run_id)
                or run_id in service.session_sends.steered_runs):
            return False
        ref = service._refs[run_id]
        return (not service.store.get_session(ref).archived
                and not service.telegram_uses_session(ref))

    def allowed(self, run_id):
        return (self.private_chat(run_id) and self.service.native_broker.speech_available(
            self.service._run_clients[run_id]))

    async def execute(self, arguments, cancellation):
        service = self.service
        operation, _ = service._model_control_scope(TTS_TOOL)
        ref = service._refs[operation.run_id]
        attachment_id = operation.operation_id
        locale = arguments.get("locale", TTS_DEFAULT_LOCALE)
        deadline = service.native_broker.clock() + SPEECH_SECONDS

        def guard():
            if cancellation.is_set():
                raise asyncio.CancelledError
            if not self.allowed(operation.run_id):
                raise ToolError("tts_worker_unavailable")
            if service.native_broker.clock() >= deadline:
                raise ToolError("tts_deadline")
            service._native_guard(operation.run_id)
            service._assert_workspace_current()

        def guard_publication():
            guard()
            revalidate_committed_tool_authority(TTS_TOOL, arguments)

        try:
            guard()
            store, scope = service._media_store(), service._media_scope(ref)
            result = await service.native_broker.execute(
                TTS_TOOL, SPEECH_COMMAND, {"text": arguments["text"], "locale": locale},
                arguments, cancellation, session_id=ref.session_id, run_id=operation.run_id,
                guard=guard, timeout=SPEECH_SECONDS,
            )
            if cancellation.is_set():
                raise asyncio.CancelledError
            if not result["succeeded"]:
                error = result.get("error")
                if result["effect_status"] == "unknown":
                    code = ("tts_cleanup_unconfirmed" if error == "speech_cleanup_unconfirmed"
                            else "tts_worker_unconfirmed")
                    return ToolResult(TTS_TOOL, False, False, error=code,
                                      effect_status="unknown")
                if (not isinstance(error, str)
                        or re.fullmatch(r"speech_[a-z_]{1,60}", error) is None):
                    error = "tts_worker_unavailable"
                return ToolResult(TTS_TOOL, False, False, error=error)
            guard_publication()
            payload = result.pop("_speech_payload", None)
            if (set(result) != {"schema", "succeeded", "verified", "effect_status", "bytes",
                                "sha256"}
                    or result["schema"] != SPEECH_SCHEMA or result["verified"] is not True
                    or result["effect_status"] != "known" or type(payload) is not bytes
                    or type(result["bytes"]) is not int
                    or result["bytes"] != len(payload) or len(payload) > SPEECH_MAX_BYTES
                    or result["sha256"] != hashlib.sha256(payload).hexdigest()):
                raise MediaError("tts_audio_unverified")
            rate, frames = speech_wav(payload)
            row = store.ingest_bytes(
                scope, payload, f"voz-{attachment_id[:12]}.wav", "audio/wav",
                attachment_id=attachment_id, guard=guard_publication,
                cancellation=cancellation, deadline=deadline, source=TTS_SOURCE,
                ingress_run_id=operation.run_id, source_kind="audio",
            )
            return ToolResult(TTS_TOOL, True, True, output=json.dumps({
                "attachment_id": row.attachment_id, "sha256": row.sha256,
                "bytes": row.byte_length, "name": row.name, "mime": row.mime,
                "locale": locale, "sample_rate": rate, "frames": frames,
                "duration_seconds": frames / rate, "storage": "chat_attachment",
                "permits_replay": False,
            }, separators=(",", ":")))
        except MediaError as error:
            output = (json.dumps({"attachment_id_unconfirmed": attachment_id,
                                  "permits_replay": False})
                      if error.effect_status == "unknown" else "")
            return ToolResult(TTS_TOOL, False, False, error=error.code,
                              output=output, effect_status=error.effect_status)
        except (RpcError, ValueError):
            return ToolResult(TTS_TOOL, False, False, error="tts_authority_unavailable")
