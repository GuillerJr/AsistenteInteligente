"""Real loopback sockets for the portal boundary with owned fixture services."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar

import pytest

import jarvis_core.portal_transport as transport
from jarvis_core.portal_transport import (
    PortalListener,
    PortalTransportError,
    validate_portal_target,
)

TOKEN = "a" * 64
MARKER = "Vista sintética de Jarvis".encode()


def current():
    pass


def response(body=MARKER, *, status="200 OK", media_type="text/plain", headers=()):
    fields = (f"Content-Type: {media_type}", f"Content-Length: {len(body)}", *headers)
    return (f"HTTP/1.1 {status}\r\n" + "\r\n".join(fields) + "\r\n\r\n").encode() + body


@asynccontextmanager
async def service(reply):
    requests, tasks = [], set()

    async def handle(reader, writer):
        try:
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            if callable(reply):
                await reply(reader, writer)
            else:
                writer.write(reply)
                await writer.drain()
        finally:
            writer.close()
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 1)

    def accept(reader, writer):
        tasks.add(asyncio.create_task(handle(reader, writer)))

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield port, requests
    finally:
        server.close()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.wait_for(server.wait_closed(), 2)


@asynccontextmanager
async def link(target_port, *, path="/status", token=TOKEN, guard=current):
    listener = await PortalListener.start(
        target_port=target_port, path=path, token=token, guard=guard)
    try:
        yield listener
    finally:
        await listener.aclose()


def request(port, *, route=f"/p/{TOKEN}", host=None, method="GET", version="HTTP/1.1",
            headers=()):
    headers = (f"Host: {host or f'127.0.0.1:{port}'}", *headers)
    return (f"{method} {route} {version}\r\n" + "\r\n".join(headers) + "\r\n\r\n").encode()


async def fetch(port, payload=None):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(payload if payload is not None else request(port))
        await writer.drain()
        return await asyncio.wait_for(reader.read(), 3)
    except ConnectionResetError:
        return b""
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


@pytest.mark.parametrize("path", ["/", "/status/v1/", "/A_B-2.3/~x"])
def test_target_accepts_only_canonical_origin_paths(path):
    assert validate_portal_target(1024, path) == (1024, path)


@pytest.mark.parametrize("path", [
    "", "status", "//peer/status", "http://127.0.0.1/status", "/a//b", "/a/./b", "/a/../b",
    "/a/%2e%2e/b", "/%2Fpeer", "/a%252fb", "/a?query", "/a#fragment", "/a\\b", "/a\n",
    "/café", "/" + "x" * 1024, None,
])
def test_target_rejects_ambiguous_or_unreviewed_paths(path):
    with pytest.raises(PortalTransportError, match=r"^portal_path_invalid$"):
        validate_portal_target(8080, path)


@pytest.mark.parametrize("port", [True, 1023, 65536, "8080", 8080.0])
def test_target_rejects_non_unprivileged_numeric_ports(port):
    with pytest.raises(PortalTransportError, match=r"^portal_port_invalid$"):
        validate_portal_target(port, "/")


async def test_portal_forwards_one_fixed_get_and_discards_peer_authority():
    body = b"<h1>" + MARKER + b"</h1>"
    async with service(response(body, media_type="text/html; charset=utf-8", headers=(
        "Set-Cookie: synthetic=private", "Location: https://example.org/",
        "Access-Control-Allow-Origin: *", "Content-Security-Policy: default-src *",
    ))) as (target, requests), link(target, path="/reviewed/v1") as listener:
        assert listener.url == f"http://127.0.0.1:{listener.port}/p/{TOKEN}"
        received = await fetch(listener.port, request(listener.port, headers=(
            "Cookie: synthetic=client", "Authorization: Bearer synthetic-client",
            "Origin: https://example.org", "Referer: https://example.org/",
            "Accept: application/octet-stream",
        )))
    assert requests == [
        f"GET /reviewed/v1 HTTP/1.1\r\nHost: 127.0.0.1:{target}\r\n".encode()
        + b"User-Agent: Jarvis/0.1\r\nAccept: text/html, text/plain, application/json\r\n"
        b"Accept-Encoding: identity\r\nConnection: close\r\n\r\n",
    ]
    headers, actual_body = received.split(b"\r\n\r\n", 1)
    assert actual_body == body
    assert headers.startswith(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8")
    assert b"Content-Security-Policy: sandbox; default-src 'none'" in headers
    assert b"Cache-Control: no-store" in headers
    assert b"Referrer-Policy: no-referrer" in headers
    assert b"X-Content-Type-Options: nosniff" in headers
    assert b"Cross-Origin-Resource-Policy: same-origin" in headers
    assert not any(field in headers for field in (b"Set-Cookie", b"Location", b"Allow-Origin"))


async def test_wrong_route_method_host_and_framing_never_reach_target():
    async with service(response()) as (target, requests), link(target) as listener:
        port = listener.port
        attempts = (
            request(port, route="/p/" + "b" * 64),
            request(port, route=f"/p/{TOKEN}?lookup=1"),
            request(port, route=f"http://127.0.0.1:{port}/p/{TOKEN}"),
            request(port, route=f"/p/{TOKEN}/next"),
            request(port, host="rebind.example.org"),
            request(port, host=f"localhost:{port}"),
            request(port, method="POST"),
            request(port, version="HTTP/1.0"),
            request(port, headers=(f"Host: 127.0.0.1:{port}",)),
            request(port, headers=("Content-Length: 3",)) + b"abc",
            request(port, headers=("Upgrade: websocket", "Connection: upgrade")),
            request(port, headers=("Transfer-Encoding: chunked",)) + b"0\r\n\r\n",
        )
        for payload in attempts:
            assert (await fetch(port, payload)).startswith(b"HTTP/1.1 404 Not Found")
        assert await fetch(port, request(port, headers=("X-Too-Long: " + "a" * 8192,))) == b""
    assert requests == []


@pytest.mark.parametrize("reply", [
    response(status="303 See Other", headers=("Location: http://127.0.0.1:9000/private",)),
    response(media_type="application/octet-stream"),
    response(headers=("Content-Encoding: gzip",)),
    response(status="206 Partial Content", headers=("Content-Range: bytes 0-1/2",)),
    response(body=b"\xff"),
    response(headers=("Transfer-Encoding: chunked",)),
    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 4194305\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 10\r\n\r\nshort",
    b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n",
])
async def test_unsupported_peer_response_fails_without_redirect_or_partial_bytes(reply):
    async with service(reply) as (target, requests), link(target) as listener:
        received = await fetch(listener.port)
    assert len(requests) == 1
    assert received.startswith(b"HTTP/1.1 502 Bad Gateway")
    assert b"Location" not in received and MARKER not in received and b"short" not in received


async def test_two_links_do_not_share_tokens_and_revoke_does_not_stop_the_service():
    async with service(response()) as (target, requests):
        async with link(target, path="/first") as first, link(
            target, path="/second", token="b" * 64
        ) as second:
            assert (await fetch(second.port, request(second.port))).startswith(b"HTTP/1.1 404")
            assert requests == []
            assert MARKER in await fetch(first.port)
            await first.aclose()
            with pytest.raises(OSError):
                await asyncio.open_connection("127.0.0.1", first.port)
            assert MARKER in await fetch(second.port, request(second.port, route="/p/" + "b" * 64))
    assert [payload.split(b"\r\n", 1)[0] for payload in requests] == [
        b"GET /first HTTP/1.1", b"GET /second HTTP/1.1",
    ]


async def test_revoke_aborts_an_active_downstream_and_upstream_before_returning():
    received, peer_closed = asyncio.Event(), asyncio.Event()

    async def pending(reader, writer):
        received.set()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 500\r\n\r\n"
                     + MARKER)
        await writer.drain()
        assert await reader.read() == b""
        peer_closed.set()

    async with service(pending) as (target, _), link(target) as listener:
        call = asyncio.create_task(fetch(listener.port))
        await asyncio.wait_for(received.wait(), 2)
        listener.revoke()
        assert await call == b""
        await listener.aclose()
        await asyncio.wait_for(peer_closed.wait(), 2)


async def test_authority_checked_after_read_and_request_task_has_clean_context():
    starting_context = ContextVar("synthetic_start", default=False)
    seen, revoked = [], False

    def guard():
        seen.append(starting_context.get())
        if revoked:
            raise RuntimeError("synthetic private owner exception")

    async def reply(_reader, writer):
        nonlocal revoked
        revoked = True
        writer.write(response())
        await writer.drain()

    token = starting_context.set(True)
    try:
        async with service(reply) as (target, requests), link(target, guard=guard) as listener:
            assert all(seen)
            seen.clear()
            assert await fetch(listener.port) == b""
            assert len(requests) == 1
            assert len(seen) >= 3 and not any(seen)
    finally:
        starting_context.reset(token)


async def test_slow_service_times_out_and_releases_its_socket(monkeypatch):
    called, peer_closed = asyncio.Event(), asyncio.Event()

    async def pending(reader, _writer):
        called.set()
        assert await reader.read() == b""
        peer_closed.set()

    monkeypatch.setattr(transport, "_REQUEST_TIMEOUT", 0.25)
    async with service(pending) as (target, _), link(target) as listener:
        call = asyncio.create_task(fetch(listener.port))
        await asyncio.wait_for(called.wait(), 2)
        assert await call == b""
        await asyncio.wait_for(peer_closed.wait(), 2)


async def test_cancel_after_listener_starts_closes_unpublished_port(monkeypatch):
    entered, forever = asyncio.Event(), asyncio.Event()
    original = asyncio.start_server
    ports = []

    async def start(*args, **kwargs):
        server = await original(*args, **kwargs)
        resume = server.start_serving

        async def suspend():
            await resume()
            ports.append(server.sockets[0].getsockname()[1])
            entered.set()
            await forever.wait()

        server.start_serving = suspend
        return server

    monkeypatch.setattr(asyncio, "start_server", start)
    creation = asyncio.create_task(PortalListener.start(
        target_port=12345, path="/", token=TOKEN, guard=current))
    await asyncio.wait_for(entered.wait(), 2)
    creation.cancel()
    with pytest.raises(asyncio.CancelledError):
        await creation
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", ports[0])
