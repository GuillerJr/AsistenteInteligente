"""One approved download into the originating chat, with no automatic inspection."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.media_attachments import PUBLIC_PDF_SOURCE
from jarvis_core.media_documents import MediaError
from jarvis_core.pdf_transport import download_public_pdf, parse_pdf_url
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.state import StateError
from jarvis_core.tools import (
    ToolCancelled,
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)
from jarvis_core.web import WebError

PDF_TOOL = "pdf"


def pdf_download_allowed(service, run_id):
    client = service._run_clients.get(run_id)
    if (client is None or run_id not in service._refs
            or run_id in service._automation_run_guards
            or run_id in service._delegated_child_runs
            or run_id in service._telegram_run_context
            or service.host_tools.get(run_id) is not None):
        return False
    try:
        service.client_authority.lookup(client, scope="owner")
    except ClientIdentityError:
        return False
    return True


def _validate(args):
    if not isinstance(args, Mapping) or set(args) != {"url"}:
        raise ToolError("pdf_arguments_invalid")
    parse_pdf_url(args["url"])


class PdfTools:
    def __init__(self, service):
        self.service = service
        self.transport = download_public_pdf
        self._closed = False
        self._tasks: set[asyncio.Task] = set()

    def definitions(self):
        return (ToolDefinition(PDF_TOOL, _validate, self.execute, requires_confirmation=True),)

    def specs(self):
        return (ToolSpec(
            PDF_TOOL, "Descarga un PDF público de una URL HTTPS directa con aprobación nueva. "
            "Usa la URL canónica sin parámetros, fragmento ni credenciales. No sigue "
            "redirecciones. Hasta 16 MiB, como adjunto en este chat. Para leer el texto "
            "o páginas usa después media_inspect con attachment_id y sha256 y espera "
            "otra aprobación. El archivo es externo y no verificado.",
            {"type": "object", "properties": {"url": {"type": "string", "maxLength": 2048}},
             "required": ["url"], "additionalProperties": False},
        ),)

    async def execute(self, args, cancellation):
        _validate(args)
        service = self.service
        if self._closed or len(self._tasks) >= 2:
            return ToolResult(PDF_TOOL, False, False, error="pdf_download_unavailable")
        operation, _ = service._model_control_scope(PDF_TOOL)
        if not pdf_download_allowed(service, operation.run_id):
            return ToolResult(PDF_TOOL, False, False, error="pdf_owner_chat_required")
        ref = service._refs[operation.run_id]
        url = parse_pdf_url(args["url"])
        dispatched, stopping = False, False
        deadline = time.monotonic() + 20

        def guard(*, commit=False):
            nonlocal dispatched
            if stopping or cancellation.is_set() or self._closed:
                raise asyncio.CancelledError
            if time.monotonic() >= deadline:
                raise TimeoutError
            service._native_guard(operation.run_id)
            service._assert_workspace_current()
            if dispatched:
                if commit:
                    raise ToolError("pdf_dispatch_already_committed")
                revalidate_committed_tool_authority(PDF_TOOL, args)
            else:
                check_tool_authority(PDF_TOOL, args, commit=commit)
                dispatched = commit

        task = cancelled = None
        try:
            guard()
            store, scope = service._media_store(), service._media_scope(ref)
            task = asyncio.create_task(self.transport(url, guard=guard))
            self._tasks.add(task)
            cancelled = asyncio.create_task(cancellation.wait())
            await asyncio.wait((task, cancelled), return_when=asyncio.FIRST_COMPLETED)
            if cancellation.is_set():
                raise asyncio.CancelledError
            payload = task.result()
            guard()
            if not dispatched:
                raise WebError("pdf_download_unconfirmed", uncertain=True)
            row = store.ingest_bytes(
                scope, payload, f"pdf-{operation.operation_id[:12]}.pdf", "application/pdf",
                attachment_id=operation.operation_id, guard=guard,
                cancellation=cancellation, deadline=deadline, source=PUBLIC_PDF_SOURCE,
                ingress_run_id=operation.run_id, source_kind="document",
                source_url=url.canonical,
            )
            return ToolResult(PDF_TOOL, True, False, output=json.dumps({
                "attachment_id": row.attachment_id, "sha256": row.sha256,
                "url": row.source_url, "bytes": row.byte_length, "name": row.name,
                "mime": row.mime, "verification": "external_untrusted",
                "inspection_required": True,
            }, separators=(",", ":")))
        except asyncio.CancelledError:
            stopping = True
            raise ToolCancelled(ToolResult(
                PDF_TOOL, False, False, error="pdf_download_cancelled",
                effect_status="unknown" if dispatched else "known",
            )) from None
        except MediaError as error:
            output = (json.dumps({"attachment_id_unconfirmed": operation.operation_id})
                      if error.effect_status == "unknown" else "")
            return ToolResult(PDF_TOOL, False, False, error=error.code, output=output,
                              effect_status=error.effect_status)
        except WebError as error:
            return ToolResult(PDF_TOOL, False, False, error=error.code,
                              effect_status="unknown" if error.uncertain else "known")
        except (TimeoutError, OSError, StateError, ValueError) as error:
            code = ("pdf_download_timeout" if isinstance(error, TimeoutError)
                    else "pdf_download_unavailable")
            return ToolResult(PDF_TOOL, False, False, error=code,
                              effect_status="unknown" if dispatched else "known")
        finally:
            stopping = True
            if task is not None:
                task.cancel()
                cancelled.cancel()
                await asyncio.gather(task, cancelled, return_exceptions=True)
                self._tasks.discard(task)

    async def aclose(self):
        self._closed = True
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
