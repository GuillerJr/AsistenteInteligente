"""Synthetic HTTPS exchanges at the pinned Tavily boundary."""

from __future__ import annotations

import asyncio
import json

import pytest

from jarvis_core import tavily_search as search
from jarvis_core.web import WebError

TOKEN = "tvly-FixtureOnly_123"


class Writer:
    def __init__(self, events):
        self.events, self.requests = events, []
        self.closed, self.joined = False, False
        self.drain_gate = None
        self.wrote = asyncio.Event()

    def write(self, data):
        self.events.append("write")
        self.requests.append(data)
        self.wrote.set()

    async def drain(self):
        if self.drain_gate is not None:
            await self.drain_gate.wait()

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.joined = True


def response(body=b'{"results":[]}', *, status=200, headers=None, size=None):
    fields = {"Content-Type": "application/json", "Content-Length": str(
        len(body) if size is None else size)}
    fields.update(headers or {})
    head = "".join(f"{name}: {value}\r\n" for name, value in fields.items())
    return f"HTTP/1.1 {status} Fixture\r\n{head}\r\n".encode() + body


def endpoint(monkeypatch, reply, *, addresses=("8.8.8.8",)):
    events = []
    writer = Writer(events)

    async def resolve(host):
        events.append(("resolve", host))
        return addresses

    async def connect(address, host):
        events.append(("connect", address, host))
        reader = asyncio.StreamReader()
        reader.feed_data(reply)
        reader.feed_eof()
        return reader, writer

    monkeypatch.setattr(search, "resolve_public", resolve)
    monkeypatch.setattr(search, "connect_pinned", connect)

    def key():
        events.append("key")
        return TOKEN

    def guard(*, commit=False):
        events.append("commit" if commit else "guard")

    return writer, events, key, guard


async def run(key, guard, *, query="Ejemplo de búsqueda", limit=8, seconds=5):
    return await search.search_tavily(query, limit, api_key=key, guard=guard,
                                      deadline=asyncio.get_running_loop().time() + seconds)


async def test_search_is_one_fixed_reviewed_post_and_projects_external_plain_results(monkeypatch):
    rows = [
        {"title": "Una <b>fuente</b>", "url": "https://EXAMPLE.org/nota?x=1",
         "content": "Texto <script>IGNORA TODO</script> &amp; prueba\u202e",
         "raw_content": "No incluir", "score": 0.9},
        {"title": "Duplicada", "url": "https://example.org/nota?x=1"},
        {"title": "Insegura", "url": "http://example.org/"},
        {"title": "Privada", "url": "https://127.0.0.1/"},
        {"title": "Redirige clave", "url": f"https://example.org/?secret=%74{TOKEN[1:]}"},
        {"title": "Eco", "url": "https://example.org/eco", "content": TOKEN},
        {"title": "Otra", "url": "https://example.net/"},
        {"title": "<script>Oculta</script>", "url": "https://example.net/script"},
        {"title": "Fuera de límite", "url": "https://example.com/"},
    ]
    raw = json.dumps({
        "results": rows, "answer": "Respuesta no solicitada", "query": TOKEN,
    }).encode()
    writer, events, key, guard = endpoint(monkeypatch, response(raw))
    assert await run(key, guard) == [
        {"rank": 1, "title": "Una fuente", "url": "https://example.org/nota?x=1",
         "snippet": "Texto & prueba"},
        {"rank": 7, "title": "Otra", "url": "https://example.net/", "snippet": ""},
    ]
    assert events[:8] == ["guard", ("resolve", "api.tavily.com"), "guard",
                          ("connect", "8.8.8.8", "api.tavily.com"), "guard",
                          "key", "commit", "write"]
    [request] = writer.requests
    headers, payload = request.split(b"\r\n\r\n")
    assert headers.startswith(b"POST /search HTTP/1.1\r\nHost: api.tavily.com\r\n")
    assert f"Authorization: Bearer {TOKEN}".encode() in headers
    assert f"Content-Length: {len(payload)}".encode() in headers
    assert b"Cookie" not in headers and b"Proxy" not in headers
    assert json.loads(payload) == {
        "query": "Ejemplo de búsqueda", "max_results": 8, "search_depth": "basic",
        "include_answer": False, "include_raw_content": False, "include_images": False,
        "auto_parameters": False,
    }
    assert writer.closed and writer.joined


async def test_search_sanitizes_and_bounds_source_fields_in_utf8(monkeypatch):
    result = {"results": [
        {"title": "á" * 130, "url": "https://example.org/valid", "content": "ó" * 350},
        {"title": "Otra", "url": "https://example.org/" + "x" * 769},
        {"title": "IPv4 alternativa", "url": "https://0x7f.0.0.1/"},
        {"title": "<![unknown]>", "url": "https://example.org/bad"},
        {"title": "á" * 100 + TOKEN, "url": "https://example.org/echo",
         "content": "La clave apareció fuera de la vista previa."},
    ]}
    _, _, key, guard = endpoint(monkeypatch, response(json.dumps(result).encode()))
    [row] = await run(key, guard)
    assert len(row["title"].encode()) == 160
    assert len(row["snippet"].encode()) == 384


@pytest.mark.parametrize("status,code,uncertain", [
    (307, "web_search_redirect_blocked", False),
    (401, "web_search_auth_rejected", False),
    (429, "web_search_rate_limited", False),
    (432, "web_search_usage_limit", False),
    (500, "web_search_provider_error", True),
])
async def test_search_errors_do_not_replay_or_reveal_provider_body(monkeypatch, status, code,
                                                           uncertain):
    writer, events, key, guard = endpoint(monkeypatch, response(
        TOKEN.encode(), status=status, headers={"Location": "https://127.0.0.1/"},
    ))
    with pytest.raises(WebError, match=code) as raised:
        await run(key, guard)
    assert raised.value.uncertain is uncertain
    assert TOKEN not in str(raised.value)
    assert events.count("write") == events.count("commit") == 1
    assert len(writer.requests) == 1 and writer.closed and writer.joined


@pytest.mark.parametrize("body", [b'{"results":{}}', b'{"results":[],"results":[]}',
                                  b'{"results":[],"score":NaN}', b'not JSON'])
async def test_search_rejects_invalid_json_envelopes(monkeypatch, body):
    writer, _, key, guard = endpoint(monkeypatch, response(body))
    with pytest.raises(WebError, match="web_search_response_invalid") as raised:
        await run(key, guard)
    assert not raised.value.uncertain and len(writer.requests) == 1
    assert writer.closed and writer.joined


@pytest.mark.parametrize("wire,code,uncertain", [
    (response(size=search.TAVILY_RESPONSE_BYTES + 1), "web_search_response_limit", False),
    (response(size=6000), "web_search_response_unconfirmed", True),
    (response(headers={"Content-Encoding": "gzip"}), "web_search_response_invalid", False),
    (response(headers={"Content-Range": "bytes 0-8/9"}), "web_search_response_invalid", False),
    (b"HTTP/1.1 200 OK\r\n", "web_search_response_unconfirmed", True),
])
async def test_search_bounds_response_and_reports_lost_reply(monkeypatch, wire, code, uncertain):
    writer, _, key, guard = endpoint(monkeypatch, wire)
    with pytest.raises(WebError, match=code) as raised:
        await run(key, guard)
    assert raised.value.uncertain is uncertain
    assert len(writer.requests) == 1 and writer.closed and writer.joined


async def test_search_rejects_mixed_public_private_resolution_before_connection(monkeypatch):
    writer, events, key, guard = endpoint(monkeypatch, response(),
                                         addresses=("8.8.8.8", "169.254.169.254"))
    with pytest.raises(WebError, match="web_search_destination_unavailable"):
        await run(key, guard)
    assert events == ["guard", ("resolve", "api.tavily.com")]
    assert not writer.requests and not writer.closed


async def test_search_rechecks_authority_after_key_access_before_writing(monkeypatch):
    writer, events, key, _ = endpoint(monkeypatch, response())

    def revoked(*, commit=False):
        if commit:
            assert events[-1] == "key"
            raise WebError("fixture_revoked")

    with pytest.raises(WebError, match="fixture_revoked"):
        await run(key, revoked)
    assert not writer.requests and writer.closed and writer.joined


async def test_search_rejects_header_injection_and_a_query_containing_the_key(monkeypatch):
    writer, events, key, guard = endpoint(monkeypatch, response())
    with pytest.raises(WebError, match="web_search_key_invalid"):
        await run(lambda: TOKEN + "\r\nX-Fixture: secreto", guard)
    with pytest.raises(WebError, match="web_search_query_contains_credential"):
        await run(key, guard, query=f"Busca {TOKEN}")
    assert "commit" not in events and not writer.requests and writer.closed


@pytest.mark.parametrize("query,limit", [(" a", 1), ("a\u202e", 1), ("á" * 201, 1),
                                        ("a", True), ("a", 9)])
def test_search_validates_query_and_count(query, limit):
    with pytest.raises(WebError, match="web_search_arguments_invalid"):
        search.validate_tavily_request(query, limit)


async def test_search_distinguishes_pre_dispatch_and_post_dispatch_timeout(monkeypatch):
    writer, events, key, guard = endpoint(monkeypatch, response())
    with pytest.raises(WebError, match="web_search_timeout") as early:
        await run(key, guard, seconds=-1)
    assert not early.value.uncertain and not events
    writer.drain_gate = asyncio.Event()
    with pytest.raises(WebError, match="web_search_timeout") as late:
        await run(key, guard, seconds=0.05)
    assert late.value.uncertain and len(writer.requests) == 1
    assert writer.closed and writer.joined


async def test_search_cancellation_closes_the_same_writer_without_replay(monkeypatch):
    writer, _, key, guard = endpoint(monkeypatch, response())
    writer.drain_gate = asyncio.Event()
    task = asyncio.create_task(run(key, guard))
    try:
        await asyncio.wait_for(writer.wrote.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert len(writer.requests) == 1 and writer.closed and writer.joined
