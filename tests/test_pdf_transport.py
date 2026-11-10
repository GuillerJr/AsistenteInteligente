"""Public PDF transport exercised through a disposable loopback TLS peer."""

import asyncio
from dataclasses import replace

import pytest
from test_web import PUBLIC, response
from test_web import certificates as certificates
from test_web import peers as peers

from jarvis_core.pdf_transport import download_public_pdf, parse_pdf_url
from jarvis_core.tools import ToolError
from jarvis_core.web import WebError

# This tests envelope recognition only. Deep PDF parsing requires a different
# approval and is covered at the attachment inspection boundary.
BODY = b"%PDF-1.7\n% sintetico\n%%EOF\r\n"
URL = "https://fixture.example.org/caf%C3%A9.pdf"


def pdf_response(body=BODY, *, status=200, headers=None, length=True):
    return response(body, status=status, length=length,
                    headers={"Content-Type": "application/pdf", **(headers or {})})


@pytest.mark.parametrize("url", [
    "http://example.org/documento.pdf",
    "https://example.org/documento.pdf?token=synthetic",
    "https://example.org/documento.pdf?",
    "https://example.org/documento.pdf#page=2",
    "https://user:secret@example.org/documento.pdf",
    "https://example.org:443/documento.pdf",
    "https://EXAMPLE.ORG/documento.pdf",
    "https://example.org/café.pdf",
    "https://example.org",
    "https://example.local/documento.pdf",
    "https://127.0.0.1/documento.pdf",
    "https://[::1]/documento.pdf",
])
def test_pdf_rejects_secrets_private_addresses_and_unreviewed_normalization(url):
    with pytest.raises(WebError, match=r"^pdf_url_invalid$"):
        parse_pdf_url(url)


async def test_one_approved_request_pins_dns_and_preserves_the_encoded_target(peers):
    peer = await peers(pdf_response(headers={"Set-Cookie": "synthetic=1; Secure",
                                             "Content-Disposition": "attachment; filename=other"}))
    checks = []

    def guard(*, commit):
        checks.append(("guard", commit))

    async def resolver(host):
        checks.append(("dns", host))
        return await peer.resolver(host)

    async def connector(address, host):
        checks.append(("tls", address, host))
        return await peer.connector(address, host)

    result = await download_public_pdf(parse_pdf_url(URL), guard=guard,
                                       resolver=resolver, connector=connector)
    assert result == BODY
    assert checks[:5] == [
        ("guard", False), ("dns", "fixture.example.org"), ("guard", False),
        ("tls", PUBLIC, "fixture.example.org"), ("guard", True),
    ]
    assert checks.count(("guard", True)) == 1
    assert checks[-3:] == [("guard", False)] * 3
    assert peer.resolutions == ["fixture.example.org"]
    assert peer.requests == [
        b"GET /caf%C3%A9.pdf HTTP/1.1\r\nHost: fixture.example.org\r\n"
        b"User-Agent: Jarvis/0.1\r\nAccept: application/pdf\r\n"
        b"Accept-Encoding: identity\r\nConnection: close\r\n\r\n",
    ]


@pytest.mark.parametrize("status, headers, body, code", [
    (302, {"Location": "/same-origin.pdf"}, BODY, "pdf_redirect_blocked"),
    (307, {"Location": "https://127.0.0.1/private?secret=synthetic"}, BODY, "pdf_redirect_blocked"),
    (206, {}, BODY, "pdf_partial_response"),
    (200, {"Content-Range": "bytes 0-11/12"}, BODY, "pdf_partial_response"),
    (404, {}, BODY, "pdf_http_status"),
    (200, {"Content-Type": "application/octet-stream"}, BODY, "pdf_content_type_unsupported"),
    (200, {"Content-Type": "text/html"}, BODY, "pdf_content_type_unsupported"),
    (200, {"Content-Encoding": "gzip"}, BODY, "pdf_content_encoding_unsupported"),
    (200, {}, b"<html>%%EOF", "pdf_invalid_bytes"),
    (200, {}, b"%PDF-9.9\n%%EOF", "pdf_invalid_bytes"),
    (200, {}, b"%PDF-1.7\n", "pdf_invalid_bytes"),
    (200, {}, BODY + b"unexpected bytes", "pdf_invalid_bytes"),
])
async def test_pdf_rejects_redirects_partial_or_disguised_responses(peers, status, headers, body,
                                                             code):
    peer = await peers(pdf_response(body, status=status, headers=headers))
    with pytest.raises(WebError, match=f"^{code}$"):
        await download_public_pdf(parse_pdf_url(URL), guard=lambda **_: None,
                                  resolver=peer.resolver, connector=peer.connector)
    assert len(peer.requests) == 1
    assert len(peer.connections) == 1


@pytest.mark.parametrize("raw, limit, code", [
    (pdf_response(), len(BODY) - 1, "web_body_limit"),
    (pdf_response(length=False, headers={"Content-Length": str(len(BODY) + 1)}),
     1024, "web_body_incomplete"),
    (pdf_response(BODY, headers={"Transfer-Encoding": "chunked"}), 1024, "web_framing_ambiguous"),
    (pdf_response(b"ff\r\n", headers={"Transfer-Encoding": "chunked"}, length=False),
     64, "web_body_limit"),
    (pdf_response(length=False), len(BODY) - 1, "web_body_limit"),
])
async def test_pdf_bounds_every_http_body_framing(peers, raw, limit, code):
    peer = await peers(raw)
    with pytest.raises(WebError, match=f"^{code}$"):
        await download_public_pdf(parse_pdf_url(URL), guard=lambda **_: None, max_body_bytes=limit,
                                  resolver=peer.resolver, connector=peer.connector)


async def test_pdf_accepts_valid_chunked_response_with_no_metadata_reinterpretation(peers):
    wire = f"{len(BODY):x}\r\n".encode() + BODY + b"\r\n0\r\nX-Fixture: synthetic\r\n\r\n"
    peer = await peers(pdf_response(wire, headers={"Transfer-Encoding": "chunked"}, length=False))
    assert await download_public_pdf(parse_pdf_url(URL), guard=lambda **_: None,
                                     resolver=peer.resolver, connector=peer.connector) == BODY


async def test_pdf_mixed_public_and_private_dns_answers_never_connect():
    async def resolver(host):
        assert host == "fixture.example.org"
        return (PUBLIC, "169.254.169.254")

    async def unexpected(*_):
        pytest.fail("Private answer must block the entire lookup.")

    with pytest.raises(WebError, match=r"^web_address_blocked$"):
        await download_public_pdf(parse_pdf_url(URL), guard=lambda **_: None,
                                  resolver=resolver, connector=unexpected)


async def test_pdf_rechecks_authority_after_connect_and_closes_before_any_request(peers):
    peer = await peers(pdf_response())

    def guard(*, commit):
        if commit:
            assert peer.connected.is_set()
            raise ToolError("synthetic_revocation")

    with pytest.raises(ToolError, match=r"^synthetic_revocation$"):
        await download_public_pdf(parse_pdf_url(URL), guard=guard,
                                  resolver=peer.resolver, connector=peer.connector)
    assert not peer.requests
    async with asyncio.timeout(2):
        await peer.closed.wait()


async def test_pdf_expired_resolver_cannot_dispatch_even_if_it_consumes_cancellation():
    async def resolver(_):
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            return (PUBLIC,)

    async def unexpected(*_):
        pytest.fail("A late DNS result must not open TLS.")

    with pytest.raises(TimeoutError):
        await download_public_pdf(parse_pdf_url(URL), guard=lambda **_: None, timeout=0.05,
                                  resolver=resolver, connector=unexpected)


async def test_pdf_transport_rejects_mismatched_parsed_authority_before_lookup():
    forged = replace(parse_pdf_url(URL), hostname="not-the-reviewed.example.org")

    def unexpected(**_):
        pytest.fail("The transport must reject mismatched approved URL fields before the guard.")

    with pytest.raises(WebError, match=r"^pdf_url_invalid$"):
        await download_public_pdf(forged, guard=unexpected)
