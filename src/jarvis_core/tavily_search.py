"""One approved Tavily Search POST and a bounded projection of external results."""

from __future__ import annotations

import asyncio
import json
import math
import re
import unicodedata
from collections.abc import Callable
from urllib.parse import unquote

from jarvis_core.web import (
    WebError,
    _body,
    _ExtractionDone,
    _headers,
    _TextHTML,
    connect_pinned,
    parse_url,
    public_ip,
    resolve_public,
)

TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"
TAVILY_QUERY_BYTES = 400
TAVILY_MAX_RESULTS = 8
TAVILY_MAX_SECONDS = 20
TAVILY_RESPONSE_BYTES = 192 * 1024
_ENDPOINT = parse_url(TAVILY_SEARCH_ENDPOINT)
_KEY = re.compile(r"tvly-[A-Za-z0-9_-]{8,248}")
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")
_UNSAFE_TEXT = {"Cc", "Cf", "Cs", "Zl", "Zp"}


def valid_tavily_key(key: object) -> bool:
    return type(key) is str and _KEY.fullmatch(key) is not None


def validate_tavily_request(query: object, limit: object) -> None:
    if (type(query) is not str or not query or query != query.strip()
            or any(unicodedata.category(char) in _UNSAFE_TEXT for char in query)
            or len(query.encode()) > TAVILY_QUERY_BYTES
            or type(limit) is not int or not 1 <= limit <= TAVILY_MAX_RESULTS):
        raise WebError("web_search_arguments_invalid")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("invalid_json_constant")


def _plain_text(value, limit, key):
    if type(value) is not str:
        return ""
    if key in value:
        return None
    parser = _TextHTML()
    try:
        parser.feed(value[:8192])
        parser.close()
    except _ExtractionDone:
        pass
    except (AssertionError, ValueError):
        return ""
    visible = "".join(parser.parts)
    clean = "".join(
        (" " if char.isspace() else "") if unicodedata.category(char) in _UNSAFE_TEXT else char
        for char in visible
    )
    clean = " ".join(clean.split())
    if key in clean:
        return None
    return clean.encode()[:limit].decode("utf-8", errors="ignore").rstrip()


def _results(data, limit, key):
    try:
        reply = json.loads(data.decode("utf-8"), object_pairs_hook=_object,
                           parse_constant=_invalid_constant)
        rows = reply["results"]
        if type(rows) is not list:
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise WebError("web_search_response_invalid") from None
    results, seen = [], set()
    for rank, row in enumerate(rows[:limit], 1):
        if type(row) is not dict:
            continue
        url = row.get("url")
        if type(url) is not str:
            continue
        try:
            if key in unquote(url, errors="replace"):
                continue
            # URL validation is syntactic here. Result hosts are never resolved
            # or contacted by the search adapter.
            source = parse_url(url)
        except (WebError, UnicodeError):
            continue
        # Browsers interpret hosts ending in a numeric label as IPv4, including
        # alternate spellings such as 0x7f.0.0.1. parse_url already vetted dotted IPv4.
        if (_NUMERIC_LABEL.fullmatch(source.hostname.rsplit(".", 1)[-1])
                and not re.fullmatch(r"[0-9.]+", source.hostname)):
            continue
        url = source.canonical
        title = _plain_text(row.get("title"), 160, key)
        snippet = _plain_text(row.get("content"), 384, key)
        if len(url.encode()) > 768 or url in seen or not title or snippet is None:
            continue
        seen.add(url)
        results.append({"rank": rank, "title": title, "url": url, "snippet": snippet})
    return results


def _check_status(status):
    if status == 200:
        return
    if 300 <= status < 400:
        raise WebError("web_search_redirect_blocked")
    if status in {401, 403}:
        raise WebError("web_search_auth_rejected")
    if status == 429:
        raise WebError("web_search_rate_limited")
    if status in {432, 433}:
        raise WebError("web_search_usage_limit")
    raise WebError("web_search_provider_error", uncertain=status >= 500)


async def search_tavily(
    query: str, limit: int, *, api_key: Callable[[], str],
    guard: Callable[..., None], deadline: float,
) -> list[dict]:
    """Return selected result metadata. Only this fixed destination receives the key."""
    validate_tavily_request(query, limit)
    loop = asyncio.get_running_loop()
    if (not callable(api_key) or not callable(guard) or type(deadline) not in {int, float}
            or not math.isfinite(deadline) or deadline > loop.time() + TAVILY_MAX_SECONDS):
        raise WebError("web_search_transport_configuration_invalid")

    def current(*, commit=False):
        if loop.time() >= deadline:
            raise TimeoutError
        guard(commit=commit)

    body = json.dumps({
        "query": query, "max_results": limit, "search_depth": "basic",
        "include_answer": False, "include_raw_content": False, "include_images": False,
        "auto_parameters": False,
    }, ensure_ascii=False, separators=(",", ":")).encode()
    writer, dispatched = None, False
    try:
        async with asyncio.timeout_at(deadline):
            current()
            try:
                addresses = await resolve_public(_ENDPOINT.hostname)
                if not isinstance(addresses, (tuple, list)) or not 1 <= len(addresses) <= 32:
                    raise WebError("web_search_destination_unavailable")
                pinned = tuple(public_ip(address) for address in addresses)
            except WebError:
                raise WebError("web_search_destination_unavailable") from None
            current()
            reader, writer = await connect_pinned(pinned[0], _ENDPOINT.hostname)
            current()
            key = api_key()
            if not valid_tavily_key(key):
                raise WebError("web_search_key_invalid")
            if key in query:
                raise WebError("web_search_query_contains_credential")
            request = (
                f"POST {_ENDPOINT.target} HTTP/1.1\r\nHost: {_ENDPOINT.host_header}\r\n"
                f"Authorization: Bearer {key}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nUser-Agent: Jarvis/0.1\r\n"
                "Accept: application/json\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
            ).encode("ascii") + body
            current(commit=True)
            dispatched = True
            writer.write(request)
            await writer.drain()
            try:
                status, fields = await _headers(reader)
            except WebError:
                raise WebError("web_search_response_unconfirmed", uncertain=True) from None
            current()
            _check_status(status)
            mime = fields.get("content-type", "").split(";", 1)[0].strip().lower()
            if (mime != "application/json" or "content-range" in fields
                    or fields.get("content-encoding", "identity").lower() != "identity"):
                raise WebError("web_search_response_invalid")
            try:
                data = await _body(reader, fields, TAVILY_RESPONSE_BYTES)
            except WebError as error:
                code = ("web_search_response_unconfirmed" if error.uncertain
                        else "web_search_response_limit")
                raise WebError(code, uncertain=error.uncertain) from None
            current()
            results = _results(data, limit, key)
            current()
    except TimeoutError:
        raise WebError("web_search_timeout", uncertain=dispatched) from None
    except OSError:
        raise WebError("web_search_transport_failed", uncertain=dispatched) from None
    finally:
        if writer is not None:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 0.5)
            except (OSError, TimeoutError):
                pass
    try:
        current()
    except TimeoutError:
        raise WebError("web_search_timeout", uncertain=dispatched) from None
    return results
