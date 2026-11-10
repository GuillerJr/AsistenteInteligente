"""Remote extension contracts through bounded bytes and disposable TLS peers."""

import asyncio
import hashlib
import json
from dataclasses import replace

import pytest
from test_web import PUBLIC, response
from test_web import certificates as certificates
from test_web import peers as peers

import jarvis_core.plugin_catalog as catalog_module
from jarvis_core.plugin_catalog import (
    CATALOG_FORMAT,
    MAX_CATALOG_BYTES,
    MAX_RELEASES,
    download_plugin_archive,
    fetch_plugin_catalog,
    parse_plugin_catalog,
)
from jarvis_core.plugin_packages import MAX_ARCHIVE_BYTES, PluginError, parse_plugin_url

CATALOG = "https://fixture.example.org/catalog.json"
ARCHIVE = "https://fixture.example.org/caf%C3%A9.zip"
ARCHIVE_BODY = b"Bounded synthetic archive payload"
RELEASE = {"package_id": "jarvis.fixture", "version": "1.0.0", "archive_url": ARCHIVE,
           "archive_sha256": hashlib.sha256(ARCHIVE_BODY).hexdigest()}


def manifest(*releases):
    return json.dumps({"format": CATALOG_FORMAT, "releases": releases}).encode()


def catalog_response(body=None, *, headers=None, **options):
    return response(manifest(RELEASE) if body is None else body,
                    headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})},
                    **options)


def current():
    pass


@pytest.mark.parametrize("url", [
    "http://example.org/catalog.json",
    "https://user:secret@example.org/catalog.json",
    "https://example.org/catalog.json?token=synthetic",
    "https://example.org/catalog.json?",
    "https://example.org/catalog.json#versions",
    "https://example.org:443/catalog.json",
    "https://EXAMPLE.ORG/catalog.json",
    "https://example.org/café.zip",
    "https://example.org",
    "https://127.0.0.1/catalog.json",
    "https://[::1]/catalog.json",
])
def test_url_requires_exact_public_https_without_credentials_or_query(url):
    with pytest.raises(PluginError, match=r"^plugin_remote_url_invalid$"):
        parse_plugin_url(url)


def test_catalog_hashes_exact_wire_bytes_and_selects_exact_versions():
    version_two = {**RELEASE, "version": "2.0.0", "archive_url": ARCHIVE + ".v2"}
    raw = manifest(RELEASE, version_two) + b"\n"
    catalog = parse_plugin_catalog(raw, CATALOG)
    assert catalog.public() == {"url": CATALOG, "sha256": hashlib.sha256(raw).hexdigest(),
                                "source_verified": False, "releases": [RELEASE, version_two]}
    assert catalog.select("jarvis.fixture", "2.0.0").public() == version_two
    assert catalog.select("jarvis.fixture", "1.0.0").catalog_url == CATALOG
    with pytest.raises(PluginError, match=r"^plugin_catalog_release_missing$"):
        catalog.select("jarvis.fixture", "1.0.1")
    assert parse_plugin_catalog(manifest(), CATALOG).releases == ()


@pytest.mark.parametrize("raw, code", [
    (b"", "plugin_catalog_size_invalid"),
    (b" " * (MAX_CATALOG_BYTES + 1), "plugin_catalog_size_invalid"),
    (b"\xff", "plugin_catalog_json_invalid"),
    (manifest(RELEASE).decode().encode("utf-16"), "plugin_catalog_json_invalid"),
    (b'{"format":"jarvis-extension-catalog/1","releases":[NaN]}', "plugin_catalog_json_invalid"),
    (b'{"format":"jarvis-extension-catalog/1","releases":[1e999]}', "plugin_catalog_json_invalid"),
    (b'{"releases":[],"releases":[],"format":"jarvis-extension-catalog/1"}',
     "plugin_catalog_json_invalid"),
    (b"[" * 1200 + b"]" * 1200, "plugin_catalog_json_invalid"),
    (b'{"format":"jarvis-extension-catalog/2","releases":[]}', "plugin_catalog_schema_invalid"),
    (manifest({**RELEASE, "description": "extra field"}), "plugin_catalog_schema_invalid"),
    (manifest(*[RELEASE] * (MAX_RELEASES + 1)), "plugin_catalog_schema_invalid"),
    (manifest(RELEASE, {**RELEASE, "archive_url": ARCHIVE + ".replacement"}),
     "plugin_catalog_duplicate_release"),
    (manifest({**RELEASE, "archive_url": "https://other.example.org/a.zip"}),
     "plugin_catalog_origin_mismatch"),
    (manifest({**RELEASE, "archive_url": CATALOG}), "plugin_catalog_origin_mismatch"),
    (manifest({**RELEASE, "archive_url": ARCHIVE + "?token=secret"}), "plugin_remote_url_invalid"),
    (manifest({**RELEASE, "archive_sha256": "A" * 64}), "plugin_digest_invalid"),
])
def test_catalog_rejects_malformed_or_ambiguous_releases(raw, code):
    with pytest.raises(PluginError, match=f"^{code}$"):
        parse_plugin_catalog(raw, CATALOG)


async def test_catalog_and_selected_archive_make_two_exact_gets(peers):
    raw = manifest(RELEASE)
    archive = response(ARCHIVE_BODY, headers={"Content-Type": "application/zip"})

    async def reply(index, _reader, writer):
        writer.write(catalog_response(raw, headers={"Set-Cookie": "synthetic=secret"})
                     if index == 1 else archive)
        await writer.drain()

    peer = await peers(reply)
    options = {"guard": current, "resolver": peer.resolver, "connector": peer.connector}
    catalog = await fetch_plugin_catalog(CATALOG, expected_sha256=hashlib.sha256(raw).hexdigest(),
                                         **options)
    assert catalog.public()["sha256"] == hashlib.sha256(raw).hexdigest()
    assert len(peer.requests) == 1
    assert await download_plugin_archive(catalog.select("jarvis.fixture", "1.0.0"),
                                         **options) == ARCHIVE_BODY
    assert peer.connections == [(PUBLIC, "fixture.example.org")] * 2
    assert peer.resolutions == ["fixture.example.org"] * 2
    assert peer.requests == [
        b"GET /catalog.json HTTP/1.1\r\nHost: fixture.example.org\r\n"
        b"User-Agent: Jarvis/0.1\r\nAccept: application/json\r\n"
        b"Accept-Encoding: identity\r\nConnection: close\r\n\r\n",
        b"GET /caf%C3%A9.zip HTTP/1.1\r\nHost: fixture.example.org\r\n"
        b"User-Agent: Jarvis/0.1\r\nAccept: application/zip, application/x-tar, "
        b"application/octet-stream\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n",
    ]


async def test_catalog_hash_is_required_before_parsing(peers, monkeypatch):
    peer = await peers(catalog_response(b"malformed catalog"))

    def unexpected(*_):
        pytest.fail("A digest mismatch must be rejected before parsing.")

    monkeypatch.setattr(catalog_module, "parse_plugin_catalog", unexpected)
    options = {"guard": current, "resolver": peer.resolver, "connector": peer.connector}
    with pytest.raises(PluginError, match=r"^plugin_digest_invalid$"):
        await fetch_plugin_catalog(CATALOG, expected_sha256="invalid", **options)
    assert peer.resolutions == []
    with pytest.raises(PluginError, match=r"^plugin_remote_catalog_changed$"):
        await fetch_plugin_catalog(CATALOG, expected_sha256="0" * 64, **options)
    assert len(peer.requests) == 1


@pytest.mark.parametrize("raw, code", [
    (catalog_response(status=302, headers={"Location": "/catalog-v2.json"}),
     "plugin_download_redirect_blocked"),
    (catalog_response(status=206), "plugin_download_partial_response"),
    (catalog_response(headers={"Content-Range": "bytes 0-16/30"}),
     "plugin_download_partial_response"),
    (catalog_response(status=401), "plugin_download_http_status"),
    (catalog_response(headers={"Content-Type": "text/html"}),
     "plugin_download_content_type_unsupported"),
    (catalog_response(headers={"Content-Encoding": "gzip"}),
     "plugin_download_content_encoding_unsupported"),
    (catalog_response(length=False, headers={"Content-Length": str(MAX_CATALOG_BYTES + 1)}),
     "web_body_limit"),
    (catalog_response(headers={"Transfer-Encoding": "chunked"}), "web_framing_ambiguous"),
    (catalog_response(b"1\r\n{\r\n", length=False, headers={"Transfer-Encoding": "chunked"}),
     "web_body_incomplete"),
])
async def test_catalog_blocks_unapproved_http_variants(peers, raw, code):
    peer = await peers(raw)
    with pytest.raises(PluginError, match=f"^{code}$"):
        await fetch_plugin_catalog(CATALOG, expected_sha256="0" * 64,
                                   guard=current, resolver=peer.resolver,
                                   connector=peer.connector)
    assert len(peer.connections) == len(peer.requests) == 1


async def test_archive_rejects_changed_hash_and_checks_origin_before_connect(peers):
    peer = await peers(response(b"changed bytes", headers={"Content-Type": "application/x-tar"}))
    options = {"guard": current, "resolver": peer.resolver, "connector": peer.connector}
    release = parse_plugin_catalog(manifest(RELEASE), CATALOG).releases[0]
    with pytest.raises(PluginError, match=r"^plugin_catalog_origin_mismatch$"):
        await download_plugin_archive(replace(release, archive_url="https://other.example.org/a"),
                                      **options)
    assert peer.resolutions == []
    with pytest.raises(PluginError, match=r"^plugin_archive_digest_mismatch$"):
        await download_plugin_archive(release, **options)
    assert len(peer.requests) == 1


async def test_archive_enforces_own_size_cap_before_reading(peers):
    peer = await peers(response(b"", length=False, headers={"Content-Type": "application/zip",
                                     "Content-Length": str(MAX_ARCHIVE_BYTES + 1)}))
    release = parse_plugin_catalog(manifest(RELEASE), CATALOG).releases[0]
    with pytest.raises(PluginError, match=r"^web_body_limit$"):
        await download_plugin_archive(release, guard=current, resolver=peer.resolver,
                                      connector=peer.connector)


async def test_mixed_dns_answers_never_open_a_connection():
    async def resolver(_):
        return PUBLIC, "169.254.169.254"

    async def unexpected(*_):
        pytest.fail("A private DNS answer must block the entire lookup.")

    with pytest.raises(PluginError, match=r"^web_address_blocked$"):
        await fetch_plugin_catalog(CATALOG, expected_sha256="0" * 64, guard=current,
                                   resolver=resolver, connector=unexpected)


async def test_revocation_after_tls_closes_before_sending_get(peers):
    peer = await peers(catalog_response())

    def guard():
        if peer.connected.is_set():
            raise PluginError("synthetic_owner_revoked")

    with pytest.raises(PluginError, match=r"^synthetic_owner_revoked$"):
        await fetch_plugin_catalog(CATALOG, expected_sha256="0" * 64,
                                   guard=guard, resolver=peer.resolver,
                                   connector=peer.connector)
    assert peer.requests == []
    async with asyncio.timeout(2):
        await peer.closed.wait()


@pytest.mark.parametrize("deadline", [True, False])
async def test_late_dns_cannot_dispatch_when_callback_consumes_cancellation(deadline):
    ready = asyncio.Event()

    async def resolver(_):
        ready.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            return (PUBLIC,)

    async def unexpected(*_):
        pytest.fail("A cancelled DNS lookup must not open TLS.")

    task = asyncio.create_task(fetch_plugin_catalog(
        CATALOG, expected_sha256="0" * 64, guard=current, resolver=resolver,
        connector=unexpected, timeout=0.05 if deadline else 20))
    await ready.wait()
    if deadline:
        with pytest.raises(PluginError, match=r"^plugin_download_deadline$"):
            await task
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
