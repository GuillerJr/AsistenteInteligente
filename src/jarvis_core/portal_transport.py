"""Temporary loopback HTTP preview for one reviewed sequence of service paths."""

from __future__ import annotations

import asyncio
import hmac
import re
import socket
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass

from jarvis_core import portal_websocket
from jarvis_core.portal_assets import (
    HTML_LIMIT,
    PORTAL_ASSET_PATH_LIMIT,
    PORTAL_MAX_ASSETS,
    PortalPreview,
    asset_type,
)
from jarvis_core.web import WebError, _body, _field, _headers

_LOOPBACK = "127.0.0.1"
_REQUEST_LIMIT = 8192
_BODY_LIMIT = 4 * 1024 * 1024
_LINK_REQUEST_LIMIT = 64
_LINK_BODY_LIMIT = 16 * 1024 * 1024
_CONNECTIONS = 4
PORTAL_MAX_REDIRECTS = 4
PORTAL_REDIRECT_PATH_LIMIT = 160
_REDIRECT_BODY_LIMIT = 64 * 1024
_REDIRECTS = {301, 302, 303, 307, 308}
_REQUEST_TIMEOUT = 8
_STREAM_SECONDS = 60
_GUARD_INTERVAL = 0.5
_CLOSE_TIMEOUT = 2
_PATH = re.compile(r"/(?:[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*/?)?\Z")
_TOKEN = re.compile(r"[a-f0-9]{64}\Z")
_MEDIA_TYPES = {"text/html", "text/plain", "application/json"}
_SECURITY_HEADERS = (
    b"Cache-Control: no-store\r\n"
    b"Referrer-Policy: no-referrer\r\n"
    b"X-Content-Type-Options: nosniff\r\n"
    b"X-DNS-Prefetch-Control: off\r\n"
    b"Cross-Origin-Resource-Policy: same-origin\r\n"
    b"Cross-Origin-Opener-Policy: same-origin\r\n"
    b"Content-Security-Policy: sandbox; default-src 'none'; base-uri 'none'; "
    b"form-action 'none'; frame-ancestors 'none'\r\n"
    b"Connection: close\r\n"
)
_NO_ROUTE = b"Enlace no disponible.\n"
_NO_SERVICE = b"Servicio local no disponible.\n"


class PortalTransportError(ValueError):
    def __init__(self, code, *, listener=None):
        self.code = code
        self.listener = listener
        super().__init__(code)


def validate_portal_target(target_port, path):
    if type(target_port) is not int or not 1024 <= target_port <= 65535:
        raise PortalTransportError("portal_port_invalid")
    if (type(path) is not str or len(path) > 1024 or _PATH.fullmatch(path) is None
            or {".", ".."} & set(path.split("/"))):
        raise PortalTransportError("portal_path_invalid")
    return target_port, path


def validate_subresources(port, path, items):
    if type(items) not in (tuple, list) or len(items) > PORTAL_MAX_ASSETS:
        raise PortalTransportError("portal_resources_invalid")
    chosen = []
    for resource in items:
        validate_portal_target(port, resource)
        if (resource == path or resource in chosen or len(resource) > PORTAL_ASSET_PATH_LIMIT
                or not asset_type(resource)):
            raise PortalTransportError("portal_resources_invalid")
        chosen.append(resource)
    return tuple(chosen)


def validate_redirects(port, path, items, resources):
    if type(items) not in (tuple, list) or len(items) > PORTAL_MAX_REDIRECTS:
        raise PortalTransportError("portal_redirects_invalid")
    seen = {path, *resources}
    for item in items:
        validate_portal_target(port, item)
        if item in seen or len(item) > PORTAL_REDIRECT_PATH_LIMIT:
            raise PortalTransportError("portal_redirects_invalid")
        seen.add(item)
    return tuple(items)


def _matches_location(port, path, location, expected):
    # Compare against literals derived from the approved next GET. Never pass
    # upstream authority, query strings or URL-parser output to the transport.
    if location in (expected, f"http://{_LOOPBACK}:{port}{expected}"):
        return True
    directory = path.rpartition("/")[0] + "/"
    return (expected.startswith(directory) and len(expected) > len(directory)
            and location == expected[len(directory):])


@dataclass
class _Connection:
    client: asyncio.StreamWriter
    upstream: asyncio.StreamWriter | None = None

    def abort(self):
        self.client.transport.abort()
        if self.upstream is not None:
            self.upstream.transport.abort()


class PortalListener:
    def __init__(self, target_port, path, token, guard, subresources=(), redirects=(),
                 websocket=False):
        self._target_port, self._path = validate_portal_target(target_port, path)
        self._subresources = validate_subresources(target_port, path, subresources)
        self._redirects = validate_redirects(target_port, path, redirects, self._subresources)
        if type(websocket) is not bool or (websocket and (self._subresources or self._redirects)):
            raise PortalTransportError("portal_websocket_invalid")
        self._websocket = websocket
        self._preview_lock = asyncio.Lock()
        self._remaining_reads = _LINK_REQUEST_LIMIT
        self._remaining_bytes = _LINK_BODY_LIMIT
        if type(token) is not str or _TOKEN.fullmatch(token) is None or not callable(guard):
            raise PortalTransportError("portal_listener_configuration_invalid")
        self._route = "/p/" + token
        self._guard = guard
        self._server = None
        self._revoked = False
        self._connections = {}
        self.port = None

    @property
    def url(self):
        return f"http://{_LOOPBACK}:{self.port}{self._route}"

    @classmethod
    async def start(cls, *, target_port, path, token, guard, subresources=(), redirects=(),
                    websocket=False):
        listener = cls(target_port, path, token, guard, subresources, redirects, websocket)
        guard()
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setblocking(False)
            sock.bind((_LOOPBACK, 0))
            listener.port = sock.getsockname()[1]
            if listener.port == target_port:
                raise PortalTransportError("portal_target_is_listener")
            listener._server = await asyncio.start_server(
                listener._accept, sock=sock, backlog=_CONNECTIONS, limit=_REQUEST_LIMIT,
                start_serving=False)
            guard()
            await listener._server.start_serving()
            guard()
        except BaseException as error:
            listener.revoke()
            if listener._server is None and sock is not None:
                sock.close()
            try:
                await listener.aclose()
            except PortalTransportError as cleanup:
                raise PortalTransportError(cleanup.code, listener=listener) from None
            if isinstance(error, OSError):
                raise PortalTransportError("portal_listener_unavailable") from None
            raise
        return listener

    def _accept(self, reader, writer):
        if self._revoked or len(self._connections) >= _CONNECTIONS:
            writer.transport.abort()
            return
        connection = _Connection(writer)
        task = asyncio.create_task(self._serve(reader, connection), context=Context())
        self._connections[task] = connection
        task.add_done_callback(self._finished, context=Context())

    def _finished(self, task):
        self._connections.pop(task).abort()
        if not task.cancelled():
            task.exception()

    async def _matches_request(self, reader):
        block = await reader.readuntil(b"\r\n\r\n")
        if len(block) > _REQUEST_LIMIT:
            return False
        request, *headers = block[:-4].split(b"\r\n")
        method, *rest = request.split(b" ")
        if (method != b"GET" or len(rest) != 2 or rest[1] != b"HTTP/1.1"
                or not hmac.compare_digest(rest[0], self._route.encode("ascii"))):
            return False
        fields = {}
        for line in headers:
            name, value = _field(line)
            if name in fields and name in {"host", "content-length"}:
                return False
            fields[name] = value
        return (
            fields.get("host") == f"{_LOOPBACK}:{self.port}"
            and fields.get("content-length", "0") == "0"
            and not {"transfer-encoding", "upgrade", "expect"} & fields.keys()
        )

    def _check_current(self):
        if self._revoked:
            raise PortalTransportError("portal_revoked")
        try:
            self._guard()
        except Exception:
            raise PortalTransportError("portal_revoked") from None

    async def _fetch(self, connection, path, media=None, limit=_BODY_LIMIT, *, redirect=None):
        self._check_current()
        reader, writer = await asyncio.open_connection(
            _LOOPBACK, self._target_port, family=socket.AF_INET, flags=socket.AI_NUMERICHOST)
        connection.upstream = writer
        try:
            accept = media or "text/html, text/plain, application/json"
            request = (
                f"GET {path} HTTP/1.1\r\nHost: {_LOOPBACK}:{self._target_port}\r\n"
                f"User-Agent: Jarvis/0.1\r\nAccept: {accept}\r\n"
                "Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            self._check_current()
            writer.write(request)
            await writer.drain()
            status, fields = await _headers(reader)
            if ("content-range" in fields
                    or fields.get("content-encoding", "identity").lower() != "identity"):
                raise WebError("portal_response_unsupported")
            if redirect is not None:
                if status not in _REDIRECTS or not _matches_location(
                        self._target_port, path, fields.get("location"), redirect):
                    raise WebError("portal_redirect_changed")
                # Bound and account for the body, but never render it.
                return None, await _body(reader, fields, limit)
            media_type = fields.get("content-type", "").partition(";")[0].strip().lower()
            if status != 200 or media_type not in ({media} if media else _MEDIA_TYPES):
                raise WebError("portal_response_unsupported")
            body = await _body(reader, fields, limit)
            if not media:
                body.decode("utf-8")
            return media_type, body
        finally:
            writer.transport.abort()
            connection.upstream = None

    async def _preview(self, connection):
        # The caller holds the per-link lock across the entire rendering,
        # including I/O. Concurrent reloads cannot reserve the same budget.
        remaining = _BODY_LIMIT

        async def read(path, media, maximum, *, redirect=None):
            nonlocal remaining
            limit = min(remaining, self._remaining_bytes, maximum)
            if self._remaining_reads <= 0 or limit <= 0:
                raise WebError("portal_resource_limit")
            self._remaining_reads -= 1
            self._remaining_bytes -= limit
            kind, body = await self._fetch(connection, path, media, limit, redirect=redirect)
            self._check_current()
            self._remaining_bytes += limit - len(body)
            remaining -= len(body)
            return kind, body

        async def fetch_asset(path, media):
            _, body = await read(path, media, 65_536 if media == "text/css" else 1024 * 1024)
            return body

        final_path = self._path
        for destination in self._redirects:
            await read(final_path, None, _REDIRECT_BODY_LIMIT, redirect=destination)
            final_path = destination
        kind, document = await read(
            final_path, "text/html" if self._subresources else None, HTML_LIMIT,
        )
        if kind != "text/html":
            return kind, document, None
        preview = PortalPreview(final_path, self._subresources)
        rendered = await preview.render(document, fetch_asset, _BODY_LIMIT)
        return kind, rendered, preview.nonce

    @staticmethod
    async def _reply(writer, status, media_type, body, nonce=None):
        headers = _SECURITY_HEADERS
        if nonce:
            headers = headers.replace(
                b"base-uri",
                f"img-src data:; style-src 'nonce-{nonce}'; base-uri".encode("ascii"),
            )
        writer.write(
            f"HTTP/1.1 {status}\r\nContent-Type: {media_type}; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n".encode("ascii")
            + headers + b"\r\n")
        writer.write(body)
        await writer.drain()

    async def _stream_websocket(self, connection):
        # Reserve before opening a socket. Concurrent readers cannot spend the
        # same bytes, and a failed read consumes its reservation like a preview.
        self._check_current()
        limit = min(self._remaining_bytes, portal_websocket.STREAM_LIMIT)
        try:
            if self._remaining_reads <= 0 or limit <= 0:
                raise WebError("portal_resource_limit")
            self._remaining_reads -= 1
            self._remaining_bytes -= limit
            async with asyncio.timeout(_REQUEST_TIMEOUT):
                source, writer = await asyncio.open_connection(
                    _LOOPBACK, self._target_port, family=socket.AF_INET,
                    flags=socket.AI_NUMERICHOST, limit=_REQUEST_LIMIT)
                connection.upstream = writer
                await portal_websocket.upgrade(
                    source, writer, self._target_port, self._path, self._check_current)
        except (WebError, OSError, TimeoutError, asyncio.LimitOverrunError,
                asyncio.IncompleteReadError):
            self._check_current()
            await self._reply(connection.client, "502 Bad Gateway", "text/plain", _NO_SERVICE)
            return
        self._check_current()
        connection.client.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
            + _SECURITY_HEADERS + b"\r\n")
        await connection.client.drain()
        used = await portal_websocket.render_text(
            source, writer, connection.client, self._check_current, limit)
        self._remaining_bytes += limit - used

    async def _watch_websocket(self, reader, connection):
        # No client frames or pipelined requests. Monitor both EOF and authority
        # even while the service is idle or the downstream reader is stalled.
        closed = asyncio.create_task(reader.read(1))
        pump = asyncio.create_task(self._stream_websocket(connection))
        try:
            while not pump.done():
                done, _ = await asyncio.wait(
                    (closed, pump), timeout=_GUARD_INTERVAL, return_when=asyncio.FIRST_COMPLETED)
                if closed in done:
                    return
                self._check_current()
            await pump
        finally:
            closed.cancel()
            pump.cancel()
            if connection.upstream is not None:
                connection.upstream.transport.abort()
            await asyncio.gather(closed, pump, return_exceptions=True)

    async def _serve(self, reader, connection):
        writer = connection.client
        try:
            async with asyncio.timeout(_REQUEST_TIMEOUT) as deadline:
                if not await self._matches_request(reader):
                    await self._reply(writer, "404 Not Found", "text/plain", _NO_ROUTE)
                    return
                if self._websocket:
                    deadline.reschedule(asyncio.get_running_loop().time() + _STREAM_SECONDS)
                    await self._watch_websocket(reader, connection)
                    return
                try:
                    nonce = None
                    if self._subresources or self._redirects:
                        async with self._preview_lock:
                            media_type, body, nonce = await self._preview(connection)
                    else:
                        media_type, body = await self._fetch(connection, self._path)
                except (WebError, OSError, UnicodeError):
                    self._check_current()
                    await self._reply(writer, "502 Bad Gateway", "text/plain", _NO_SERVICE)
                    return
                self._check_current()
                await self._reply(writer, "200 OK", media_type, body, nonce)
        except (PortalTransportError, WebError, OSError, UnicodeError, TimeoutError,
                asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 0.25)

    def revoke(self):
        if self._revoked:
            return
        self._revoked = True
        if self._server is not None:
            self._server.close()
        for task, connection in self._connections.items():
            connection.abort()
            task.cancel()

    async def aclose(self):
        self.revoke()
        try:
            async with asyncio.timeout(_CLOSE_TIMEOUT):
                if self._server is not None:
                    await self._server.wait_closed()
                if self._connections:
                    await asyncio.gather(*self._connections, return_exceptions=True)
        except TimeoutError:
            raise PortalTransportError("portal_cleanup_incomplete") from None
