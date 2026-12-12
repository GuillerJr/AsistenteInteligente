"""Native JSON imports over the signed socket and a disposable TLS server."""

import asyncio
import base64
import hashlib
import json
from pathlib import Path

import pytest
from test_extension_qualification import change, selected
from test_plugins import package
from test_product_service import initialize
from test_product_service import product_connection as product_connection
from test_profile_themes import DEFINITION, EMPTY, _admit, _approved, _import, _status, new_session
from test_web import certificates as certificates
from test_web import peers as peers
from test_web import response

from jarvis_core import plugin_catalog, theme_imports
from jarvis_core.protocol import LocalRpcClient, RpcError

URL = "https://fixture.example.org/tema.json"
ENTRY = {"id": "papel", "definition": DEFINITION}
RAW = json.dumps(ENTRY, ensure_ascii=False).encode()
REMOTE = {"expected_revision": 0, "url": URL, "mode": "light"}


def local(raw=RAW, mode=None):
    return {"expected_revision": 0, "file_base64": base64.b64encode(raw).decode(), "mode": mode}


async def offer(client, data):
    return (await client.call("themes.import.review", data))["review"]


async def decide(client, ticket, allow=True):
    return await client.call("themes.import.decide", {
        "review_id": ticket["review_id"], "digest": ticket["digest"], "allow": allow,
    })


async def test_native_file_requires_current_owner_and_exact_unconsumed_review(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    reader, _ = await _admit(owner, service, clients, "read")
    other, _ = await _admit(owner, service, clients, "owner")
    first = await offer(owner, local())
    assert first["stage"] == "install" and first["sha256"] == hashlib.sha256(RAW).hexdigest()
    assert first["bytes"] == len(RAW) and first["definition"] == DEFINITION
    for client in (reader, other):
        with pytest.raises(RpcError):
            await offer(client, local())
        with pytest.raises(RpcError):
            await decide(client, first)
    with pytest.raises(RpcError):
        await decide(owner, {**first, "digest": "0" * 64})
    assert await decide(owner, first, False) == {"denied": True}
    with pytest.raises(RpcError):
        await decide(owner, first)
    assert await _status(owner) == EMPTY
    stale = await offer(owner, local())
    await _approved(owner, peer, await new_session(owner), _import("otro"))
    with pytest.raises(RpcError):
        await decide(owner, stale)
    current = await offer(owner, {**local(), "expected_revision": 1})
    assert (await decide(owner, current))["revision"] == 2
    state = await _status(owner)
    assert state["selection"] == EMPTY["selection"] and ENTRY in state["themes"]
    with pytest.raises(RpcError):
        await decide(owner, current)


@pytest.mark.parametrize("data", [
    local(b'{"id":"otra",' + RAW[1:]), local(RAW + b' ' * 16385), local(b'\xff'),
    local(RAW.replace(b"#FFFFFF", b"#171717")), local(mode="night"),
    local(json.dumps({**ENTRY, "script": "ignored"}).encode()),
    {**REMOTE, "url": "https://127.0.0.1/tema.json"}, {**REMOTE, "url": URL + "?token=value"},
    {**REMOTE, **local()}, {**REMOTE, "expected_revision": False},
])
async def test_invalid_source_never_reaches_approval(product_connection, data):
    _, owner, *_ = product_connection
    with pytest.raises(RpcError):
        await offer(owner, data)
    assert await _status(owner) == EMPTY


async def test_remote_theme_requires_distinct_download_and_install(product_connection, peers,
                                                                   monkeypatch):
    _, owner, model, *_ = product_connection
    tls = await peers(response(RAW, headers={"Content-Type": "application/json"}))
    monkeypatch.setattr(plugin_catalog, "resolve_public", tls.resolver)
    monkeypatch.setattr(plugin_catalog, "connect_pinned", tls.connector)
    first = await offer(owner, REMOTE)
    assert first["stage"] == "download" and first["url"] == URL
    assert await decide(owner, first, False) == {"denied": True}
    first = await offer(owner, REMOTE)
    assert not tls.requests
    second = (await decide(owner, first))["review"]
    assert second["stage"] == "install" and second["digest"] != first["digest"]
    assert second["url"] == URL and second["sha256"] == hashlib.sha256(RAW).hexdigest()
    with pytest.raises(RpcError):
        await decide(owner, first)
    assert await _status(owner) == EMPTY
    receipt = await decide(owner, second)
    assert receipt["sha256"] == second["sha256"]
    assert (await _status(owner))["selection"] == {"id": "papel", "mode": "light"}
    assert len(tls.requests) == 1 and not model.calls
    assert b"Cookie:" not in tls.requests[0] and b"Authorization:" not in tls.requests[0]


async def test_late_download_cannot_supplant_new_selection(product_connection, monkeypatch):
    service, owner, _, _, identity, clients = product_connection
    another = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    clients.append(another)
    await another.connect()
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch(*_args, **_kwargs):
        started.set()
        await asyncio.wait_for(release.wait(), 4)
        return RAW

    monkeypatch.setattr(theme_imports, "fetch_declarative_json", fetch)
    ticket = await offer(owner, REMOTE)
    task = asyncio.create_task(decide(owner, ticket))
    await asyncio.wait_for(started.wait(), 4)
    try:
        current = await offer(another, local(mode="dark"))
    finally:
        release.set()
    with pytest.raises(RpcError):
        await task
    assert (await decide(another, current))["selection"]["mode"] == "dark"


async def test_sample_import_and_expiry_leave_no_change(product_connection, monkeypatch):
    _, owner, *_ = product_connection
    example = Path(__file__).resolve().parents[1] / "docs/rebuild/examples/tema-papel.json"
    ticket = await offer(owner, local(example.read_bytes()))
    assert ticket["definition"] == DEFINITION
    class Later:
        @staticmethod
        def monotonic():
            return float("inf")
    monkeypatch.setattr(theme_imports, "time", Later)
    with pytest.raises(RpcError):
        await decide(owner, ticket)
    assert await _status(owner) == EMPTY


async def test_plugin_theme_requires_current_enabled_package_and_separate_consent(
        product_connection, tmp_path):
    service, owner, model, *_ = product_connection
    await initialize(owner)
    path = "themes/papel.json"
    sha = hashlib.sha256(RAW).hexdigest()

    def theme_only(manifest, files):
        files.clear()
        files[path] = RAW
        manifest.update(skills=[], hooks=[], mcp=[], prompts=[], files=[
            {"path": path, "media_type": "application/json", "sha256": sha, "bytes": len(RAW)}])

    def proposal(row, **fields):
        return {"expected_revision": 0, "mode": "dark",
                "plugin": {**selected(row), "path": path, "resource_sha256": sha, **fields}}

    archive = package(tmp_path, mutate=theme_only)
    row = (await change(owner, "install", path=archive))["plugin"]
    with pytest.raises(RpcError):
        await offer(owner, proposal(row))
    row = (await change(owner, "enable", row=row))["plugin"]
    for overrides in ({"path": "widgets/papel.json"}, {"path": "themes/../papel.json"},
                      {"resource_sha256": "a" * 64}, {"expected_revision": row["revision"] - 1}):
        with pytest.raises(RpcError):
            await offer(owner, proposal(row, **overrides))
    first = await offer(owner, proposal(row))
    assert first["plugin"] == proposal(row)["plugin"] and first["sha256"] == sha
    row = (await change(owner, "disable", row=row))["plugin"]
    with pytest.raises(RpcError):
        await decide(owner, first)
    assert await _status(owner) == EMPTY
    row = (await change(owner, "enable", row=row))["plugin"]
    assert await decide(owner, await offer(owner, proposal(row)), False) == {"denied": True}
    assert await _status(owner) == EMPTY
    receipt = await decide(owner, await offer(owner, proposal(row)))
    assert receipt["saved"] and receipt["sha256"] == sha
    await change(owner, "disable", row=row)
    state = await _status(owner)
    assert state["themes"] == [ENTRY] and state["selection"] == {"id": "papel", "mode": "dark"}
    assert not model.calls and await service.mcp.list_status() == ()
