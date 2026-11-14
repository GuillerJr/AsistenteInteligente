"""Owner-reviewed public web search with a single fixed provider."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping

from jarvis_core.parallel_search import (
    SEARCH_MAX_RESULTS,
    SEARCH_PROVIDER,
    SEARCH_QUERY_BYTES,
    search_parallel,
    validate_search_request,
)
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.tools import (
    ToolCancelled,
    ToolError,
    ToolSpec,
    check_tool_authority,
    revalidate_committed_tool_authority,
)
from jarvis_core.web import WebError

WEB_SEARCH_TOOL = "web_search"
WEB_SEARCH_DEFAULT_RESULTS = 5
WEB_SEARCH_RECEIPT_BYTES = 16384


def _validate(arguments):
    if (not isinstance(arguments, Mapping) or set(arguments) - {"query", "limit"}
            or "query" not in arguments):
        raise ToolError("web_search_arguments_invalid")
    validate_search_request(arguments["query"], arguments.get("limit", WEB_SEARCH_DEFAULT_RESULTS))


class WebSearchTools:
    def __init__(self, service):
        self.service = service
        self.transport = search_parallel
        self._active = set()

    def definition(self):
        return ToolDefinition(WEB_SEARCH_TOOL, _validate, self.execute, requires_confirmation=True)

    @staticmethod
    def spec():
        return ToolSpec(
            WEB_SEARCH_TOOL, "Busca en la web pública con Parallel Search sin clave, "
            "tras aprobar la consulta exacta. Devuelve hasta ocho fuentes públicas HTTPS, "
            "con título y extracto externo sin verificar. No abre las páginas ni genera una "
            "respuesta. "
            "Usa las URL como referencias y distingue el extracto de la fuente "
            "consultada. Límite por defecto: cinco.",
            {"type": "object", "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": SEARCH_QUERY_BYTES},
                "limit": {"type": "integer", "minimum": 1, "maximum": SEARCH_MAX_RESULTS},
            }, "required": ["query"], "additionalProperties": False},
        )

    def allowed(self, run_id):
        service = self.service
        if (service._closing or service._maintenance or not service._delegation_wait_allowed(run_id)
                or run_id in service.session_sends.steered_runs):
            return False
        ref = service._refs[run_id]
        return (not service.store.get_session(ref).archived
                and not service.telegram_uses_session(ref))

    async def execute(self, arguments, cancellation):
        service = self.service
        try:
            operation, _ = service._model_control_scope(WEB_SEARCH_TOOL)
            if not self.allowed(operation.run_id):
                raise ValueError("web_search_scope_changed")
        except (RpcError, ValueError):
            return ToolResult(WEB_SEARCH_TOOL, False, False, error="web_search_unavailable")
        if len(self._active) >= 2:
            return ToolResult(WEB_SEARCH_TOOL, False, False, error="web_search_capacity")
        dispatched = False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 15

        def guard(*, commit=False):
            nonlocal dispatched
            if cancellation.is_set():
                raise asyncio.CancelledError
            if loop.time() >= deadline:
                raise TimeoutError
            service._model_control_scope(WEB_SEARCH_TOOL)
            if not self.allowed(operation.run_id):
                raise ValueError("web_search_scope_changed")
            if dispatched:
                if commit:
                    raise ToolError("web_search_already_dispatched")
                revalidate_committed_tool_authority(WEB_SEARCH_TOOL, arguments)
            else:
                check_tool_authority(WEB_SEARCH_TOOL, arguments, commit=commit)
                dispatched = commit

        self._active.add(operation.operation_id)
        try:
            guard()
            rows = await self.transport(
                arguments["query"], arguments.get("limit", WEB_SEARCH_DEFAULT_RESULTS),
                guard=guard, deadline=deadline,
            )
            guard()
            if not dispatched:
                raise ToolError("web_search_dispatch_unconfirmed")
            output = json.dumps({
                "provider": SEARCH_PROVIDER, "results": rows,
                "source_status": "external_unverified", "permits_replay": False,
            }, ensure_ascii=False, separators=(",", ":"))
            if len(output.encode()) > WEB_SEARCH_RECEIPT_BYTES:
                raise WebError("web_search_response_limit", uncertain=True)
            return ToolResult(WEB_SEARCH_TOOL, True, False, output=output)
        except asyncio.CancelledError:
            raise ToolCancelled(ToolResult(
                WEB_SEARCH_TOOL, False, False, error="web_search_cancelled",
                effect_status="unknown" if dispatched else "known",
            )) from None
        except WebError as error:
            return ToolResult(WEB_SEARCH_TOOL, False, False, error=error.code,
                              effect_status="unknown" if error.uncertain else "known")
        except (RpcError, TimeoutError, ValueError):
            error = "web_search_unconfirmed" if dispatched else "web_search_unavailable"
            return ToolResult(WEB_SEARCH_TOOL, False, False, error=error,
                              effect_status="unknown" if dispatched else "known")
        finally:
            self._active.discard(operation.operation_id)
