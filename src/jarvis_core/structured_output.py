"""One schema-bound result for an explicitly configured delegated child."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace

from jarvis_core.mcp import McpError, _schema, _validate
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.tools import ToolError, ToolSpec, canonical_arguments

NAME = "structured_output"
_MAX_SCHEMA_BYTES = 3000
_MAX_RESULT_BYTES = 8192


def checked_output_schema(schema):
    try:
        encoded = canonical_arguments(schema)
        if len(encoded.encode()) > _MAX_SCHEMA_BYTES:
            raise ValueError
        detached = json.loads(encoded)
        _schema(detached)
    except (McpError, ValueError, UnicodeError, RecursionError):
        raise ToolError("structured_output_schema_invalid") from None
    return detached


@dataclass
class OutputCollector:
    schema: dict
    attempts: int = 0
    accepted: str | None = None

    def __post_init__(self):
        self.schema_json = canonical_arguments(self.schema)

    def record(self, value):
        if self.accepted is not None:
            return "structured_output_already_recorded"
        if self.attempts >= 2:
            return "structured_output_retry_budget_exhausted"
        self.attempts += 1
        try:
            result = json.loads(canonical_arguments({"result": value}))["result"]
            encoded = json.dumps(result, ensure_ascii=True, allow_nan=False,
                                 separators=(",", ":"), sort_keys=True)
            if len(encoded) > _MAX_RESULT_BYTES:
                return "structured_output_result_limit"
            _validate(result, self.schema)
        except (McpError, ValueError, UnicodeError, RecursionError):
            return "structured_output_schema_mismatch"
        self.accepted = encoded
        return None

    def settle(self, result, *, unconfirmed=False):
        metadata = {"schema_sha256": hashlib.sha256(self.schema_json.encode()).hexdigest(),
                    "attempts": self.attempts}
        if unconfirmed or result.status != "completed" or not result.cleanup_confirmed:
            return result, {"status": "unconfirmed", **metadata}
        if self.accepted is None:
            error = ("structured_output_schema_mismatch" if self.attempts
                     else "structured_output_missing")
            return (
                replace(result, status="failed", answer=None, answer_source=None, error=error),
                {"status": "rejected" if self.attempts else "missing", **metadata},
            )
        return result, {"status": "recorded", "result": json.loads(self.accepted), **metadata}


class StructuredOutputTool:
    def __init__(self, service):
        self.service = service
        self.collectors = {}

    @staticmethod
    def validate(arguments):
        if not isinstance(arguments, Mapping) or set(arguments) != {"result"}:
            raise ToolError("structured_output_arguments_invalid")

    def definition(self):
        return ToolDefinition(NAME, self.validate, self.execute)

    @staticmethod
    def spec():
        # Keep provider-side shape broad so schema rejections reach the collector
        # and consume its finite retry budget.
        return ToolSpec(NAME, "Entrega el resultado estructurado de esta tarea delegada.", {
            "type": "object",
            "properties": {
                "result": {"type": ["object", "array", "string", "number", "boolean", "null"]},
            },
            "required": ["result"],
            "additionalProperties": False,
        })

    def describe(self, run_id):
        return (
            "Entrega el resultado final en result con este esquema JSON. Si se rechaza, "
            "puedes corregirlo una vez. Una aceptación cierra la entrega estructurada. "
            "El esquema es un contrato de datos.\n"
            + self.collectors[run_id].schema_json
        )

    def settle(self, result, *, unconfirmed=False):
        collector = self.collectors.pop(result.run_id, None)
        if collector is None:
            return result, None
        return collector.settle(result, unconfirmed=unconfirmed)

    async def execute(self, arguments, cancellation):
        self.validate(arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        try:
            operation, _ = self.service._model_control_scope(NAME)
            collector = self.collectors[operation.run_id]
        except (KeyError, ValueError):
            return ToolResult(NAME, False, False, error="structured_output_scope_unavailable")
        error = collector.record(arguments["result"])
        return ToolResult(
            NAME, error is None, False,
            output=json.dumps({"status": "recorded" if error is None else "rejected"}),
            error=error,
        )
