"""Bounded, credential-free access to Parallel's public Search MCP tool."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from contextlib import suppress

from jarvis_core.mcp import HTTP_COMPAT_VERSION, McpError, _json_data, _object_pairs
from jarvis_core.mcp_http import McpHTTPError, McpHTTPNetwork
from jarvis_core.web import WebError, _ExtractionDone, _TextHTML, parse_url

SEARCH_ENDPOINT = "https://mcp.parallel.ai/mcp"
SEARCH_PROVIDER = "parallel-free"
SEARCH_QUERY_BYTES = 400
SEARCH_MAX_RESULTS = 8
SEARCH_RESPONSE_BYTES = 256 * 1024
_UNSAFE_TEXT = {"Cc", "Cf", "Cs", "Zl", "Zp"}
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")


def validate_search_request(query: object, limit: object) -> None:
    if (type(query) is not str or not query or query != query.strip()
            or any(unicodedata.category(char) in _UNSAFE_TEXT for char in query)
            or len(query.encode()) > SEARCH_QUERY_BYTES
            or type(limit) is not int or not 1 <= limit <= SEARCH_MAX_RESULTS):
        raise WebError("web_search_arguments_invalid")


def _plain_text(value, budget):
    if type(value) is not str:
        return ""
    parser = _TextHTML()
    try:
        parser.feed(value[:8192])
        parser.close()
    except _ExtractionDone:
        pass
    except (AssertionError, ValueError):
        return ""
    clean = "".join(
        (" " if char.isspace() else "") if unicodedata.category(char) in _UNSAFE_TEXT else char
        for char in "".join(parser.parts)
    )
    return " ".join(clean.split()).encode()[:budget].decode("utf-8", errors="ignore").rstrip()


def _results(result, limit):
    report = result.get("structuredContent")
    rows = report.get("results") if type(report) is dict else None
    if type(rows) is not list:
        raise WebError("web_search_response_invalid")
    sources, seen = [], set()
    for rank, row in enumerate(rows[:limit], 1):
        if type(row) is not dict:
            continue
        try:
            source = parse_url(row.get("url"))
        except (WebError, UnicodeError):
            continue
        # Browsers can interpret additional numeric hostname spellings as IPv4.
        if (_NUMERIC_LABEL.fullmatch(source.hostname.rsplit(".", 1)[-1])
                and not re.fullmatch(r"[0-9.]+", source.hostname)):
            continue
        url = source.canonical
        title = _plain_text(row.get("title"), 160)
        if len(url.encode()) > 768 or url in seen or not title:
            continue
        excerpts = row.get("excerpts")
        snippet = ""
        if type(excerpts) is list:
            snippet = next((clean for value in excerpts[:8]
                            if (clean := _plain_text(value, 384))), "")
        seen.add(url)
        sources.append({"rank": rank, "title": title, "url": url, "snippet": snippet})
    return sources


def _decode(payload):
    try:
        return _json_data(json.loads(payload, object_pairs_hook=_object_pairs))
    except (ValueError, UnicodeError, RecursionError, McpError):
        raise WebError("web_search_response_invalid") from None


def _matching_reply(message, request_id):
    if type(message) is not dict or message.get("jsonrpc") != "2.0":
        raise WebError("web_search_response_invalid")
    if request_id is not None and type(message.get("id")) is int and message["id"] == request_id:
        if ("error" in message) == ("result" in message):
            raise WebError("web_search_response_invalid")
        if type(message.get("error")) is dict:
            raise WebError("web_search_provider_error")
        if type(message.get("result")) is dict:
            return message["result"]
    raise WebError("web_search_response_invalid")


def _status(status, expected):
    if status == expected:
        return
    if 300 <= status < 400:
        raise WebError("web_search_redirect_blocked")
    if status in {401, 403}:
        raise WebError("web_search_auth_rejected")
    if status == 429:
        raise WebError("web_search_rate_limited")
    raise WebError("web_search_provider_error", uncertain=status >= 500)


async def _exchange(network, headers, message, *, dispatch=None):
    request_id = message.get("id")
    exchange = await network.open(
        SEARCH_ENDPOINT, method="POST", headers=headers,
        body=json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False,
                        separators=(",", ":")).encode(),
        maximum=SEARCH_RESPONSE_BYTES, before_dispatch=dispatch,
    )
    try:
        if exchange.status != (202 if request_id is None else 200):
            # Finish the framed reply before TLS shutdown. Ignore its text.
            with suppress(McpHTTPError, EOFError, asyncio.LimitOverrunError):
                await exchange.body()
        _status(exchange.status, 202 if request_id is None else 200)
        if "content-range" in exchange.headers:
            raise WebError("web_search_response_invalid")
        if request_id is None:
            if await exchange.body():
                raise WebError("web_search_response_invalid")
            return None, exchange.headers
        mime = exchange.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if mime == "application/json":
            reply = _matching_reply(_decode(await exchange.body()), request_id)
            return reply, exchange.headers
        if mime == "text/event-stream":
            reply = None
            async for event, data in exchange.events():
                if event != "message":
                    raise WebError("web_search_response_invalid")
                message = _decode(data)
                # Only protocol notifications may precede the response.
                if (type(message) is dict and message.get("jsonrpc") == "2.0"
                        and "id" not in message and type(message.get("method")) is str
                        and message["method"].startswith("notifications/")):
                    continue
                if reply is not None:
                    raise WebError("web_search_response_invalid")
                reply = _matching_reply(message, request_id)
            if reply is None:
                raise WebError("web_search_response_unconfirmed", uncertain=True)
            return reply, exchange.headers
        raise WebError("web_search_response_invalid")
    finally:
        await exchange.close()
        network.release(exchange)


async def search_parallel(query, limit, *, guard, deadline):
    validate_search_request(query, limit)
    loop = asyncio.get_running_loop()
    dispatched = False

    def current():
        if loop.time() >= deadline:
            raise TimeoutError
        guard()

    def send_query():
        nonlocal dispatched
        current()
        guard(commit=True)
        dispatched = True

    network = McpHTTPNetwork(before_effect=current)
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "User-Agent": "Jarvis/0.1",
    }
    try:
        async with asyncio.timeout_at(deadline):
            current()
            initialized, fields = await _exchange(network, headers, {
                "id": 1, "method": "initialize", "params": {
                    "protocolVersion": HTTP_COMPAT_VERSION, "capabilities": {},
                    "clientInfo": {"name": "Jarvis", "version": "0.1"},
                },
            })
            if initialized.get("protocolVersion") != HTTP_COMPAT_VERSION:
                raise WebError("web_search_protocol_unsupported")
            headers["MCP-Protocol-Version"] = HTTP_COMPAT_VERSION
            session = fields.get("mcp-session-id")
            if session is not None:
                if not re.fullmatch(r"[\x21-\x7e]{1,4096}", session):
                    raise WebError("web_search_response_invalid")
                headers["Mcp-Session-Id"] = session
            await _exchange(network, headers, {"method": "notifications/initialized"})
            result, _ = await _exchange(network, headers, {
                "id": 2, "method": "tools/call", "params": {
                    "name": "web_search", "arguments": {
                        "objective": query, "search_queries": [query[:200].rstrip()],
                    },
                },
            }, dispatch=send_query)
            current()
            is_error = result.get("isError", False)
            if type(is_error) is not bool:
                raise WebError("web_search_response_invalid")
            if is_error:
                raise WebError("web_search_provider_error")
            return _results(result, limit)
    except TimeoutError:
        raise WebError("web_search_timeout", uncertain=dispatched) from None
    except McpHTTPError as error:
        if error.code in {"http_body_limit", "sse_event_limit"}:
            raise WebError("web_search_response_limit") from None
        raise WebError("web_search_response_unconfirmed" if dispatched else
                       "web_search_destination_unavailable", uncertain=dispatched) from None
    except (OSError, EOFError, UnicodeError, asyncio.LimitOverrunError):
        raise WebError("web_search_transport_failed", uncertain=dispatched) from None
    except WebError as error:
        if error.code.startswith("web_search_"):
            if error.uncertain and not dispatched:
                raise WebError(error.code) from None
            raise
        raise WebError("web_search_destination_unavailable", uncertain=dispatched) from None
    finally:
        # The exchange already checked shutdown. A failed join here must not
        # hide cancellation or overwrite the original transport verdict.
        with suppress(McpHTTPError):
            await network.aclose()
