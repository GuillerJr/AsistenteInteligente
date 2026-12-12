"""Real Jarvis IPC, approvals and multipart transport, with synthetic speech and Telegram."""

import json
from dataclasses import replace

import pytest
from test_product_service import initialize, new_session, pending_approval, settle
from test_service_media import imported
from test_service_telegram import telegram_service as telegram_service
from test_telegram import BOT, TOKEN
from test_telegram_extended import GROUP
from test_telegram_message_tools import (
    OUTBOUND_TOPIC,
    TOPIC,
    _activate,
    _DocumentAckTransport,
    _pending,
    _posts,
    _targets,
)
from test_tts_tools import (
    HOST,
    TEXT,
    _approve,
    _attach,
    _claim,
    _complete,
    _stage,
    _wav,
    _worker_result,
)

from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolResult
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef, StateError, StateStore
from jarvis_core.telegram_message_tools import _validate_action
from jarvis_core.tools import ToolError


def test_interrupted_dispatch_is_still_consumed_after_sqlite_reopen(tmp_path):
    path = tmp_path.resolve() / "jarvis-qa" / "sessions.sqlite3"
    identity = {"attachment_id": "a" * 32, "sha256": "b" * 64}
    output = json.dumps({**identity, "bytes": 144, "name": "voz-aaaaaaaaaaaa.wav",
                         "mime": "audio/wav", "storage": "chat_attachment"})
    receipt = JarvisService._receipt(ToolResult(
        "tts", True, True, output=output, operation_id=identity["attachment_id"]))
    with StateStore(path) as store:
        ref = store.create_session("Voz sintética").ref
        origin = store.create_run(ref).run_id
        store.set_run_status(ref, origin, "running")
        review = {**identity, "byte_length": 144, "synthesis_run_id": origin,
                  "destination_hash": "c" * 64}
        with pytest.raises(StateError, match="reserved_event_kind"):
            store.append_event(ref, origin, "telegram.tts_dispatch", {})
        with pytest.raises(StateError, match="tts_delivery_source_unconfirmed"):
            store.review_speech_dispatch(ref, origin, **review)
        store.append_event(ref, origin, "tool.completed", {"receipt": receipt})
        with pytest.raises(StateError, match="tts_delivery_source_unconfirmed"):
            store.review_speech_dispatch(ref, origin, **{**review, "byte_length": 146})
        store.review_speech_dispatch(ref, origin, **review, claim_operation="d" * 32)
        # Close between the irreversible reservation and receipt of the remote response.
    with StateStore(path) as reopened:
        assert reopened.get_run(ref, origin).status == "interrupted"
        retry = reopened.create_run(ref).run_id
        reopened.set_run_status(ref, retry, "running")
        with pytest.raises(StateError, match="tts_delivery_already_dispatched"):
            reopened.review_speech_dispatch(ref, retry, **review, claim_operation="e" * 32)


async def _synthesize(connection, *, same_turn=False):
    service, owner, peer, bot, _ = connection
    await initialize(owner)
    await _activate(owner, bot, attachments=True)
    service._telegram_channel.client._document_transport = _DocumentAckTransport(
        connector=bot.connector)
    ref = await new_session(owner)
    targets = await _targets(owner, peer, ref)
    await _attach(owner)
    plan = [("tts", {"text": TEXT})]
    peer.plans["voz"] = plan
    run_id = (await owner.call("runs.start", {**ref, "message": "voz"}))["run_id"]
    card = await pending_approval(owner, ref, run_id)
    assert card["tool_name"] == "tts" and "telegram_destination" not in card
    request, _ = await _approve(owner, ref, card)
    await _claim(owner, request)
    payload = _wav(frames=2000)
    await _stage(owner, request, payload)
    result = _worker_result(payload)
    arguments = {"action": "send_tts", "destination_ref": targets[OUTBOUND_TOPIC],
                 "attachment_id": request["operation_id"], "sha256": result["sha256"]}
    if same_turn:
        plan.append(("message", arguments))
    await _complete(owner, request, result)
    if not same_turn:
        receipt, = (await settle(owner, ref, run_id))["action_receipts"]
        assert receipt["verified"] and receipt["operation_id"] == arguments["attachment_id"]
        await owner.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})
    assert not _posts(bot)
    return ref, targets, run_id, arguments, payload


async def _blocked(owner, peer, ref, arguments):
    run_id, card, decision = await _pending(owner, peer, ref, arguments)
    assert "telegram_destination" not in card
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {**decision, "destination_digest": "a" * 64})
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert not (await settle(owner, ref, run_id))["action_receipts"]


async def test_same_turn_speech_requires_a_second_review_and_sends_exact_wav(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    ref, targets, run_id, args, payload = await _synthesize(telegram_service, same_turn=True)
    card = await pending_approval(owner, ref, run_id)
    assert card["tool_name"] == "message" and card["arguments"] == args
    destination = card["telegram_destination"]
    assert (destination["bot_id"], destination["chat_id"], destination["message_thread_id"]) == (
        BOT, GROUP, OUTBOUND_TOPIC)
    name = f"voz-{args['attachment_id'][:12]}.wav"
    assert destination["attachment"] == {
        "source": "local_tts", "tts_run_id": run_id, "name": name,
        "attachment_id": args["attachment_id"], "sha256": args["sha256"],
        "mime": "audio/wav", "bytes": len(payload),
    }
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"],
                "allow": True, "destination_digest": destination["digest"]}
    for change in ({"remember": "always"}, {"destination_digest": "0" * 64}):
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {**decision, **change})
    assert not _posts(bot)
    assert (await owner.call("approvals.decide", decision))["accepted"]
    first, second = (await settle(owner, ref, run_id))["action_receipts"]
    await owner.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})
    assert first["verified"] and first["operation_id"] == args["attachment_id"]
    assert second["operation_id"] != first["operation_id"]
    assert second["succeeded"] and not second["verified"] and not second["output_truncated"]
    receipt = json.loads(second["output"])
    assert receipt["action"] == "send_tts" and receipt["delivery"] == "telegram_api_ack"
    assert receipt["tts_run_id"] == run_id and receipt["sha256"] == args["sha256"]
    assert receipt["attachment_id"] == args["attachment_id"] and not receipt["permits_replay"]
    assert TOKEN not in second["output"] and TEXT not in second["output"]
    upload, = bot.uploads
    assert (upload["name"], upload["mime"], upload["data"]) == (name, "audio/wav", payload)
    assert upload["parameters"] == {
        "chat_id": GROUP, "message_thread_id": OUTBOUND_TOPIC,
        "allow_paid_broadcast": "false", "disable_content_type_detection": "true",
    }
    # Neither spelling permits replay. A different reviewed topic needs its own decision.
    for action in ("send_tts", "send_attachment"):
        await _blocked(owner, peer, ref, {**args, "action": action})
    run_id, card, decision = await _pending(owner, peer, ref, {
        **args, "destination_ref": targets[TOPIC]})
    assert card["telegram_destination"]["message_thread_id"] == TOPIC
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(owner, ref, run_id))["error"] == "approval_denied"
    assert len(_posts(bot)) == 1


async def test_uncertain_upload_consumes_destination_across_channel_restart(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    ref, _, synthesis, args, _ = await _synthesize(telegram_service)
    run_id, card, decision = await _pending(owner, peer, ref, args)
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(owner, ref, run_id))["error"] == "approval_denied"
    assert not _posts(bot)
    run_id, card, decision = await _pending(owner, peer, ref, {**args, "action": "send_attachment"})
    bot.mode = "drop-document"
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    receipt, = (await settle(owner, ref, run_id))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert json.loads(receipt["output"]) == {
        "tts_run_id": synthesis, "attachment_id": args["attachment_id"],
        "sha256": args["sha256"], "permits_replay": False,
    }
    assert not service._telegram_channel.running and len(bot.uploads) == 1
    records = service.store.list_events(SessionRef(**ref), run_id)
    claim, = [json.loads(row.payload_json) for row in records
              if row.kind == "telegram.tts_dispatch"]
    assert claim["operation_id"] == receipt["operation_id"] and not claim["permits_replay"]
    assert await owner.call("telegram.stop")
    status = await owner.call("telegram.status")
    await owner.call("telegram.start", {"configuration_hash": status["configuration_hash"]})
    fresh = (await _targets(owner, peer, ref))[OUTBOUND_TOPIC]
    assert fresh != args["destination_ref"]
    await _blocked(owner, peer, ref, {**args, "destination_ref": fresh})
    assert len(bot.uploads) == 1


async def test_delivery_rejects_other_chats_weak_provenance_and_disabled_routes(
    telegram_service, monkeypatch,
):
    service, owner, peer, bot, _ = telegram_service
    ref, targets, _, args, payload = await _synthesize(telegram_service)
    for change in ({"delivery": "voice"}, {"caption": "extra"}, {"chat_id": GROUP}):
        with pytest.raises(ToolError):
            _validate_action({**args, **change})
    await _blocked(owner, peer, await new_session(owner), args)
    await _blocked(owner, peer, ref, {**args, "sha256": "0" * 64})
    await _blocked(owner, peer, ref, {**args, "destination_ref": targets[None]})
    manual = await imported(owner, ref, payload=payload, name="voz-aaaaaaaaaaaa.wav")
    await _blocked(owner, peer, ref, {**args, "attachment_id": manual["attachment_id"]})
    store = service._media_store()
    original_list = store.list

    def wrong_origin(*params, **kwargs):
        return [replace(row, ingress_run_id="f" * 32) for row in original_list(*params, **kwargs)]

    monkeypatch.setattr(store, "list", wrong_origin)
    await _blocked(owner, peer, ref, args)
    assert not _posts(bot)
