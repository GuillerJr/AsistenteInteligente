"""Exact owner reviews and chat custody for a node's bounded effects."""

from __future__ import annotations

import base64
import json

from jarvis_core.device_node_contract import (
    MAX_ATTACHMENT_BYTES,
    DeviceNodeError,
    decode_base64,
    digest_json,
    exact,
    hex_value,
    identifier,
)
from jarvis_core.media_documents import MediaError
from jarvis_core.runtime import ToolResult
from jarvis_core.state import StateError
from jarvis_core.tools import current_tool_review_digest

NODES_TOOL = "nodes"
NODE_DESTINATION_FIELDS = ("node_id", "node_session_id", "target")
NODE_EFFECT_FIELDS = {
    "camera.snapshot": ("camera_id",),
    "screen.snapshot": ("surface_id",),
    "location.current": (),
    "file.read": ("selection_id",),
    "file.write": ("selection_id", "attachment_id", "sha256"),
}
_IMAGES = {"camera.snapshot": "camara", "screen.snapshot": "pantalla"}


def validate_node_effect(data):
    command = data.get("command") if type(data) is dict else None
    if type(command) is not str or command not in NODE_EFFECT_FIELDS:
        raise DeviceNodeError("node_command_unsupported")
    exact(data, "command", *NODE_DESTINATION_FIELDS, *NODE_EFFECT_FIELDS[command])
    hex_value(data["node_id"], 64)
    identifier(data["node_session_id"])
    hex_value(data["target"], 64)
    for field in NODE_EFFECT_FIELDS[command]:
        hex_value(data[field], 64 if field in {"camera_id", "sha256"} else 32)


def _attachment_view(manifest):
    return {
        "attachment_id": manifest.attachment_id, "sha256": manifest.sha256,
        "name": manifest.name, "bytes": manifest.byte_length, "mime": manifest.mime,
    }


class NodeEffects:
    def __init__(self, service):
        self.service = service

    def review(self, operation, owner, data):
        service = self.service
        ref = service._refs[operation.run_id]
        command = data["command"]
        destination = {key: data[key] for key in (*NODE_DESTINATION_FIELDS, "command")}
        summary = service.device_management.store.model_effect_review(
            owner, scope=operation.session_id, **destination)
        manifest = None
        if command in _IMAGES or command == "file.write":
            store, scope = service._media_store(), service._media_scope(ref)
            if command == "file.write":
                for row in store.list(scope, guard=service._assert_workspace_current):
                    if (row.attachment_id == data["attachment_id"] and row.sha256 == data["sha256"]
                            and not row.revoked and 1 <= row.byte_length <= MAX_ATTACHMENT_BYTES):
                        manifest = row
                        break
                if manifest is None:
                    raise DeviceNodeError("node_source_attachment_unavailable")
        result = {**destination, **summary,
                  "attachment": _attachment_view(manifest) if manifest is not None else None}
        result["digest"] = digest_json(["node-review/1", operation.digest, result])
        return result, manifest

    def prepare(self, operation, owner, data, cancellation, guard):
        review, manifest = self.review(operation, owner, data)
        if review["digest"] != current_tool_review_digest():
            raise DeviceNodeError("node_model_review_changed")
        command = data["command"]
        arguments = {field: data[field] for field in NODE_EFFECT_FIELDS[command]}
        recheck_source = None
        if manifest is not None:
            service = self.service
            store = service._media_store()
            scope = service._media_scope(service._refs[operation.run_id])

            def read_source():
                source = store.read(scope, manifest.attachment_id, manifest.sha256,
                                    guard=guard, cancellation=cancellation)
                if source.manifest != manifest:
                    raise DeviceNodeError("node_model_review_changed")
                return source.payload

            payload = read_source()
            arguments.pop("attachment_id")
            arguments["data_base64"] = base64.b64encode(payload).decode("ascii")

            def recheck_source():
                if read_source() != payload:
                    raise DeviceNodeError("node_model_review_changed")

        return {
            **{key: data[key] for key in NODE_DESTINATION_FIELDS},
            "command": command, "arguments": arguments, "model_scope": operation.session_id,
        }, recheck_source

    def receipt(self, operation, row, cancellation, guard, *, with_result):
        command = row["command"]
        payload = {
            "work_id": row["work_id"], "node_id": row["node_id"],
            "node_session_id": row["session_id"], "status": row["status"],
            "effect": row["effect"], "command": command,
        }
        result = row["result"]
        reported = row["status"] == "reported" and result is not None
        uncertain = row["effect"] == "unknown" or (row["effect"] == "reported_unverified"
                                                   and not reported)
        error = "node_effect_not_confirmed"
        succeeded = False
        if reported and with_result:
            try:
                guard()
                if command in _IMAGES:
                    ref = self.service._refs[operation.run_id]
                    store, scope = self.service._media_store(), self.service._media_scope(ref)
                    content = decode_base64(result["data_base64"], MAX_ATTACHMENT_BYTES)
                    extension = "png" if result["mime_type"] == "image/png" else "jpg"
                    name = f"nodo-{_IMAGES[command]}-{row['work_id'][:8]}.{extension}"
                    manifest = store.ingest_bytes(
                        scope, content, name, result["mime_type"],
                        attachment_id=operation.operation_id, guard=guard,
                        cancellation=cancellation, source="node_capture",
                        ingress_run_id=operation.run_id, source_kind="photo",
                    )
                    payload["attachment"] = _attachment_view(manifest)
                elif command == "location.current":
                    payload["location"] = result
                elif command == "file.read":
                    content = decode_base64(result["data_base64"], MAX_ATTACHMENT_BYTES)
                    payload["transfer"] = {"bytes": len(content), "sha256": result["sha256"]}
                else:
                    payload["transfer"] = result
                succeeded, error = True, None
            except DeviceNodeError as failure:
                error = failure.code
            except MediaError as failure:
                error = "node_capture_import_failed"
                if failure.effect_status == "unknown":
                    uncertain = True
                    payload["attachment_id_unconfirmed"] = operation.operation_id
            except (StateError, ValueError):
                error = "node_capture_import_failed"
        return ToolResult(NODES_TOOL, succeeded, False, output=json.dumps(payload),
                          error=error, effect_status="unknown" if uncertain else "known")
