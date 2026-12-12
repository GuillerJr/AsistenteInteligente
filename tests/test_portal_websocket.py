"""Two real loopback sockets, one fixed service path and a text-only client."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
from contextlib import asynccontextmanager, suppress

import pytest
from test_portal_transport import TOKEN, current, fetch, request, service

import jarvis_core.portal_transport as transport
from jarvis_core.portal_transport import PortalListener, PortalTransportError


def handshake(request_bytes):
    key = re.search(rb"Sec-WebSocket-Key: ([^\r]+)", request_bytes)[1]
    digest = hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11", usedforsecurity=False)
    return (
        b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
        b"Set-Cookie: private=service\r\nSec-WebSocket-Accept: "
        + base64.b64encode(digest.digest()) + b"\r\n\r\n"
    )


@asynccontextmanager
async def feed(frames, *, guard=current, transform=None):
    async def serve(reader, writer):
        headers = handshake(requests[-1])
        writer.write(transform(headers) if transform else headers)
        if callable(frames):
            await frames(reader, writer)
        else:
            writer.write(frames)
            await writer.drain()

    async with service(serve) as (port, requests):
        listener = await PortalListener.start(
            target_port=port, path="/events/v1", token=TOKEN, guard=guard, websocket=True)
        try:
            yield listener, requests
        finally:
            await listener.aclose()


@asynccontextmanager
async def browser(listener):
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    try:
        writer.write(request(listener.port, headers=(
            "Authorization: Bearer private", "Cookie: synthetic=client", "Origin: https://qa.test",
        )))
        await writer.drain()
        async with asyncio.timeout(3):
            headers = await reader.readuntil(b"\r\n\r\n")
            assert headers.startswith(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8")
            assert b"Content-Security-Policy: sandbox;" in headers
            assert b"Cache-Control: no-store" in headers
            assert b"Set-Cookie" not in headers and b"Sec-WebSocket" not in headers
            yield reader, writer
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def read_control(reader):
    head, size = await reader.readexactly(2)
    mask = await reader.readexactly(4)
    data = await reader.readexactly(size & 127)
    return head, size, bytes(value ^ mask[i % 4] for i, value in enumerate(data))


async def test_feed_flushes_complete_text_and_only_returns_masked_control_frames():
    resume, finished = asyncio.Event(), asyncio.Event()
    controls = []

    async def frames(reader, writer):
        # Interleave Ping across a split UTF-8 codepoint.
        writer.write(b"\x01\x02A\xc3\x89\x02qa")
        controls.append(await read_control(reader))
        writer.write(b"\x80\x01\xb1")
        await resume.wait()
        writer.write(b"\x81\x08<script>\x88\x02\x03\xe8")
        controls.append(await read_control(reader))
        finished.set()

    async with feed(frames) as (listener, requests), browser(listener) as (reader, _):
        assert await reader.readline() == "Añ\n".encode()
        assert len(requests) == 1
        lines = requests[0].split(b"\r\n")
        assert lines[:4] == [
            b"GET /events/v1 HTTP/1.1", f"Host: 127.0.0.1:{listener._target_port}".encode(),
            b"Upgrade: websocket", b"Connection: Upgrade",
        ]
        assert lines[4].startswith(b"Sec-WebSocket-Key: ")
        assert len(base64.b64decode(lines[4].split(b": ")[1], validate=True)) == 16
        assert lines[5:] == [b"Sec-WebSocket-Version: 13", b"", b""]
        resume.set()
        assert await reader.read() == b"<script>\n"
        await finished.wait()
        assert controls == [(0x8A, 0x82, b"qa"), (0x88, 0x82, b"\x03\xe8")]


@pytest.mark.parametrize("options", [
    {"websocket": 1}, {"websocket": "yes"}, {"websocket": True, "redirects": ["/final"]},
    {"websocket": True, "subresources": ["/main.css"]},
])
def test_feed_requires_explicit_boolean_and_a_single_target(options):
    with pytest.raises(PortalTransportError, match="portal_websocket_invalid"):
        PortalListener(8123, "/events", TOKEN, current, **options)


async def test_feed_denies_wrong_token_host_and_browser_upgrade_before_contact():
    async with feed(b"") as (listener, requests):
        for args in (
            {"route": "/p/" + "b" * 64}, {"host": "localhost"}, {"method": "POST"},
            {"headers": ("Upgrade: websocket",)}, {"route": f"/p/{TOKEN}?token=x"},
        ):
            reply = await fetch(listener.port, request(listener.port, **args))
            assert reply.startswith(b"HTTP/1.1 404")
        assert not requests


@pytest.mark.parametrize(("original", "replacement"), [
    (b"101", b"302"),
    (b"Accept: ", b"Accept: bad"),
    (b"Upgrade: websocket", b"Upgrade: http"),
    (b"Connection: Upgrade", b"Connection: close"),
    (b"Set-Cookie", b"Sec-WebSocket-Extensions"),
    (b"Set-Cookie", b"Sec-WebSocket-Protocol"),
    (b"Set-Cookie", b"Sec-WebSocket-Accept"),
    (b"Set-Cookie", b"Content-Length"),
])
async def test_invalid_handshake_never_exposes_service_content(original, replacement):
    def corrupt(block):
        return block.replace(original, replacement, 1)

    async with feed(b"\x81\x06SECRET", transform=corrupt) as (listener, requests):
        reply = await fetch(listener.port)
        assert reply.startswith(b"HTTP/1.1 502")
        assert b"SECRET" not in reply and b"private" not in reply
        assert len(requests) == 1


@pytest.mark.parametrize("invalid", [
    b"\x82\x01x", b"\x81\x01\xff", b"\xc1\x01x", b"\x81\x81maskx", b"\x80\x01x",
    b"\x01\x01x\x81\x01y", b"\x09\x00", b"\x81\x7e\x00\x01x",
    b"\x81\x7f" + (65537).to_bytes(8, "big"), b"\x88\x01x",
])
async def test_invalid_frame_aborts_before_more_text(invalid):
    async with feed(b"\x81\x02OK" + invalid + b"\x81\x06SECRET") as (listener, _):
        reply = await fetch(listener.port)
        assert reply.split(b"\r\n\r\n", 1)[1] == b"OK\n"


async def test_message_and_byte_limits_include_the_rendered_newlines():
    async with feed(b"\x81\x01x" * 257) as (listener, _):
        assert (await fetch(listener.port)).split(b"\r\n\r\n", 1)[1] == b"x\n" * 256
    maximum = b"\x81\x7f" + (65536).to_bytes(8, "big") + b"x" * 65536
    tail = b"\x81\x7e\xff\xf0" + b"y" * 65520
    async with feed(maximum * 15 + tail + b"\x81\x01z") as (listener, _):
        data = (await fetch(listener.port)).split(b"\r\n\r\n", 1)[1]
        assert data == (b"x" * 65536 + b"\n") * 15 + b"y" * 65520 + b"\n"
        assert len(data) == 1 << 20


@pytest.mark.parametrize(("reads", "size"), [(1, 100), (10, 3)])
async def test_reloads_share_read_and_byte_allowances(monkeypatch, reads, size):
    monkeypatch.setattr(transport, "_LINK_REQUEST_LIMIT", reads)
    monkeypatch.setattr(transport, "_LINK_BODY_LIMIT", size)
    async with feed(b"\x81\x02OK\x88\x00") as (listener, requests):
        assert (await fetch(listener.port)).endswith(b"OK\n")
        assert (await fetch(listener.port)).startswith(b"HTTP/1.1 502")
        assert len(requests) == 1


@pytest.mark.parametrize("reason", ["revoke", "guard", "disconnect", "client_data", "deadline"])
async def test_idle_feed_closes_both_sockets_even_without_another_frame(monkeypatch, reason):
    monkeypatch.setattr(transport, "_GUARD_INTERVAL", 0.02)
    if reason == "deadline":
        monkeypatch.setattr(transport, "_STREAM_SECONDS", 0.2)
    valid = True
    stopped = asyncio.Event()
    received = []

    def guard():
        if not valid:
            raise ValueError("fixture authority changed")

    async def idle(reader, writer):
        await writer.drain()
        try:
            received.append(await reader.read())
        finally:
            stopped.set()

    async with feed(idle, guard=guard) as (listener, _), browser(listener) as (reader, client):
        if reason == "revoke":
            listener.revoke()
        elif reason == "guard":
            valid = False
        elif reason == "disconnect":
            client.close()
        elif reason == "client_data":
            client.write(b"DO NOT FORWARD")
            await client.drain()
        await stopped.wait()
        assert received == [b""]
        if reason != "disconnect":
            assert await reader.read() == b""
