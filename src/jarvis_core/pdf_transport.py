"""One approved HTTPS GET for a public PDF, with bounded raw bytes."""

from __future__ import annotations

import asyncio
import math
import re

from jarvis_core.web import (
    PublicURL,
    WebError,
    _body,
    _headers,
    connect_pinned,
    parse_url,
    public_ip,
    resolve_public,
)

MAX_PDF_BYTES = 16 * 1024 * 1024
_PDF_HEADER = re.compile(rb"%PDF-(?:1\.[0-7]|2\.0)[\r\n]")
_PDF_WHITESPACE = b"\x00\t\n\x0c\r "


def parse_pdf_url(value: str) -> PublicURL:
    """Require the reviewed spelling and omit all query and fragment data."""
    try:
        parsed = parse_url(value)
    except (WebError, UnicodeError):
        raise WebError("pdf_url_invalid") from None
    if "?" in value or parsed.canonical != value:
        raise WebError("pdf_url_invalid")
    return parsed


async def download_public_pdf(
    url: PublicURL, *, guard, timeout=20, max_body_bytes=MAX_PDF_BYTES,
    resolver=None, connector=None,
) -> bytes:
    """Return unparsed bytes. The caller owns approval, cancellation and storage."""
    if type(url) is not PublicURL or parse_pdf_url(url.canonical) != url:
        raise WebError("pdf_url_invalid")
    if (not callable(guard) or type(timeout) not in {int, float} or not math.isfinite(timeout)
            or not 0.05 <= timeout <= 20 or type(max_body_bytes) is not int
            or not 1 <= max_body_bytes <= MAX_PDF_BYTES
            or (resolver is not None and not callable(resolver))
            or (connector is not None and not callable(connector))):
        raise WebError("pdf_transport_configuration_invalid")
    resolver = resolve_public if resolver is None else resolver
    connector = connect_pinned if connector is None else connector
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout

    def check_current(*, commit=False):
        # Also fence off trusted callbacks that consume cancellation.
        if loop.time() >= deadline:
            raise TimeoutError
        guard(commit=commit)

    writer = None
    async with asyncio.timeout_at(deadline):
        try:
            check_current()
            addresses = await resolver(url.hostname)
            if not isinstance(addresses, (tuple, list)) or not 1 <= len(addresses) <= 32:
                raise WebError("web_dns_limit")
            pinned = tuple(public_ip(address) for address in addresses)
            check_current()
            reader, writer = await connector(pinned[0], url.hostname)
            request = (
                f"GET {url.target} HTTP/1.1\r\nHost: {url.host_header}\r\n"
                "User-Agent: Jarvis/0.1\r\nAccept: application/pdf\r\n"
                "Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            check_current(commit=True)
            writer.write(request)
            await writer.drain()
            status, fields = await _headers(reader)
            check_current()
            if 300 <= status < 400:
                raise WebError("pdf_redirect_blocked")
            if status == 206 or "content-range" in fields:
                raise WebError("pdf_partial_response")
            if status != 200:
                raise WebError("pdf_http_status")
            if fields.get("content-type", "").split(";", 1)[0].strip().lower() != "application/pdf":
                raise WebError("pdf_content_type_unsupported")
            if fields.get("content-encoding", "identity").lower() != "identity":
                raise WebError("pdf_content_encoding_unsupported")
            data = await _body(reader, fields, max_body_bytes)
            check_current()
            if (not _PDF_HEADER.match(data)
                    or not data[-1024:].rstrip(_PDF_WHITESPACE).endswith(b"%%EOF")):
                raise WebError("pdf_invalid_bytes")
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 0.5)
                except (OSError, TimeoutError):
                    pass
    check_current()
    return data
