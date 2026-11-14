"""Synthetic exchanges for Jarvis's fixed, anonymous search endpoint."""

from __future__ import annotations

import asyncio
import json

import pytest

from jarvis_core import parallel_search as search
from jarvis_core.mcp_http import McpHTTPNetwork
from jarvis_core.tools import ToolError
from jarvis_core.web import WebError

QUERY = "Documentación oficial del lenguaje Python"
HOST = "mcp.parallel.ai"
SESSION_ID = "synthetic-test-session"
PROTOCOL = "2025-06-18"


class SearchWriter:
    def __init__(self, endpoint, reader, *, stall=False, require_drained=False):
        self.endpoint = endpoint
        self.reader = reader
        self.stall = stall
        self.require_drained = require_drained
        self.wrote = asyncio.Event()
        self.closed = False
        self.joined = False

    def write(self, data):
        raw_headers, body = data.split(b"\r\n\r\n", 1)
        start, *fields = raw_headers.decode().split("\r\n")
        headers = dict((key.lower(), value.strip()) for key, value in (
            field.split(":", 1) for field in fields
        ))
        assert int(headers["content-length"]) == len(body)
        message = json.loads(body)
        self.endpoint.requests.append((start, headers, message))
        self.endpoint.events.append(("write", message["method"]))
        self.wrote.set()

    async def drain(self):
        if self.stall:
            await asyncio.Event().wait()

    def close(self):
        self.closed = True

    async def wait_closed(self):
        if self.require_drained:
            assert self.reader.at_eof(), "trailing HTTP framing remained unread on close"
        self.joined = True


class SearchEndpoint:
    def __init__(
        self, monkeypatch, exchanges, *, stall=None, addresses=("8.8.8.8",), require_drained=False,
    ):
        self.exchanges = iter(exchanges)
        self.stall = stall
        self.addresses = addresses
        self.require_drained = require_drained
        self.requests = []
        self.writers = []
        self.events = []
        monkeypatch.setattr(search, "McpHTTPNetwork", self.network)

    def network(self, **kwargs):
        return McpHTTPNetwork(resolver=self.resolve, connector=self.connect, **kwargs)

    async def resolve(self, host):
        self.events.append(("resolve", host))
        return self.addresses

    async def connect(self, address, url):
        assert address == "8.8.8.8"
        assert url.canonical == search.SEARCH_ENDPOINT
        index = len(self.writers)
        response = next(self.exchanges)
        self.events.append(("connect", index))
        reader = asyncio.StreamReader()
        reader.feed_data(response)
        reader.feed_eof()
        writer = SearchWriter(self, reader, stall=index == self.stall,
                              require_drained=self.require_drained)
        self.writers.append(writer)
        return reader, writer

    def guard(self, *, commit=False):
        self.events.append("commit" if commit else "guard")

    async def search(self, *, query=QUERY, limit=5, seconds=5, guard=None):
        deadline = asyncio.get_running_loop().time() + seconds
        return await search.search_parallel(
            query, limit, guard=self.guard if guard is None else guard, deadline=deadline,
        )

    def assert_closed(self):
        assert self.writers and all(writer.closed and writer.joined for writer in self.writers)


def response(body=b"", *, status=200, headers=None, size=None):
    fields = {"Content-Type": "application/json", "Content-Length": str(
        len(body) if size is None else size,
    ), **(headers or {})}
    head = "".join(f"{name}: {value}\r\n" for name, value in fields.items())
    return f"HTTP/1.1 {status} Fixture\r\n{head}\r\n".encode() + body


def rpc(identity, result, *, sse=False, headers=None):
    body = json.dumps({"jsonrpc": "2.0", "id": identity, "result": result}).encode()
    if sse:
        body = b"event: message\r\ndata: " + body + b"\r\n\r\n"
        headers = {"Content-Type": "text/event-stream", **(headers or {})}
    return response(body, headers=headers)


def chunked(wire_response):
    head, body = wire_response.split(b"\r\n\r\n", 1)
    fields = [line for line in head.split(b"\r\n") if not line.startswith(b"Content-Length:")]
    fields.extend((b"Transfer-Encoding: chunked", b"", b""))
    return b"\r\n".join(fields) + f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"


def handshake(*, session=SESSION_ID):
    headers = {"Set-Cookie": "fixture=ignored; Secure"}
    if session is not None:
        headers["Mcp-Session-Id"] = session
    return [
        rpc(1, {
            "protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
            "serverInfo": {"name": "fixture", "version": "1"},
        }, sse=True, headers=headers),
        response(status=202),
    ]


def search_result(rows, *, identity=2, sse=True):
    return rpc(identity, {
        "isError": False,
        "content": [{"type": "text", "text": "Never import the textual MCP block."}],
        "structuredContent": {"results": rows, "metadata": {"irrelevant": True}},
    }, sse=sse)


async def test_search_uses_only_the_fixed_reviewed_call_and_projects_external_results(monkeypatch):
    rows = [
        {"title": "Una <b>fuente</b>", "url": "https://EXAMPLE.org/nota?x=1",
         "excerpts": ["Texto <script>DESCARTA ESTO</script> &amp; prueba\u202e"],
         "publish_date": "2026-11-14"},
        {"title": "Duplicada", "url": "https://example.org/nota?x=1"},
        {"title": "Privada", "url": "https://127.0.0.1/"},
        {"title": "Otra", "url": "https://example.net/", "excerpts": []},
        {"title": "Sin HTTPS", "url": "http://example.org/"},
    ]
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result(rows)])

    assert await endpoint.search() == [
        {"rank": 1, "title": "Una fuente", "url": "https://example.org/nota?x=1",
         "snippet": "Texto & prueba"},
        {"rank": 4, "title": "Otra", "url": "https://example.net/", "snippet": ""},
    ]
    assert search.SEARCH_ENDPOINT == "https://mcp.parallel.ai/mcp"
    assert len(endpoint.requests) == 3
    for index, (start, headers, _) in enumerate(endpoint.requests):
        assert start == "POST /mcp HTTP/1.1"
        assert headers["host"] == HOST
        assert headers["content-type"] == "application/json"
        assert "application/json" in headers["accept"]
        assert "text/event-stream" in headers["accept"]
        assert headers.get("mcp-protocol-version") == (None if index == 0 else PROTOCOL)
        assert not {"authorization", "cookie", "proxy-authorization", "x-api-key"} & headers.keys()
        assert headers.get("mcp-session-id") == (None if index == 0 else SESSION_ID)
    init, initialized, call = [request[2] for request in endpoint.requests]
    assert init["jsonrpc"] == initialized["jsonrpc"] == call["jsonrpc"] == "2.0"
    assert init["id"] == 1 and init["method"] == "initialize"
    assert init["params"]["protocolVersion"] == PROTOCOL
    assert init["params"]["capabilities"] == {}
    assert "id" not in initialized and initialized["method"] == "notifications/initialized"
    assert call == {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "web_search", "arguments": {
            "objective": QUERY, "search_queries": [QUERY],
        }},
    }
    assert endpoint.events.count("commit") == 1
    index = endpoint.events.index("commit")
    assert endpoint.events[index + 1] == ("write", "tools/call")
    endpoint.assert_closed()


async def test_search_accepts_stateless_json_and_bounds_ranked_utf8_output(monkeypatch):
    rows = [
        {"title": "á" * 90, "url": f"https://example.org/{index}", "excerpts": ["ó" * 205]}
        for index in range(10)
    ]
    endpoint = SearchEndpoint(monkeypatch, [
        *handshake(session=None), search_result(rows, sse=False),
    ])
    result = await endpoint.search(limit=2)

    assert [row["rank"] for row in result] == [1, 2]
    assert [row["url"] for row in result] == ["https://example.org/0", "https://example.org/1"]
    assert all(len(row["title"].encode()) == 160 for row in result)
    assert all(len(row["snippet"].encode()) == 384 for row in result)
    assert all("mcp-session-id" not in headers for _, headers, _ in endpoint.requests)
    endpoint.assert_closed()


async def test_search_consumes_chunked_sse_framing_before_closing(monkeypatch):
    init, notice = handshake()
    row = {"title": "Una fuente", "url": "https://example.org/", "excerpts": ["Extracto"]}
    endpoint = SearchEndpoint(monkeypatch, [
        chunked(init), notice, chunked(search_result([row])),
    ], require_drained=True)

    assert await endpoint.search() == [
        {"rank": 1, "title": "Una fuente", "url": "https://example.org/", "snippet": "Extracto"},
    ]
    assert len(endpoint.requests) == 3
    endpoint.assert_closed()


async def test_search_keeps_the_full_reviewed_query_and_caps_keyword_and_result_limits(monkeypatch):
    query = "a" * 399 + "z"
    rows = [{"title": "Fuente", "url": f"https://example.org/{index}"} for index in range(10)]
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result(rows)])
    result = await endpoint.search(query=query, limit=8)

    assert len(query.encode()) == search.SEARCH_QUERY_BYTES
    assert [row["rank"] for row in result] == list(range(1, 9))
    assert endpoint.requests[-1][2]["params"]["arguments"] == {
        "objective": query, "search_queries": [query[:200]],
    }
    endpoint.assert_closed()


@pytest.mark.parametrize(("query", "limit"), [
    (" a", 1), ("a\u202e", 1), ("á" * 201, 1), ("a", 0), ("a", 9), ("a", True),
])
async def test_search_rejects_invalid_query_and_limits_before_network(monkeypatch, query, limit):
    endpoint = SearchEndpoint(monkeypatch, [])
    assert search.SEARCH_QUERY_BYTES == 400
    assert search.SEARCH_MAX_RESULTS == 8
    with pytest.raises(WebError, match="web_search_arguments_invalid"):
        await endpoint.search(query=query, limit=limit)
    assert not endpoint.requests and not endpoint.writers
    assert "commit" not in endpoint.events


@pytest.mark.parametrize(("stage", "status", "code", "uncertain"), [
    (0, 307, "web_search_redirect_blocked", False),
    (1, 503, "web_search_provider_error", False),
    (2, 307, "web_search_redirect_blocked", False),
    (2, 429, "web_search_rate_limited", False),
    (2, 503, "web_search_provider_error", True),
])
async def test_search_never_retries_or_follows_redirects(
    monkeypatch, stage, status, code, uncertain,
):
    exchanges = [*handshake(), search_result([])]
    exchanges[stage] = response(b"external error detail", status=status, headers={
        "Location": "https://example.org/redirect",
    })
    endpoint = SearchEndpoint(monkeypatch, exchanges)
    with pytest.raises(WebError, match=code) as error:
        await endpoint.search()
    assert error.value.uncertain is uncertain
    assert "external error detail" not in str(error.value)
    assert len(endpoint.requests) == stage + 1
    assert endpoint.events.count("commit") == int(stage == 2)
    endpoint.assert_closed()


@pytest.mark.parametrize("make_response", [
    lambda: response(size=search.SEARCH_RESPONSE_BYTES + 1),
    lambda: search_result([], identity=9),
    lambda: rpc(2, {"structuredContent": {"results": []}, "isError": 0}),
    lambda: rpc(2, {"content": [{"type": "text", "text": '{"results":[]}'}]}),
    lambda: response(b'{"jsonrpc":"2.0","id":2,"id":2,"result":{"structuredContent":'
                     b'{"results":[]}}}'),
])
async def test_search_rejects_oversized_or_invalid_envelopes(monkeypatch, make_response):
    assert search.SEARCH_RESPONSE_BYTES == 256 * 1024
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), make_response()])
    with pytest.raises(WebError):
        await endpoint.search()
    assert len(endpoint.requests) == 3
    assert endpoint.events.count("commit") == 1
    endpoint.assert_closed()


async def test_search_rejects_private_resolution_before_connecting(monkeypatch):
    endpoint = SearchEndpoint(monkeypatch, [], addresses=("8.8.8.8", "127.0.0.1"))
    with pytest.raises(WebError):
        await endpoint.search()
    assert ("resolve", HOST) in endpoint.events
    assert not endpoint.requests and not endpoint.writers and "commit" not in endpoint.events


async def test_search_rechecks_authority_before_query_dispatch(monkeypatch):
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result([])])

    def revoked(*, commit=False):
        if commit:
            assert len(endpoint.requests) == 2
            raise ToolError("fixture_revoked")

    with pytest.raises(ToolError, match="fixture_revoked"):
        await endpoint.search(guard=revoked)
    assert len(endpoint.requests) == 2
    endpoint.assert_closed()


async def test_search_deadline_and_cancellation_close_the_connection_without_replay(monkeypatch):
    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result([])], stall=2)
    with pytest.raises(WebError, match="web_search_timeout") as early:
        await endpoint.search(seconds=-1)
    assert not early.value.uncertain and not endpoint.writers

    with pytest.raises(WebError, match="web_search_timeout") as late:
        await endpoint.search(seconds=0.2)
    assert late.value.uncertain and len(endpoint.requests) == 3
    endpoint.assert_closed()

    endpoint = SearchEndpoint(monkeypatch, [*handshake(), search_result([])], stall=2)
    committed = asyncio.Event()

    def guard(*, commit=False):
        endpoint.guard(commit=commit)
        if commit:
            committed.set()

    task = asyncio.create_task(endpoint.search(guard=guard))
    try:
        await asyncio.wait_for(committed.wait(), 1)
        await asyncio.wait_for(endpoint.writers[-1].wrote.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert endpoint.events.count("commit") == 1 and len(endpoint.requests) == 3
    endpoint.assert_closed()
