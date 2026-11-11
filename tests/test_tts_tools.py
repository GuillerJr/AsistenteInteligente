"""Signed local TTS handoff with synthetic PCM; no installed voice or account."""

import base64
import hashlib
import json
import struct
from uuid import uuid4

import pytest
from test_media_tools import native_request, native_work
from test_product_service import (
    ProductPeer,
    coordinate,
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_service_media import admit

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.media_attachments import AttachmentStore
from jarvis_core.media_documents import MediaError
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService

HOST = "d" * 32
CHUNK_BYTES = 65_536
TEXT = "Jarvis sintetiza esta frase de prueba."


def _wav(*, frames=40_000, rate=24_000, encoding=1):
    pcm = b"\x11\x01" * frames
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE", b"fmt ", 16, encoding, 1, rate, 2 * rate,
        2, 16, b"data", len(pcm),
    ) + pcm


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _worker_result(payload, **extra):
    return {
        "schema": "jarvis.speech.v1", "succeeded": True, "verified": True,
        "effect_status": "known", "bytes": len(payload), "sha256": _digest(payload),
        **extra,
    }


@pytest.fixture
async def tts_service(product_connection):
    _, client, *_ = product_connection
    await initialize(client)
    await _attach(client)
    try:
        yield product_connection
    finally:
        await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})


async def _attach(client, capabilities=("speech",)):
    response = await client.call("automation.attach", {
        "host_id": HOST, "capabilities": list(capabilities),
    })
    assert response["attached"] and response["host_id"] == HOST


async def _start(client, peer, ref, args):
    identity = uuid4().hex
    message = f"Síntesis sintética {identity}"
    peer.scoped_calls[message] = [("tts", args)]
    params = {**ref, "request_id": identity, "message": message}
    assert (await client.call("runs.start", params))["run_id"] == identity
    return params


async def _pending(client, peer, ref, args=None):
    arguments = {"text": TEXT} if args is None else args
    params = await _start(client, peer, ref, arguments)
    card = await pending_approval(client, ref, params["request_id"])
    assert card["tool_name"] == "tts" and card["arguments"] == arguments
    return params, card


def _choice(ref, card, *, allow=True, **extra):
    return {
        **ref, "approval_id": card["approval_id"], "digest": card["digest"],
        "allow": allow, **extra,
    }


async def _approve(client, ref, card):
    assert (await decide(client, ref, card))["accepted"]
    work = await native_work(client, HOST)
    request = native_request(HOST, work)
    assert work["command"] == "speech.synthesize"
    return request, work


async def _claim(client, request):
    reply = await client.call("automation.claim", request)
    assert reply["claimed"] and reply["digest"] == request["digest"]
    assert reply["operation_id"] == request["operation_id"] and not reply["permits_replay"]


async def _chunk(client, request, offset, payload):
    return await client.call("automation.speech.chunk", {
        **request, "offset": offset, "data_base64": base64.b64encode(payload).decode("ascii"),
    })


async def _stage(client, request, payload):
    for offset in range(0, len(payload), CHUNK_BYTES):
        part = payload[offset:offset + CHUNK_BYTES]
        ack = await _chunk(client, request, offset, part)
        assert ack == {
            "accepted": True, "operation_id": request["operation_id"],
            "next_offset": offset + len(part), "permits_replay": False,
        }


async def _complete(client, request, result):
    ack = await client.call("automation.complete", {**request, "result": result})
    assert ack["accepted"] and ack["operation_id"] == request["operation_id"]
    assert ack["permits_replay"] is False
    return ack


async def _complete_failure(client, request, *, uncertain=False):
    await _complete(client, request, {
        "succeeded": False, "verified": False,
        "effect_status": "unknown" if uncertain else "known",
        "error": "speech_synthesis_failed",
    })


async def _foreign(service, client, clients):
    identity = ClientIdentity.generate()
    await admit(client, identity)
    other = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    clients.append(other)
    await other.connect()
    return identity, other


async def test_tts_publishes_one_verified_audio_attachment_in_the_origin_chat(tts_service):
    service, client, peer, *_ = tts_service
    origin, sibling = await new_session(client), await new_session(client)
    payload = _wav()
    run, card = await _pending(client, peer, origin)
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
    assert not (await client.call("approvals.decide", _choice(sibling, card)))["accepted"]
    for mode in ("session", "always"):
        with pytest.raises(RpcError):
            await client.call("approvals.decide", _choice(origin, card, remember=mode))
    request, work = await _approve(client, origin, card)
    assert work["arguments"] == {
        "operation_id": request["operation_id"], "text": TEXT, "locale": "es-ES",
    }
    await _claim(client, request)
    await _stage(client, request, payload)
    assert not (await client.call("media.list", origin))["attachments"]
    result = _worker_result(payload)
    completed = await _complete(client, request, result)
    settled = await settle(client, origin, run["request_id"])
    [action] = settled["action_receipts"]
    assert settled["status"] == "completed" and action["succeeded"]
    assert action["verified"] and action["effect_status"] == "known"
    assert service.native_broker.work[request["operation_id"]].speech_payload is None
    output = json.loads(action["output"])
    assert output["attachment_id"] == request["operation_id"]
    assert output["sha256"] == _digest(payload) and output["bytes"] == len(payload)
    assert output["name"] == f"voz-{request['operation_id'][:12]}.wav"
    assert output["mime"] == "audio/wav" and output["locale"] == "es-ES"
    assert output["sample_rate"] == 24_000 and output["frames"] == 40_000
    assert output["duration_seconds"] == pytest.approx(40_000 / 24_000, abs=0.001)
    assert output["permits_replay"] is False and "path" not in output
    [row] = (await client.call("media.list", origin))["attachments"]
    assert row["source"] == "local_tts" and row["source_kind"] == "audio"
    assert row["kind"] == "audio" and row["ingress_run_id"] == run["request_id"]
    assert row["attachment_id"] == output["attachment_id"] and row["sha256"] == output["sha256"]
    read = {**origin, "attachment_id": row["attachment_id"], "sha256": row["sha256"], "offset": 0}
    for method in ("media.read", "media.playback.read"):
        observed = await client.call(method, read)
        assert observed["complete"] and base64.b64decode(observed["data_base64"]) == payload
        with pytest.raises(RpcError):
            await client.call(method, {**read, **sibling})
    assert not (await client.call("media.list", sibling))["attachments"]
    [reply] = peer.scoped_outputs[run["message"]]
    model_output = model_tool_output(reply)
    assert model_output["attachment_id"] == row["attachment_id"]
    assert base64.b64encode(payload).decode("ascii") not in json.dumps(reply)
    with pytest.raises(RpcError):
        await client.call("automation.claim", request)
    assert (await _complete(client, request, result)) == completed  # ACK only.
    assert (await client.call("media.list", origin))["attachments"] == [row]


async def test_tts_attachment_and_receipt_remain_readable_without_synthesis_after_reopen(
        product_connection):
    service, client, peer, _, identity, _ = product_connection
    await initialize(client)
    ref = await new_session(client)
    payload = _wav(frames=100_000)
    await _attach(client)
    try:
        run, card = await _pending(client, peer, ref)
        request, _ = await _approve(client, ref, card)
        await _claim(client, request)
        await _stage(client, request, payload)
        await _complete(client, request, _worker_result(payload))
        [receipt] = (await settle(client, ref, run["request_id"]))["action_receipts"]
        [attachment] = (await client.call("media.list", ref))["attachments"]
    finally:
        await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})

    output = json.loads(receipt["output"])
    assert receipt["succeeded"] and receipt["verified"]
    assert output["attachment_id"] == attachment["attachment_id"]
    assert output["sha256"] == attachment["sha256"] == _digest(payload)
    await client.aclose()
    await service.aclose()

    restarted_peer = ProductPeer()
    restarted = JarvisService(service.directory, restarted_peer,
                              bootstrap_public_key=identity.public_key)
    restarted_peer.service = restarted
    try:
        await restarted.start()
        async with LocalRpcClient(
            service.directory, identity=identity, max_frame_bytes=1024 * 1024
        ) as owner:
            await initialize(owner)
            assert not (await owner.call("automation.status", {}))["connected"]
            assert (await owner.call("media.list", ref))["attachments"] == [attachment]
            assert (await settle(owner, ref, run["request_id"]))["action_receipts"] == [receipt]
            for method in ("media.read", "media.playback.read"):
                read = {
                    **ref, "attachment_id": output["attachment_id"], "sha256": output["sha256"],
                }
                prefix = await owner.call(method, {**read, "offset": 0})
                assert not prefix["complete"] and 0 < prefix["next_offset"] < len(payload)
                suffix = await owner.call(method, {**read, "offset": prefix["next_offset"]})
                assert prefix["offset"] == 0 and suffix["offset"] == prefix["next_offset"]
                assert suffix["complete"] and suffix["next_offset"] == len(payload)
                assert prefix["attachment"] == suffix["attachment"] == attachment
                observed = b"".join(base64.b64decode(chunk["data_base64"], validate=True)
                                    for chunk in (prefix, suffix))
                assert observed == payload
                assert _digest(observed) == output["sha256"]
                if method == "media.playback.read":
                    for chunk in (prefix, suffix):
                        assert chunk["payload_mime"] == "audio/wav"
                        assert chunk["payload_sha256"] == output["sha256"]
                        assert chunk["byte_length"] == output["bytes"]
            assert not restarted_peer.calls
    finally:
        await restarted.aclose()


async def test_tts_denial_never_queues_work_or_publishes_audio(tts_service):
    _, client, peer, *_ = tts_service
    ref = await new_session(client)
    run, card = await _pending(client, peer, ref)
    bad = _choice(ref, card, digest="0" * 64 if card["digest"] != "0" * 64 else "1" * 64)
    assert not (await client.call("approvals.decide", bad))["accepted"]
    assert (await client.call("approvals.decide", _choice(ref, card, allow=False)))["accepted"]
    receipt = await settle(client, ref, run["request_id"])
    assert receipt["status"] == "failed" and receipt["error"] == "approval_denied"
    assert not receipt["action_receipts"]
    assert not (await decide(client, ref, card))["accepted"]
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
    assert not (await client.call("media.list", ref))["attachments"]


async def test_tts_worker_checks_claim_identity_order_and_chunk_size(tts_service):
    service, client, peer, _, _, clients = tts_service
    ref = await new_session(client)
    _, other = await _foreign(service, client, clients)
    run, card = await _pending(client, peer, ref, {"text": TEXT, "locale": "en-US"})
    with pytest.raises(RpcError):
        await decide(other, ref, card)
    request, work = await _approve(client, ref, card)
    assert work["arguments"]["locale"] == "en-US"
    payload = _wav()
    with pytest.raises(RpcError):
        await _chunk(client, request, 0, payload[:12])
    with pytest.raises(RpcError):
        await client.call("automation.claim", {**request, "nonce": "0" * 32})
    await _claim(client, request)
    with pytest.raises(RpcError):
        await _chunk(other, request, 0, payload[:12])
    with pytest.raises(RpcError):
        await _chunk(client, {**request, "digest": "0" * 64}, 0, payload[:12])
    with pytest.raises(RpcError):
        await _chunk(client, request, 1, payload[:12])
    with pytest.raises(RpcError):
        await _chunk(client, request, 0, payload[:CHUNK_BYTES + 1])
    with pytest.raises(RpcError):
        await client.call("automation.speech.chunk", {
            **request, "offset": 0, "data_base64": "!!",
        })
    first = payload[:CHUNK_BYTES]
    assert (await _chunk(client, request, 0, first))["next_offset"] == len(first)
    with pytest.raises(RpcError):
        await _chunk(client, request, 0, first)
    assert (await _chunk(client, request, len(first), payload[len(first):]))["next_offset"] == len(
        payload
    )
    await _complete(client, request, _worker_result(payload))
    [action] = (await settle(client, ref, run["request_id"]))["action_receipts"]
    assert action["succeeded"]
    with pytest.raises(RpcError):
        await _chunk(client, request, len(payload), b"\0\0")


@pytest.mark.parametrize("invalid", [
    {"text": ""},
    {"text": " \n\t"},
    {"text": "hola\x00"},
    {"text": "á" * 601},
    {"text": TEXT, "locale": "es-<script>"},
    {"text": TEXT, "locale": 7},
    {"text": TEXT, "path": "/tmp/out.wav"},
])
async def test_tts_invalid_arguments_fail_before_approval(tts_service, invalid):
    _, client, peer, *_ = tts_service
    ref = await new_session(client)
    run = await _start(client, peer, ref, invalid)
    receipt = await settle(client, ref, run["request_id"])
    assert (receipt["status"], receipt["error"]) == ("failed", "invalid_arguments")
    assert not receipt["action_receipts"]
    assert not (await client.call("approvals.list", ref))["approvals"]
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


async def test_tts_is_hidden_without_matching_private_owner_and_speech_host(product_connection):
    service, client, peer, _, _, clients = product_connection
    await initialize(client)
    private = await new_session(client)
    temporary = await new_session(client, temporary=True)
    shared = await new_session(client)
    key, other = await _foreign(service, client, clients)
    await coordinate(client, shared, "session.member", {
        "member_id": key.client_id, "role": "collaborate", "expected_revision": 1,
    })
    original = peer.chat
    offered = {}

    async def observe(message, **options):
        offered[message] = {row["name"] for row in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = observe

    async def unavailable(actor, ref):
        run = await _start(actor, peer, ref, {"text": TEXT})
        receipt = await settle(actor, ref, run["request_id"])
        assert "tts" not in offered[run["message"]]
        assert not receipt["action_receipts"]
        assert not (await actor.call("approvals.list", ref))["approvals"]

    await unavailable(client, private)
    await _attach(client, ("media",))
    await unavailable(client, private)
    await _attach(client)
    await unavailable(client, temporary)
    await unavailable(client, shared)
    await unavailable(other, shared)
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
    await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})
    await _attach(other)
    try:
        await unavailable(client, private)
        assert not (await other.call("automation.poll", {"host_id": HOST}))["tasks"]
    finally:
        await other.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})


@pytest.mark.parametrize("invalid", ["size", "digest", "format", "rate", "duration", "empty"])
async def test_tts_invalid_worker_audio_never_becomes_an_attachment(tts_service, invalid):
    _, client, peer, *_ = tts_service
    ref = await new_session(client)
    run, card = await _pending(client, peer, ref)
    request, _ = await _approve(client, ref, card)
    await _claim(client, request)
    payload = {
        "format": lambda: _wav(encoding=3), "rate": lambda: _wav(rate=48_001),
        "duration": lambda: _wav(rate=8_000, frames=8_000 * 45 + 1),
        "empty": lambda: _wav(frames=0),
    }.get(invalid, _wav)()
    await _stage(client, request, payload)
    result = _worker_result(payload)
    if invalid == "size":
        result["bytes"] += 1
    elif invalid == "digest":
        result["sha256"] = "0" * 64
    try:
        await _complete(client, request, result)
    except RpcError:
        await _complete_failure(client, request)
    receipt = await settle(client, ref, run["request_id"])
    [action] = receipt["action_receipts"]
    assert not action["succeeded"] and not action["verified"]
    assert not (await client.call("media.list", ref))["attachments"]
    with pytest.raises(RpcError):
        await client.call("automation.claim", request)


@pytest.mark.parametrize("interrupt", ["cancel", "revoke"])
async def test_tts_interrupts_staging_and_cannot_publish_partial_audio(tts_service, interrupt):
    service, client, peer, *_ = tts_service
    ref = await new_session(client)
    run, card = await _pending(client, peer, ref)
    request, _ = await _approve(client, ref, card)
    await _claim(client, request)
    payload = _wav()
    first = payload[:CHUNK_BYTES]
    assert (await _chunk(client, request, 0, first))["next_offset"] == len(first)
    if interrupt == "cancel":
        reply = await client.call("runs.cancel", {**ref, "run_id": run["request_id"]})
        assert reply["accepted"]
    else:
        assert (await client.call("approvals.revoke", ref))["revoked"]
    with pytest.raises(RpcError):
        await _chunk(client, request, len(first), payload[len(first):])
    await _complete_failure(client, request, uncertain=True)
    receipt = await settle(client, ref, run["request_id"])
    [action] = receipt["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert service.native_broker.work[request["operation_id"]].speech_payload is None
    assert not (await client.call("media.list", ref))["attachments"]
    with pytest.raises(RpcError):
        await client.call("automation.claim", request)


async def test_tts_unconfirmed_cleanup_blocks_chat_until_worker_detaches(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    await _attach(client)
    try:
        ref = await new_session(client)
        run, card = await _pending(client, peer, ref)
        request, _ = await _approve(client, ref, card)
        await _claim(client, request)
        failure = {
            "succeeded": False, "verified": False, "effect_status": "unknown",
            "error": "speech_cleanup_unconfirmed",
        }
        first = await _complete(client, request, failure)
        receipt = await settle(client, ref, run["request_id"])
        [action] = receipt["action_receipts"]
        assert not action["succeeded"] and action["effect_status"] == "unknown"
        assert (await client.call("automation.status", {}))["unresolved"] == 1
        assert (await _complete(client, request, failure)) == first
        assert (await client.call("automation.status", {}))["unresolved"] == 1

        successor = await _start(client, peer, ref, {"text": "No iniciar antes del cierre"})
        blocked = await settle(client, ref, successor["request_id"])
        assert (blocked["status"], blocked["error"]) == ("failed", "run_preparation_failed")
        assert not any(call["message"] == successor["message"] for call in peer.calls)
        assert not (await client.call("media.list", ref))["attachments"]

        with pytest.raises(RpcError):
            await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": False})
        assert (await client.call("automation.status", {}))["unresolved"] == 1
        await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})
        assert (await client.call("automation.status", {}))["unresolved"] == 0
        await _attach(client)
        assert (await _complete(client, request, failure)) == first
        assert (await client.call("automation.status", {}))["unresolved"] == 0
        with pytest.raises(RpcError):
            await client.call("automation.claim", request)
        assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
        assert not (await client.call("media.list", ref))["attachments"]
        assert (await settle(client, ref, run["request_id"])) == receipt
    finally:
        if (await client.call("automation.status", {}))["connected"]:
            await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})


async def test_tts_lost_storage_ack_records_attachment_identity_and_never_replays(
        tts_service, monkeypatch):
    _, client, peer, *_ = tts_service
    ref = await new_session(client)
    payload = _wav()
    original = AttachmentStore.ingest_bytes
    attempts = []

    def lost_ack(store, *args, **kwargs):
        row = original(store, *args, **kwargs)
        if kwargs.get("source") == "local_tts":
            attempts.append(row.attachment_id)
            raise MediaError(
                "media_publication_unknown", effect_status="unknown",
                attachment_id=row.attachment_id,
            )
        return row

    monkeypatch.setattr(AttachmentStore, "ingest_bytes", lost_ack)
    run, card = await _pending(client, peer, ref)
    request, _ = await _approve(client, ref, card)
    await _claim(client, request)
    await _stage(client, request, payload)
    result = _worker_result(payload)
    await _complete(client, request, result)
    [action] = (await settle(client, ref, run["request_id"]))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert request["operation_id"] in json.loads(action["output"]).values()
    assert not (await decide(client, ref, card))["accepted"]
    await _complete(client, request, result)  # Recovery of an ACK is not another synthesis.
    with pytest.raises(RpcError):
        await client.call("automation.claim", request)
    assert attempts == [request["operation_id"]]
    [row] = (await client.call("media.list", ref))["attachments"]
    assert row["attachment_id"] == request["operation_id"] and row["sha256"] == _digest(payload)
