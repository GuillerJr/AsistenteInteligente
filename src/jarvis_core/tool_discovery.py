"""Read-only metadata from the tools actually offered to a live model run."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections.abc import Mapping

from jarvis_core.codex import MAX_DYNAMIC_TOOL_BYTES, MAX_DYNAMIC_TOOLS, USER_INPUT_WIRE_NAME
from jarvis_core.device_node_effects import NODES_TOOL
from jarvis_core.native_tools import DESKTOP_SEQUENCE_TOOLS
from jarvis_core.pdf_tools import PDF_TOOL
from jarvis_core.portal_tools import PORTAL_MODEL_TOOLS, PORTAL_TOOL
from jarvis_core.product_tools import DASHBOARD_READ_TOOL, DASHBOARD_TOOL
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.screen_tools import SCREEN_TOOL
from jarvis_core.secret_management import SECRETS_TOOL
from jarvis_core.session_admin_tools import SESSIONS_TOOL
from jarvis_core.session_send import SESSIONS_SEND_TOOL
from jarvis_core.session_yield import SESSIONS_YIELD_TOOL
from jarvis_core.setup_assistant import TOOL as SETUP_TOOL
from jarvis_core.subagent_controls import SUBAGENTS_TOOL
from jarvis_core.telegram_conversation_tools import TELEGRAM_DELIVERY_TOOLS
from jarvis_core.telegram_message_tools import MESSAGE, TELEGRAM_MESSAGE_TOOLS
from jarvis_core.theme_tools import THEME_TOOL
from jarvis_core.tools import ToolError, ToolSpec
from jarvis_core.tts_tools import TTS_TOOL
from jarvis_core.web_search_tools import WEB_SEARCH_TOOL

_SEARCH = "tool_search"
_DESCRIBE = "tool_describe"
_CONTROLS = {_SEARCH, _DESCRIBE, "structured_output"}
_MAX_HITS = 20
_DEFAULT_HITS = 5
_MAX_QUERIES = 6
_MAX_QUERY_BYTES = 240
_MAX_DESCRIPTOR_BYTES = 32768
_TOOL_ID = re.compile(r"[a-z][a-z0-9_]{2,63}")
_INVOCATION_ALIASES = {"request_user_input": USER_INPUT_WIRE_NAME}

# Preserve the established tools and connected MCP catalog. Trim the recent
# additions only when the provider's envelope cannot include them all.
_SHEDDABLE = (
    "gateway_status", "session_status", "sessions_search", "desktop_sequence", "canvas", "gateway",
    NODES_TOOL, SETUP_TOOL, PDF_TOOL, PORTAL_TOOL, SCREEN_TOOL, SESSIONS_TOOL, SESSIONS_SEND_TOOL,
    "nodes_status",
    DASHBOARD_TOOL,
    "github_publication_files",
    "skills_search", "agents_wait", SUBAGENTS_TOOL, THEME_TOOL, TTS_TOOL, WEB_SEARCH_TOOL,
    "automations",
    "browser_action_batch", "browser_dialog",
    "browser_upload",
    "terminal_resize", "gateway_config", "goals_status", "sessions_list", "skill_workshop",
    "dismiss_task", "node_notify", "node_describe", "terminal_input", "terminal_close",
    "terminal_read", "terminal_list", MESSAGE, "conversations_send", "conversations_list",
    "request_github_credential", SECRETS_TOOL,
    "sessions_history", "sessions_create", "personal_instructions", "skills_read",
    SESSIONS_YIELD_TOOL,
    "update_goal", "create_goal", "get_goal", "memory_get", "workspace_grep", "workspace_glob",
    "tool_describe", "tool_search",
)
_SHEDDABLE_GROUPS = {
    DASHBOARD_TOOL: (DASHBOARD_TOOL, DASHBOARD_READ_TOOL),
    PORTAL_TOOL: PORTAL_MODEL_TOOLS,
    "desktop_sequence": DESKTOP_SEQUENCE_TOOLS,
    "conversations_send": TELEGRAM_DELIVERY_TOOLS,
    MESSAGE: TELEGRAM_MESSAGE_TOOLS,
}


def fit_model_tool_specs(specs, mcp_names=()):
    remaining = {spec["name"]: spec for spec in specs}
    # Each row accounts for two separator bytes. For a nonempty list the
    # final row's separator accounts for the enclosing brackets.
    sizes = {name: len(json.dumps(spec, ensure_ascii=False).encode()) + 2
             for name, spec in remaining.items()}
    total = sum(sizes.values())
    large_mcp = sorted(set(mcp_names) & sizes.keys(), key=lambda name: (-sizes[name], name))
    for name in (*_SHEDDABLE, *large_mcp):
        if len(remaining) <= MAX_DYNAMIC_TOOLS and total <= MAX_DYNAMIC_TOOL_BYTES:
            break
        group = _SHEDDABLE_GROUPS.get(name, (name,))
        for item in group:
            if remaining.pop(item, None) is not None:
                total -= sizes[item]
    return tuple(remaining.values())


def _tokens(value):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", plain)


def _query(value, limit):
    if (not isinstance(value, str) or "\0" in value
            or len(value.encode()) > _MAX_QUERY_BYTES or not _tokens(value)
            or type(limit) is not int or not 1 <= limit <= _MAX_HITS):
        raise ToolError("tool_discovery_query_invalid")
    return value, limit


def _queries(arguments):
    if not isinstance(arguments, Mapping) or set(arguments) - {"query", "queries", "limit"}:
        raise ToolError("tool_discovery_query_invalid")
    query, batch, limit = (arguments.get(key) for key in ("query", "queries", "limit"))
    requests = []
    if query is not None:
        requests.append(_query(query, _DEFAULT_HITS if limit is None else limit))
    elif limit is not None:
        raise ToolError("tool_discovery_query_invalid")
    if batch is not None:
        if not isinstance(batch, (list, tuple)) or not 1 <= len(batch) <= _MAX_QUERIES:
            raise ToolError("tool_discovery_query_invalid")
        for item in batch:
            if (not isinstance(item, Mapping) or "query" not in item
                    or set(item) - {"query", "limit"}):
                raise ToolError("tool_discovery_query_invalid")
            requests.append(_query(item["query"], item.get("limit", _DEFAULT_HITS)))
    if not requests or len(requests) > _MAX_QUERIES or sum(n for _, n in requests) > _MAX_HITS:
        raise ToolError("tool_discovery_query_invalid")
    return requests


def _describe_id(arguments):
    if not isinstance(arguments, Mapping) or set(arguments) != {"id"}:
        raise ToolError("tool_discovery_id_invalid")
    value = arguments["id"]
    if not isinstance(value, str) or not _TOOL_ID.fullmatch(value):
        raise ToolError("tool_discovery_id_invalid")
    return value


def _rank(query, row):
    words = set(_tokens(query))
    name = row["name"]
    name_words = set(_tokens(name))
    found = name_words | set(_tokens(row["description"]))
    if not words <= found:
        return None
    return (query.strip().casefold() != name, -len(words & name_words), name)


def _matches(query, limit, rows):
    matches = [(rank, row) for row in rows if (rank := _rank(query, row)) is not None]
    matches.sort(key=lambda match: match[0])
    return [{
        "id": row["name"],
        "name": row["name"],
        "invoke_as": row["invoke_as"],
        "description": row["description"][:240],
        "required": [field for field in row["inputSchema"].get("required", ())[:8]
                     if len(field.encode()) <= 64],
        "requires_confirmation": row["requires_confirmation"],
    } for _, row in matches[:limit]]


class ToolDiscovery:
    def __init__(self, service):
        self.service = service

    def definitions(self):
        return (
            ToolDefinition(_SEARCH, _queries, self.search),
            ToolDefinition(_DESCRIBE, _describe_id, self.describe),
        )

    def specs(self):
        query = {"type": "string", "maxLength": _MAX_QUERY_BYTES}
        limit = {"type": "integer", "minimum": 1, "maximum": _MAX_HITS}
        return (
            ToolSpec(_SEARCH,
                "Busca por nombre o descripción entre las herramientas de este turno. "
                "Acepta query o un lote queries con un máximo de 20 resultados en total. "
                "Para obtener el esquema usa tool_describe. Invoca cada herramienta "
                "directamente con el nombre invoke_as. Buscar no cambia los permisos.",
                {"type": "object", "properties": {
                    "query": query, "limit": limit,
                    "queries": {"type": "array", "minItems": 1, "maxItems": _MAX_QUERIES,
                                "items": {"type": "object", "properties": {
                                    "query": query, "limit": limit},
                                    "required": ["query"], "additionalProperties": False}},
                }, "additionalProperties": False}),
            ToolSpec(_DESCRIBE,
                "Consulta el esquema y la confirmación de una herramienta ya ofrecida "
                "al turno mediante su ID exacto.",
                {"type": "object", "properties": {
                    "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{2,63}$"},
                }, "required": ["id"], "additionalProperties": False}),
        )

    def _rows(self, name, cancellation):
        if cancellation.is_set():
            raise asyncio.CancelledError
        try:
            operation, handle = self.service._model_control_scope(name)
            specs = self.service._model_tool_specs(operation.run_id, handle.offered_tools)
            confirmation = {tool.name: tool.requires_confirmation
                            for tool in self.service.catalog.definitions()}
        except ValueError:
            return None
        return [
            {**spec, "requires_confirmation": confirmation[spec["name"]],
             "invoke_as": _INVOCATION_ALIASES.get(spec["name"], spec["name"])}
            for spec in specs if spec["name"] not in _CONTROLS
        ]

    async def search(self, arguments, cancellation):
        requests = _queries(arguments)
        rows = self._rows(_SEARCH, cancellation)
        if rows is None:
            return ToolResult(_SEARCH, False, False, error="tool_discovery_scope_unavailable")
        results = [{"query": query, "matches": _matches(query, limit, rows)}
                   for query, limit in requests]
        return ToolResult(_SEARCH, True, False, output=json.dumps(
            {"results": results}, ensure_ascii=False))

    async def describe(self, arguments, cancellation):
        name = _describe_id(arguments)
        rows = self._rows(_DESCRIBE, cancellation)
        if rows is None:
            return ToolResult(_DESCRIBE, False, False, error="tool_discovery_scope_unavailable")
        row = next((row for row in rows if row["name"] == name), None)
        if row is None:
            return ToolResult(_DESCRIBE, False, False, error="tool_not_offered")
        output = json.dumps({"tool": {"id": name, **row}}, ensure_ascii=False)
        if len(output.encode()) > _MAX_DESCRIPTOR_BYTES:
            return ToolResult(_DESCRIBE, False, False, error="tool_descriptor_limit")
        return ToolResult(_DESCRIBE, True, False, output=output)
