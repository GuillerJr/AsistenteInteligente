"""Restricted RFC 6455 client for a reviewed, read-only loopback text feed."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import secrets

from jarvis_core.web import WebError, _field

STREAM_LIMIT = 1 << 20
_MESSAGE_LIMIT = 1 << 16
_MAX_MESSAGES = 256
_MAX_FRAMES = 2048
_MAX_CONTROLS = 128
_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_FORBIDDEN = {
    "sec-websocket-extensions", "sec-websocket-protocol", "transfer-encoding",
    "content-length", "content-encoding", "location",
}


async def upgrade(reader, writer, port, path, check):
    """Construct a fresh handshake without browser headers, cookies or tokens."""
    key = base64.b64encode(secrets.token_bytes(16))
    expected = base64.b64encode(hashlib.sha1(key + _GUID, usedforsecurity=False).digest())
    request = (
        f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key.decode('ascii')}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")
    check()
    writer.write(request)
    await writer.drain()
    block = await reader.readuntil(b"\r\n\r\n")
    status, *lines = block[:-4].split(b"\r\n")
    if (len(block) > 8192 or len(lines) > 100
            or not re.fullmatch(rb"HTTP/1\.1 101 [ -~]*", status)):
        raise WebError("portal_websocket_upgrade_invalid")
    fields = {}
    for line in lines:
        name, value = _field(line)
        if name in fields or name in _FORBIDDEN:
            raise WebError("portal_websocket_upgrade_invalid")
        fields[name] = value
    if (fields.get("upgrade", "").lower() != "websocket"
            or fields.get("connection", "").lower() != "upgrade"
            or fields.get("sec-websocket-accept") != expected.decode("ascii")):
        raise WebError("portal_websocket_upgrade_invalid")


async def _frame(reader, remaining):
    head, size = await reader.readexactly(2)
    final, opcode = bool(head & 128), head & 15
    control = opcode >= 8
    if (head & 0x70 or size & 0x80 or opcode not in (0, 1, 8, 9, 10)
            or (control and (not final or size > 125))):
        raise WebError("portal_websocket_frame_invalid")
    if size >= 126:
        width, minimum = (2, 126) if size == 126 else (8, 65536)
        size = int.from_bytes(await reader.readexactly(width), "big")
        if size < minimum:
            raise WebError("portal_websocket_frame_invalid")
    if not control and size > remaining:
        raise WebError("portal_resource_limit")
    return final, opcode, await reader.readexactly(size)


async def _control(writer, opcode, data, check):
    # The client may only return a masked Pong or Close, never application data.
    mask = secrets.token_bytes(4)
    payload = bytes(value ^ mask[index % 4] for index, value in enumerate(data))
    check()
    writer.write(bytes([128 | opcode, 128 | len(payload)]) + mask + payload)
    await writer.drain()


def _close_status(data):
    if not data:
        return b""
    code = int.from_bytes(data[:2], "big")
    if not (1000 <= code <= 1003 or 1007 <= code <= 1014 or 3000 <= code <= 4999):
        raise WebError("portal_websocket_frame_invalid")
    data[2:].decode("utf-8")
    return data[:2]


async def render_text(reader, writer, client, check, limit):
    """Expose only complete UTF-8 messages. After HTTP 200 any error ends the stream."""
    used = count = controls = 0
    partial = None
    for _ in range(_MAX_FRAMES):
        # Buffered reads and drain() can both complete synchronously. Give the
        # disconnect watcher and deadline a turn even during a burst of frames.
        await asyncio.sleep(0)
        remaining = min(_MESSAGE_LIMIT, limit - used - 1) - (len(partial) if partial else 0)
        final, opcode, data = await _frame(reader, remaining)
        if opcode >= 8:
            controls += 1
            if controls > _MAX_CONTROLS:
                raise WebError("portal_resource_limit")
            if opcode == 8:
                await _control(writer, 8, _close_status(data), check)
                return used
            if opcode == 9:
                await _control(writer, 10, data, check)
            continue
        if opcode == 1 and partial is None:
            partial = bytearray()
        elif opcode != 0 or partial is None:
            raise WebError("portal_websocket_frame_invalid")
        partial.extend(data)
        if final:
            partial.decode("utf-8")
            partial.append(10)
            check()
            client.write(bytes(partial))
            used += len(partial)
            await client.drain()
            partial = None
            count += 1
            if count >= _MAX_MESSAGES or used >= limit:
                await _control(writer, 8, b"\x03\xe8", check)
                return used
    raise WebError("portal_resource_limit")
