"""Read-only metadata from the tools actually offered to a live model run."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections.abc import Mapping

from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.tools import ToolError, ToolSpec

_SEARCH = "tool_search"
_DESCRIBE = "tool_describe"
_CONTROLS = {_SEARCH, _DESCRIBE, "structured_output"}
_MAX_HITS = 20
_DEFAULT_HITS = 5
_MAX_QUERIES = 6
_MAX_QUERY_BYTES = 240
_MAX_DESCRIPTOR_BYTES = 32768
_TOOL_ID = re.compile(r"[a-z][a-z0-9_]{2,63}")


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
                "directamente con su nombre ofrecido. Buscar no cambia los permisos.",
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
            {**spec, "requires_confirmation": confirmation[spec["name"]]}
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
