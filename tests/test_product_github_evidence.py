"""No GitHub accounts or live network. Exercise both sides of the dispatch boundary."""

import asyncio
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from test_media_tools import synthetic_png
from test_product_github_pr import setup

from jarvis_core.product_github_evidence import (
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_RESPONSE,
    UPLOAD_ENDPOINT,
    EvidenceUpload,
)
from jarvis_core.product_projects import ProjectError
from jarvis_core.product_projects_github import GitHubHTTPS, GitHubPublicationsStore, GitHubResponse
from jarvis_core.product_tools import ProductTools
from jarvis_core.tools import ToolError

_PAYLOAD = synthetic_png()
_URL = "https://github.com/user-attachments/assets/12345678-1234-1234-1234-123456789abc"
_RESULT = json.dumps({"url": _URL}).encode()


def upload_args(payload=_PAYLOAD):
    return {"action": "upload_evidence", "evidence_source": "workspace",
            "evidence_path": "pruebas/Foto #1 & 2.png", "byte_length": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}


def fixture(tmp_path):
    api, peer, store, args = setup(tmp_path, "close")
    args.update(upload_args())

    async def invoke(reader=lambda: _PAYLOAD, **kwargs):
        return await api.manage_pull_request(
            args, session_id="chat", run_id="run", authorize=lambda: None,
            evidence_reader=reader, **kwargs,
        )

    return api, peer, store, args, invoke


@pytest.mark.parametrize("field,value", [
    ("evidence_source", "telegram"), ("attachment_id", "a" * 32), ("evidence_path", "../a.png"),
    ("evidence_path", "/a.png"), ("evidence_path", ".jarvis-attachments/a.png"),
    ("evidence_path", "https://host/a.png"), ("evidence_path", ".git/prueba.png"),
    ("evidence_path", "img/\u202ep.png"), ("evidence_path", "falso.zip"),
    ("evidence_path", "x/ /a.png"), ("evidence_path", "a" * 252 + ".png"),
    ("evidence_path", "imagen.png\n"), ("evidence_sha", "d" * 40),
    ("byte_length", 0), ("byte_length", MAX_UPLOAD_BYTES + 1), ("byte_length", True),
    ("sha256", "X" * 64), ("evidence_source", "composer"), ("note", "no se edita"),
])
def test_malformed_upload_is_rejected_before_review(tmp_path, field, value):
    _, _, _, args, _ = fixture(tmp_path)
    spec = ProductTools(None)
    args["connection_id"] = "d" * 32
    spec.validate("github_publish", args)
    with pytest.raises(ToolError):
        spec.validate("github_publish", {**args, field: value})


def test_evidence_and_commit_manifests_cannot_be_mixed():
    tools = ProductTools(None)
    old = {"project_id": "fixture", "paths": ["file.md"]}
    new = {"evidence_path": "img/a.png"}
    for value in (old, new):
        tools.validate("github_publication_files", value)
    for value in ({}, {**old, **new}, {"paths": ["file.md"]}):
        with pytest.raises(ToolError):
            tools.validate("github_publication_files", value)


@pytest.mark.parametrize("change", [
    "type", "bytes", "length", "fork", "sealed", "stale", "account", "repository", "reader",
])
async def test_wrong_source_or_changed_destination_before_effect(tmp_path, change):
    _, peer, store, args, invoke = fixture(tmp_path)

    def read():
        if change == "account":
            args["login"] = "otro"
        if change == "repository":
            peer.repo["id"] += 1
        return b"otro" if change == "bytes" else _PAYLOAD

    if change == "type":
        args["evidence_path"] = "false.MOV"
    elif change == "length":
        args["byte_length"] += 1
    elif change == "fork":
        peer.pull["head"]["repo"]["id"] += 1
    elif change == "sealed":
        peer.pull["state"] = "closed"
    elif change == "stale":
        peer.change_on_second_read = True
    with pytest.raises(ProjectError):
        await invoke(None if change == "reader" else read)
    assert not peer.writes and not store.unconfirmed()


@pytest.mark.parametrize("fault", [
    "timeout", "cancel", "rotate", "redirect", "url", "duplicate", "invalid", "large",
    "unauthorized", "rejection", "extra_query", "invalid_uuid",
])
async def test_ambiguous_upload_survives_reopen_and_blocks_retry(tmp_path, fault):
    api, peer, store, args, invoke = fixture(tmp_path)
    sends = []

    async def upload(path, headers, body, *, before_dispatch):
        before_dispatch()
        sends.append(path)
        assert body == _PAYLOAD
        if fault == "timeout":
            raise TimeoutError
        if fault == "cancel":
            raise asyncio.CancelledError
        if fault == "rotate":
            api.credentials.install("replacement-synthetic")
        status = {"redirect": 302, "unauthorized": 401, "rejection": 403}.get(fault, 200)
        response = {
            "url": _RESULT.replace(b"github.com", b"elsewhere.invalid"),
            "duplicate": b'{"url":"bad",' + _RESULT[1:],
            "invalid": b"not JSON",
            "large": _RESULT + b" " * MAX_UPLOAD_RESPONSE,
            "extra_query": json.dumps({"url": _URL + "?secret=anything"}).encode(),
            "invalid_uuid": json.dumps({"url": _URL[:-1]}).encode(),
        }.get(fault, _RESULT)
        return GitHubResponse(status, response)

    peer.upload_attachment = upload
    result = await invoke()
    assert not result["succeeded"] and result["effect_status"] == "unknown"
    assert result["sha256"] == args["sha256"] and "url" not in result
    assert b"jarvis-synthetic-only" not in store.document.path.read_bytes()
    assert b"anything" not in store.document.path.read_bytes()
    api.publications = GitHubPublicationsStore(store.document.directory)
    assert api.publications.unconfirmed()[0]["operation_id"] == result["operation_id"]
    if fault == "unauthorized":
        assert not api.credentials.status()["configured"]
    api.credentials.install("jarvis-synthetic-only")
    with pytest.raises(ProjectError, match="github_previous_publication_unconfirmed"):
        await invoke()
    assert len(sends) == 1


@pytest.mark.parametrize("interruption", ["replaced", "cancelled", "revoked", "none"])
async def test_real_http_framing_and_last_check_after_tls(tmp_path, monkeypatch, interruption):
    api, peer, store, args, invoke = fixture(tmp_path)
    sent, authority = [], asyncio.Event()
    data = [_PAYLOAD]
    connections = []

    class Writer:
        def write(self, wire):
            assert store.unconfirmed()
            sent.append(wire)

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    async def connect(host, port, **options):
        connections.append(host)
        assert (host, port, options["server_hostname"]) == ("uploads.github.com", 443, host)
        assert options["ssl"].check_hostname
        if interruption == "replaced":
            data[0] = b"alterado"
        if interruption == "cancelled":
            authority.set()
        if interruption == "revoked":
            api.credentials.revoke()
        reader = asyncio.StreamReader()
        reader.feed_data(b"HTTP/1.1 201 Created\r\nContent-Length: "
                         + str(len(_RESULT)).encode() + b"\r\n\r\n" + _RESULT)
        reader.feed_eof()
        return reader, Writer()

    peer.upload_attachment = GitHubHTTPS().upload_attachment
    monkeypatch.setattr(asyncio, "open_connection", connect)
    if interruption != "none":
        with pytest.raises(ProjectError):
            await invoke(lambda: data[0], cancellation=authority)
        assert not sent and not store.unconfirmed() and len(connections) == 1
        return
    result = await invoke(lambda: data[0], cancellation=authority)
    [wire] = sent
    head, body = wire.split(b"\r\n\r\n", 1)
    method, path, version = head.decode("ascii").split("\r\n")[0].split()
    assert method == "POST" and version == "HTTP/1.1"
    assert urlsplit(path).path == UPLOAD_ENDPOINT
    assert parse_qs(urlsplit(path).query) == {
        "name": ["Foto #1 & 2.png"], "repository_id": ["42"], "content_type": ["image/png"],
    }
    assert b"Host: uploads.github.com\r\n" in head
    assert b"Authorization: Bearer jarvis-synthetic-only" in head
    assert b"Content-Type: application/octet-stream" in head
    assert body == _PAYLOAD and len(connections) == 1
    assert result["url"] == _URL and result["status"] == "uploaded"
    assert not result["verified"] and not result["pr_modified"]
    assert result["pr_revision"] == args["expected_pr_revision"]
    assert store.get(result["operation_id"])["receipt"] == result
    assert b"Foto" not in store.document.path.read_bytes()


def test_evidence_allows_the_exact_limit_and_rejects_disguised_text():
    data = _PAYLOAD.ljust(MAX_UPLOAD_BYTES, b"\0")
    prepared = EvidenceUpload.prepare({**upload_args(data), "repository_id": 7}, lambda: data)
    assert prepared.mime == "image/png" and prepared.payload == data
    bad = b"<html>datos ajenos</html>"
    with pytest.raises(ProjectError, match="github_evidence_type_invalid"):
        EvidenceUpload.prepare({**upload_args(bad), "repository_id": 7}, lambda: bad)


async def test_api_vault_reference_cannot_authorize_the_attachment_origin(tmp_path):
    from jarvis_core.product_projects_github import GitHubProjects

    backend, peer, store, args, _ = fixture(tmp_path)
    restricted = GitHubProjects(backend.credentials, store, transport=peer,
                                repository_scope=("jarvis", "prueba"))
    assert backend.attachment_upload_allowed and not restricted.attachment_upload_allowed
    with pytest.raises(ProjectError, match="github_upload_origin_not_authorized"):
        await restricted.attachment_destination("jarvis", "prueba", 7, authorize=lambda: None)
    with pytest.raises(ProjectError, match="github_upload_origin_not_authorized"):
        await restricted.manage_pull_request(
            args, session_id="chat", run_id="run", authorize=lambda: None,
            evidence_reader=lambda: pytest.fail("No leer el archivo con origen no autorizado"),
        )
    assert not peer.reads and not peer.writes and not store.unconfirmed()


async def test_attachment_target_rejects_a_replaced_credential_after_the_first_read(tmp_path):
    backend, peer, store, _, _ = fixture(tmp_path)
    read = peer.request

    async def replace_during_read(*args):
        response = await read(*args)
        backend.credentials.install("new-synthetic-credential")
        return response

    peer.request = replace_during_read
    with pytest.raises(ProjectError, match="github_credential_changed"):
        await backend.attachment_destination("jarvis", "prueba", 7, authorize=lambda: None)
    assert peer.reads == 1 and not peer.writes and not store.unconfirmed()


async def test_mp4_has_a_distinct_media_type_and_keeps_its_exact_bytes(tmp_path):
    _, peer, _, args, invoke = fixture(tmp_path)
    video = b"\0\0\0\x18ftypisom\0\0\0\0isommp42"
    args.update(upload_args(video))
    args["evidence_path"] = "video/Clip.MP4"

    async def upload(path, headers, body, *, before_dispatch):
        before_dispatch()
        assert body == video
        assert parse_qs(urlsplit(path).query)["content_type"] == ["video/mp4"]
        return GitHubResponse(200, _RESULT)

    peer.upload_attachment = upload
    result = await invoke(lambda: video)
    assert result["succeeded"] and result["mime"] == "video/mp4"
