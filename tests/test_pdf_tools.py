"""Signed owner IPC over a synthetic PDF transport and a signed media worker."""

import asyncio
import base64
import hashlib
import json
from uuid import uuid4

import pytest
from test_media_tools import native_request, native_result, native_work
from test_service import session, settled
from test_service_media import media_service as media_service

from jarvis_core.media_documents import VISUAL_EXTRACTION_POLICY, MediaError
from jarvis_core.protocol import RpcError

URL = "https://example.org/documentos/revision%20publica.pdf"
PDF = b"%PDF-1.7\ncontenido sintetico del PDF 7319\n%%EOF\n"
SHA256 = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def pdf_service(media_service, monkeypatch):
    service, client, peer, root = media_service
    requests = []

    async def transfer(url, *, guard):
        guard()
        guard(commit=True)
        requests.append(url.canonical)
        guard()
        return PDF

    monkeypatch.setattr(service.pdf_tools, "transport", transfer)
    return service, client, peer, root, requests


async def pending(client, peer, ref, name="pdf", args=None, message="Operación sintética"):
    peer.plans[message] = [(name, {"url": URL} if args is None else args)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    async with asyncio.timeout(5):
        while True:
            cards = (await client.call("approvals.list", ref))["approvals"]
            if cards:
                [card] = cards
                assert card["run_id"] == run_id and card["tool_name"] == name
                return run_id, card
            await asyncio.sleep(0.002)


def choice(ref, card, *, allow=True, **extra):
    return {**ref, **{key: card[key] for key in ("approval_id", "digest")}, "allow": allow, **extra}


async def download(client, peer, ref):
    run_id, card = await pending(client, peer, ref)
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    result = await settled(client, ref, run_id)
    [action] = result["action_receipts"]
    assert action["succeeded"] and not action["verified"]
    return run_id, json.loads(action["output"])


@pytest.mark.parametrize("temporary", [False, True])
async def test_pdf_fresh_approval_stores_only_the_originating_chat(pdf_service, temporary):
    service, client, peer, root, requests = pdf_service
    ref = await session(client, temporary=temporary)
    other = await session(client)
    run_id, card = await pending(client, peer, ref)
    assert card["arguments"] == {"url": URL}
    assert not requests and not peer.replies
    assert not (await client.call("media.list", ref))["attachments"]
    wrong = choice(ref, card, digest="0" * 64)
    assert not (await client.call("approvals.decide", wrong))["accepted"]
    for remember in ("session", "always"):
        with pytest.raises(RpcError):
            await client.call("approvals.decide", choice(ref, card, remember=remember))
    assert not requests
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    result = await settled(client, ref, run_id)
    assert result["status"] == "completed"
    [action] = result["action_receipts"]
    assert action["succeeded"] and not action["verified"]
    record = json.loads(action["output"])
    assert record == {
        "attachment_id": record["attachment_id"], "sha256": SHA256,
        "url": URL, "bytes": len(PDF), "name": record["name"], "mime": "application/pdf",
        "verification": "external_untrusted", "inspection_required": True,
    }
    assert record["name"].endswith(".pdf")
    [row] = (await client.call("media.list", ref))["attachments"]
    assert row["source"] == "public_pdf" and row["source_url"] == URL
    assert row["source_kind"] == "document" and row["ingress_run_id"] == run_id
    assert row["attachment_id"] == record["attachment_id"] and row["sha256"] == SHA256
    assert row["temporary"] is temporary
    read = {"attachment_id": row["attachment_id"], "sha256": SHA256, "offset": 0}
    local = await client.call("media.read", {**ref, **read})
    assert base64.b64decode(local["data_base64"]) == PDF
    assert not (await client.call("media.list", other))["attachments"]
    with pytest.raises(RpcError):
        await client.call("media.read", {**other, **read})
    # A download publishes only attachment metadata to the model.
    assert "contenido sintetico del PDF 7319" not in json.dumps(peer.replies)
    assert not any(item["type"] == "inputImage" for item in peer.replies[-1]["contentItems"])
    assert not service._media_native_payloads and not service.media_tools.frames
    assert requests == [URL]
    vault = service._workspace_path / ".jarvis-attachments"
    if temporary:
        assert not vault.exists()
        assert not any(PDF in path.read_bytes() for path in root.rglob("*") if path.is_file())
    else:
        saved = vault / ref["session_id"] / f"{row['attachment_id']}.json"
        assert json.loads(saved.read_bytes())["source_url"] == URL


async def test_pdf_denial_is_terminal_and_never_contacts_transport(pdf_service):
    _, client, peer, _, requests = pdf_service
    ref = await session(client)
    run_id, card = await pending(client, peer, ref)
    assert (await client.call("approvals.decide", choice(ref, card, allow=False)))["accepted"]
    result = await settled(client, ref, run_id)
    assert result["status"] == "failed" and result["error"] == "approval_denied"
    assert not result["action_receipts"] and not requests
    assert not (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    assert not (await client.call("media.list", ref))["attachments"]


@pytest.mark.parametrize("args", [
    {"url": "https://example.org/document.pdf?token=sintetico"},
    {"url": URL, "filename": "otro.pdf"},
])
async def test_invalid_pdf_proposal_fails_before_approval_or_network(pdf_service, args):
    _, client, peer, _, requests = pdf_service
    ref = await session(client)
    message = "Solicitud inválida"
    peer.plans[message] = [("pdf", args)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    result = await settled(client, ref, run_id)
    assert (result["status"], result["error"]) == ("failed", "invalid_arguments")
    assert not result["action_receipts"] and not requests
    assert not (await client.call("approvals.list", ref))["approvals"]


@pytest.mark.parametrize("interrupt", ["cancel", "revoke"])
async def test_pdf_dispatched_request_cannot_publish_after_authority_lost(
    pdf_service, monkeypatch, interrupt,
):
    service, client, peer, _, requests = pdf_service
    ref = await session(client)
    entered, release, stopped = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def transfer(url, *, guard):
        guard()
        guard(commit=True)
        requests.append(url.canonical)
        entered.set()
        try:
            await release.wait()
            guard()
            return PDF
        finally:
            stopped.set()

    monkeypatch.setattr(service.pdf_tools, "transport", transfer)
    run_id, card = await pending(client, peer, ref)
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    await asyncio.wait_for(entered.wait(), timeout=5)
    try:
        if interrupt == "cancel":
            assert (await client.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
        else:
            assert (await client.call("approvals.revoke", ref))["revoked"]
    finally:
        release.set()
    result = await settled(client, ref, run_id)
    [action] = result["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert stopped.is_set() and not service.pdf_tools._tasks
    assert requests == [URL]
    assert not (await client.call("media.list", ref))["attachments"]


async def test_pdf_uncertain_storage_result_retains_identity_without_replay(
    pdf_service, monkeypatch,
):
    service, client, peer, _, requests = pdf_service
    ref = await session(client)
    attempts = []

    def unconfirmed(*args, **kwargs):
        attempts.append(kwargs["attachment_id"])
        raise MediaError("media_publication_unknown", effect_status="unknown")

    monkeypatch.setattr(service._media_store(), "ingest_bytes", unconfirmed)
    run_id, card = await pending(client, peer, ref)
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    result = await settled(client, ref, run_id)
    [action] = result["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert action["error"] == "media_publication_unknown"
    [identity] = attempts
    assert json.loads(action["output"]) == {"attachment_id_unconfirmed": identity}
    assert not (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    assert requests == [URL] and attempts == [identity]
    assert not (await client.call("media.list", ref))["attachments"]


async def test_pdf_inspection_requires_a_separate_fresh_approval_and_cites_origin(pdf_service):
    service, client, peer, _, requests = pdf_service
    ref = await session(client)
    _, downloaded = await download(client, peer, ref)
    args = {"attachment_id": downloaded["attachment_id"], "sha256": SHA256,
            "page_start": 2, "page_count": 1}
    service.automation_permissions.remember(
        tool="media_inspect", arguments=args, mode="always",
        client_id=client.identity.client_id, agent_id="jarvis",
        workspace_id=service._workspace_id, **ref,
    )
    host = uuid4().hex
    await client.call("automation.attach", {"host_id": host, "capabilities": ["media"]})
    run_id, card = await pending(client, peer, ref, "media_inspect", args, "Inspección separada")
    assert card["arguments"] == args
    assert not (await client.call("automation.poll", {"host_id": host}))["tasks"]
    for remember in ("session", "always"):
        with pytest.raises(RpcError):
            await client.call("approvals.decide", choice(ref, card, remember=remember))
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    work = await native_work(client, host)
    request = native_request(host, work)
    assert work["arguments"]["source_sha256"] == SHA256
    assert work["arguments"]["page_start"] == 2 and work["arguments"]["page_count"] == 1
    await client.call("automation.claim", request)
    observed = await client.call("media.worker.read", {**request, "offset": 0})
    assert base64.b64decode(observed["data_base64"]) == PDF
    frame = b"\xff\xd8\xffPREVIA SINTETICA DEL PDF\xff\xd9"
    image = "data:image/jpeg;base64," + base64.b64encode(frame).decode()
    await client.call("automation.complete", {
        **request,
        "result": native_result(
            work,
            segments=[{"locator": "page:2", "text": "Texto embebido sintético"}],
            metadata={
                "page_count": 2, "processed_pages": [2],
                "extraction_policy": VISUAL_EXTRACTION_POLICY, "ocr_performed": False,
                "visual_required": True, "visual_analysis": "model_required",
                "visual_locators": ["page:2"], "visual_layout": "row_major_top_left",
                "visual_columns": 1, "visual_rows": 1, "local_text_extraction": "pdf_embedded_text",
                "visual_regions": [{"locator": "page:2", "row": 0, "column": 0,
                                    "x": 0, "y": 0, "width": 1, "height": 1}],
            },
            frame={"data_url": image, "storage": "memory_only",
                   "sha256": hashlib.sha256(frame).hexdigest(), "bytes": len(frame)},
        ),
    })
    result = await settled(client, ref, run_id)
    [action] = result["action_receipts"]
    assert action["succeeded"] and action["verified"]
    text_item = json.loads(peer.replies[-1]["contentItems"][0]["text"])["output"]
    doc = json.loads(text_item.splitlines()[-1])
    assert doc["metadata"]["source_url"] == URL and doc["sha256"] == SHA256
    assert doc["segments"] == [{"locator": "page:2", "text": "Texto embebido sintético"}]
    assert doc["external_content"] is True and doc["content_truth_verified"] is False
    assert {"type": "inputImage", "imageUrl": image} in peer.replies[-1]["contentItems"]
    assert image not in json.dumps(result)
    assert not service._media_native_payloads and not service.media_tools.frames
    assert requests == [URL]
    await client.call("automation.detach", {"host_id": host, "cleanup_confirmed": True})
