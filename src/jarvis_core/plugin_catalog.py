"""Bounded public HTTPS catalogs and digest-pinned Jarvis extension archives."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass

from jarvis_core.plugin_packages import (
    MAX_ARCHIVE_BYTES,
    PluginError,
    _object,
    digest,
    identity,
    parse_plugin_url,
)
from jarvis_core.plugin_packages import version as plugin_version
from jarvis_core.web import WebError, _body, _headers, connect_pinned, public_ip, resolve_public

CATALOG_FORMAT = "jarvis-extension-catalog/1"
MAX_CATALOG_BYTES = 128 * 1024
MAX_RELEASES = 32
_RELEASE_FIELDS = frozenset({"package_id", "version", "archive_sha256", "archive_url"})
_ARCHIVE_TYPES = ("application/zip", "application/x-tar", "application/octet-stream")


@dataclass(frozen=True)
class PluginRelease:
    package_id: str
    version: str
    archive_sha256: str
    archive_url: str
    catalog_url: str

    def public(self):
        return {field: getattr(self, field) for field in sorted(_RELEASE_FIELDS)}


@dataclass(frozen=True)
class PluginCatalog:
    url: str
    sha256: str
    releases: tuple[PluginRelease, ...]

    def public(self):
        return {"url": self.url, "sha256": self.sha256, "source_verified": False,
                "releases": [release.public() for release in self.releases]}

    def select(self, package_id, version):
        identity(package_id)
        plugin_version(version)
        for release in self.releases:
            if (release.package_id, release.version) == (package_id, version):
                return release
        raise PluginError("plugin_catalog_release_missing")


def _reject_number(_value):
    raise PluginError("plugin_catalog_json_invalid")


def parse_plugin_catalog(raw, url):
    catalog_url = parse_plugin_url(url)
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_CATALOG_BYTES:
        raise PluginError("plugin_catalog_size_invalid")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                           parse_constant=_reject_number, parse_int=_reject_number,
                           parse_float=_reject_number)
    except (ValueError, RecursionError):
        raise PluginError("plugin_catalog_json_invalid") from None
    if (not isinstance(value, dict) or set(value) != {"format", "releases"}
            or value["format"] != CATALOG_FORMAT or not isinstance(value["releases"], list)
            or len(value["releases"]) > MAX_RELEASES):
        raise PluginError("plugin_catalog_schema_invalid")
    releases, seen = [], set()
    for row in value["releases"]:
        if not isinstance(row, dict) or row.keys() != _RELEASE_FIELDS:
            raise PluginError("plugin_catalog_schema_invalid")
        key = (identity(row["package_id"]), plugin_version(row["version"]))
        if key in seen:
            raise PluginError("plugin_catalog_duplicate_release")
        digest(row["archive_sha256"])
        archive_url = parse_plugin_url(row["archive_url"])
        if archive_url.origin != catalog_url.origin or archive_url == catalog_url:
            raise PluginError("plugin_catalog_origin_mismatch")
        releases.append(PluginRelease(**row, catalog_url=url))
        seen.add(key)
    return PluginCatalog(url, hashlib.sha256(raw).hexdigest(), tuple(releases))


async def _download(url, *, media_types, limit, guard, timeout, resolver, connector):
    if (not callable(guard) or type(timeout) not in {int, float} or not 0.05 <= timeout <= 20
            or (resolver is not None and not callable(resolver))
            or (connector is not None and not callable(connector))):
        raise PluginError("plugin_download_configuration_invalid")
    resolver = resolve_public if resolver is None else resolver
    connector = connect_pinned if connector is None else connector
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    deadline = loop.time() + timeout

    def check_current():
        guard()
        if loop.time() >= deadline:
            raise TimeoutError
        if task is not None and task.cancelling():
            raise asyncio.CancelledError

    writer = None
    try:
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
                    f"User-Agent: Jarvis/0.1\r\nAccept: {', '.join(media_types)}\r\n"
                    "Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
                ).encode("ascii")
                check_current()
                writer.write(request)
                await writer.drain()
                status, fields = await _headers(reader)
                check_current()
                if 300 <= status < 400:
                    raise PluginError("plugin_download_redirect_blocked")
                if status == 206 or "content-range" in fields:
                    raise PluginError("plugin_download_partial_response")
                if status != 200:
                    raise PluginError("plugin_download_http_status")
                media_type = fields.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type not in media_types:
                    raise PluginError("plugin_download_content_type_unsupported")
                if fields.get("content-encoding", "identity").lower() != "identity":
                    raise PluginError("plugin_download_content_encoding_unsupported")
                raw = await _body(reader, fields, limit)
                check_current()
            finally:
                if writer is not None:
                    writer.close()
                    try:
                        await asyncio.wait_for(writer.wait_closed(), 0.5)
                    except (OSError, TimeoutError):
                        pass
        check_current()
    except TimeoutError:
        raise PluginError("plugin_download_deadline") from None
    except WebError as error:
        raise PluginError(error.code) from None
    except OSError:
        raise PluginError("plugin_download_unavailable") from None
    return raw


async def fetch_declarative_json(url, *, limit, guard, timeout=20, resolver=None, connector=None):
    """Shared credential-free transport for bounded, inert JSON documents."""
    if type(limit) is not int or not 1 <= limit <= MAX_CATALOG_BYTES:
        raise PluginError("plugin_download_configuration_invalid")
    return await _download(parse_plugin_url(url), media_types=("application/json",),
                           limit=limit, guard=guard, timeout=timeout,
                           resolver=resolver, connector=connector)


async def fetch_plugin_catalog(url, *, guard, expected_sha256, timeout=20, resolver=None,
                               connector=None):
    digest(expected_sha256)
    raw = await fetch_declarative_json(url, limit=MAX_CATALOG_BYTES, guard=guard,
                                       timeout=timeout, resolver=resolver, connector=connector)
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise PluginError("plugin_remote_catalog_changed")
    catalog = parse_plugin_catalog(raw, url)
    guard()
    return catalog


async def download_plugin_archive(release, *, guard, timeout=20, resolver=None, connector=None):
    if type(release) is not PluginRelease:
        raise PluginError("plugin_catalog_release_invalid")
    identity(release.package_id)
    plugin_version(release.version)
    digest(release.archive_sha256)
    parsed = parse_plugin_url(release.archive_url)
    catalog_url = parse_plugin_url(release.catalog_url)
    if parsed.origin != catalog_url.origin or parsed == catalog_url:
        raise PluginError("plugin_catalog_origin_mismatch")
    raw = await _download(parsed, media_types=_ARCHIVE_TYPES, limit=MAX_ARCHIVE_BYTES, guard=guard,
                          timeout=timeout, resolver=resolver, connector=connector)
    if not raw or hashlib.sha256(raw).hexdigest() != release.archive_sha256:
        raise PluginError("plugin_archive_digest_mismatch")
    guard()
    return raw
