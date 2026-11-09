"""Closed, bounded wire contract for explicitly paired Jarvis device nodes."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from urllib.parse import urlsplit

from jarvis_core.web import parse_url

MAX_ATTACHMENT_BYTES = 96 * 1024
MAX_BODY_BYTES = 144 * 1024

CANVAS_COMMANDS = frozenset({"canvas.present", "canvas.navigate", "canvas.hide"})
NODE_EFFECT_COMMANDS = frozenset({
    "camera.snapshot", "screen.snapshot", "location.current", "file.read", "file.write",
})
CANVAS_MAX_REVISION = 2**31 - 1
COMMANDS = NODE_EFFECT_COMMANDS | CANVAS_COMMANDS | {"notification.show"}
BINARY_COMMANDS = frozenset({"camera.snapshot", "screen.snapshot", "file.read", "file.write"})
_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}\Z")
_HEX = re.compile(r"[0-9a-f]+\Z")


class DeviceNodeError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def exact(value, *keys):
    if type(value) is not dict or value.keys() != set(keys):
        raise DeviceNodeError("node_params_invalid")
    return value


def identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise DeviceNodeError("node_identifier_invalid")
    return value


def hex_value(value, size):
    if not isinstance(value, str) or len(value) != size or not _HEX.fullmatch(value):
        raise DeviceNodeError("node_identifier_invalid")
    return value


def label(value, maximum=120):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise DeviceNodeError("node_text_invalid")
    try:
        if not value.isprintable() or len(value.encode()) > maximum * 4:
            raise DeviceNodeError("node_text_invalid")
    except UnicodeError:
        raise DeviceNodeError("node_text_invalid") from None
    return value


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise DeviceNodeError("node_number_invalid")
    return value


def capabilities(value):
    if (type(value) is not list or len(value) > len(COMMANDS)
            or any(not isinstance(command, str) or command not in COMMANDS for command in value)
            or len(set(value)) != len(value)):
        raise DeviceNodeError("node_capabilities_invalid")
    return sorted(value)


def session_list(value):
    if type(value) is not list or len(value) > 16:
        raise DeviceNodeError("node_sessions_invalid")
    seen = set()
    rows = []
    for row in value:
        exact(row, "id", "label")
        session_id = identifier(row["id"])
        if session_id in seen:
            raise DeviceNodeError("node_sessions_invalid")
        seen.add(session_id)
        rows.append({"id": session_id, "label": label(row["label"])})
    return sorted(rows, key=lambda row: row["id"])


def decode_base64(value, limit):
    if not isinstance(value, str) or len(value) > 4 * ((limit + 2) // 3):
        raise DeviceNodeError("node_payload_too_large")
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise DeviceNodeError("node_payload_invalid") from None
    if len(data) > limit:
        raise DeviceNodeError("node_payload_too_large")
    if base64.b64encode(data).decode("ascii") != value:
        raise DeviceNodeError("node_payload_invalid")
    return data


def _attachment_bytes(value):
    data = decode_base64(value["data_base64"], MAX_ATTACHMENT_BYTES)
    if not data or hashlib.sha256(data).hexdigest() != hex_value(value["sha256"], 64):
        raise DeviceNodeError("node_attachment_digest_mismatch")
    return data


def attachment(value):
    return len(_attachment_bytes(value))


def canvas_url(value):
    """Check the approved URL without fetching it or replacing its exact spelling."""
    try:
        if not isinstance(value, str) or not value.startswith("https://"):
            raise ValueError
        parse_url(value)
        parts = urlsplit(value)
        host = parts.hostname
        if (":" in host or re.fullmatch(r"[0-9.]+", host)
                or parts.netloc.lower() not in {host, f"{host}:443"}):
            raise ValueError
    except ValueError:
        raise DeviceNodeError("node_canvas_url_invalid") from None
    return value


def command_arguments(command, value):
    if not isinstance(command, str) or command not in COMMANDS:
        raise DeviceNodeError("node_command_unsupported")
    if command == "location.current":
        exact(value)
    elif command == "notification.show":
        exact(value, "title", "body")
        label(value["title"], 80)
        label(value["body"], 500)
    elif command == "file.write":
        exact(value, "selection_id", "data_base64", "sha256")
        identifier(value["selection_id"])
        attachment(value)
    elif command in CANVAS_COMMANDS:
        keys = {
            "canvas.present": ("url",),
            "canvas.navigate": ("url", "expected_revision"),
            "canvas.hide": ("expected_revision",),
        }[command]
        exact(value, "canvas_id", *keys)
        hex_value(value["canvas_id"], 32)
        if "url" in keys:
            canvas_url(value["url"])
        if "expected_revision" in keys:
            integer(value["expected_revision"], 1, CANVAS_MAX_REVISION - 1)
    else:
        key = {"camera.snapshot": "camera_id", "screen.snapshot": "surface_id",
               "file.read": "selection_id"}[command]
        exact(value, key)
        identifier(value[key])
    return dict(value)


def _coordinate(value, minimum, maximum):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise DeviceNodeError("node_result_invalid")
    if not math.isfinite(value):
        raise DeviceNodeError("node_result_invalid")


def canvas_result_digest(arguments):
    return digest_json({
        "canvas_id": arguments["canvas_id"],
        "revision": arguments.get("expected_revision", 0) + 1,
        "visible": "url" in arguments,
        "url": arguments.get("url"),
    })


def command_result(command, value, write_meta, *, canvas_meta=None):
    if command in {"camera.snapshot", "screen.snapshot"}:
        exact(value, "data_base64", "sha256", "mime_type")
        data = _attachment_bytes(value)
        if value["mime_type"] == "image/png":
            expected_prefix = b"\x89PNG\r\n\x1a\n"
        elif value["mime_type"] == "image/jpeg":
            expected_prefix = b"\xff\xd8\xff"
        else:
            raise DeviceNodeError("node_result_invalid")
        if not data.startswith(expected_prefix):
            raise DeviceNodeError("node_result_invalid")
    elif command == "file.read":
        exact(value, "data_base64", "sha256")
        attachment(value)
    elif command == "file.write":
        exact(value, "sha256", "bytes")
        if (hex_value(value["sha256"], 64) != write_meta["sha256"]
                or integer(value["bytes"], 1, MAX_ATTACHMENT_BYTES) != write_meta["bytes"]):
            raise DeviceNodeError("node_attachment_digest_mismatch")
    elif command == "location.current":
        exact(value, "latitude", "longitude", "accuracy_m")
        _coordinate(value["latitude"], -90, 90)
        _coordinate(value["longitude"], -180, 180)
        _coordinate(value["accuracy_m"], 0, 100_000)
    elif command in CANVAS_COMMANDS:
        exact(value, "canvas_id", "revision", "visible", "url")
        hex_value(value["canvas_id"], 32)
        integer(value["revision"], 1, CANVAS_MAX_REVISION)
        visible = command != "canvas.hide"
        if value["visible"] is not visible or (not visible and value["url"] is not None):
            raise DeviceNodeError("node_result_invalid")
        if visible:
            canvas_url(value["url"])
        if digest_json(value) != canvas_meta:
            raise DeviceNodeError("node_result_invalid")
    else:
        exact(value, "delivered")
        if value["delivered"] is not True:
            raise DeviceNodeError("node_result_invalid")
    return dict(value)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DeviceNodeError("node_duplicate_key")
        result[key] = value
    return result


def _non_finite(_):
    raise DeviceNodeError("node_payload_invalid")


def request_body(raw):
    try:
        return exact(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                                parse_constant=_non_finite), "method", "params")
    except (ValueError, RecursionError) as error:
        if isinstance(error, DeviceNodeError):
            raise
        raise DeviceNodeError("node_payload_invalid") from None


def digest_json(value):
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError):
        raise DeviceNodeError("node_payload_invalid") from None
    return hashlib.sha256(raw).hexdigest()


def signing_bytes(challenge, raw):
    return "\n".join((
        "jarvis-device-node/1", challenge["binding"], challenge["server_id"],
        challenge["node_id"], challenge["nonce"], hashlib.sha256(raw).hexdigest(),
    )).encode("ascii")
