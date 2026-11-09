"""Signed local tool admission with synthetic Telegram routes and transport."""

import json
import re
from dataclasses import replace

import pytest
from test_product_service import new_session, pending_approval, settle
from test_service_media import admit, imported
from test_service_telegram import event, fresh_update, ready
from test_service_telegram import telegram_service as telegram_service
from test_service_telegram_extended import group_begin, group_confirm, group_state
from test_telegram import BOT, CHAT, TOKEN
from test_telegram_extended import GROUP

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.telegram import TelegramHTTPTransport
from jarvis_core.telegram_files import TelegramDocumentTransport
from jarvis_core.telegram_message_tools import HISTORY, MESSAGE, TARGETS

TOPIC = 9
OUTBOUND_TOPIC = 13


def _ack_as_bot(response, **fields):
    envelope = json.loads(response.body)
    result = envelope.get("result")
    if isinstance(result, dict):
        result.update({"from": {"id": BOT, "is_bot": True}, **fields})
    return replace(response, body=json.dumps(envelope).encode())


class _TextAckTransport(TelegramHTTPTransport):
    async def __call__(self, method, api_method, parameters, token, timeout, before_dispatch):
        response = await super().__call__(
            method, api_method, parameters, token, timeout, before_dispatch,
        )
        if api_method == "sendMessage":
            response = _ack_as_bot(response, text=parameters["text"])
        return response


class _DocumentAckTransport(TelegramDocumentTransport):
    async def __call__(self, *arguments):
        return _ack_as_bot(await super().__call__(*arguments))


async def _activate(owner, bot, *, attachments=False):
    await owner.call("telegram.connect", {"token": TOKEN})
    await owner.call("telegram.routes.create", {"chat_id": CHAT, "agent_id": "jarvis"})
    await owner.call("telegram.routes.create", {
        "chat_id": GROUP, "agent_id": "jarvis", "chat_type": "supergroup",
        "allowed_sender_ids": [CHAT], "message_thread_id": TOPIC,
        "outbound_thread_ids": [OUTBOUND_TOPIC], "allow_attachments": attachments,
    })
    review, _, command = await group_begin(owner)
    assert review["outbound_thread_ids"] == [OUTBOUND_TOPIC]
    await bot.updates.put([fresh_update(1, chat=GROUP, chat_type="supergroup", sender=CHAT,
                                        text=command, message_thread_id=TOPIC)])
    snapshot = await group_confirm(owner, await group_state(owner, "claimed"))
    await owner.call("telegram.start", {"configuration_hash": snapshot["configuration_hash"]})


async def _query(owner, peer, ref, request, tool, arguments):
    peer.plans[request] = [(tool, arguments)]
    run = await owner.call("runs.start", {**ref, "message": request})
    assert (await settle(owner, ref, run["run_id"]))["status"] == "completed"
    reply = peer.replies[-1]
    assert reply["success"]
    receipt = json.loads(reply["contentItems"][0]["text"])
    return json.loads(receipt["output"])


async def _targets(owner, peer, ref, request="catalogar destinos"):
    result = await _query(owner, peer, ref, request, TARGETS, {})
    return {row["message_thread_id"]: row["destination_ref"] for row in result["destinations"]}


async def _pending(owner, peer, ref, arguments, *, request="acción exacta"):
    peer.plans[request] = [(MESSAGE, arguments)]
    run = await owner.call("runs.start", {**ref, "message": request})
    card = await pending_approval(owner, ref, run["run_id"])
    assert card["tool_name"] == MESSAGE and card["arguments"] == arguments
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"], "allow": True}
    return run["run_id"], card, decision


def _posts(bot):
    return [row for row in bot.requests if row[0] == "POST"]


async def test_targets_and_history_are_redacted_and_bound_to_exact_route(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    await _activate(owner, bot)
    ref = await new_session(owner)
    first = await _query(owner, peer, ref, "página inicial", TARGETS, {"limit": 1})
    rest = await _query(owner, peer, ref, "página siguiente", TARGETS, {"offset": 1})
    assert first["has_more"] is True and rest["has_more"] is False
    rows = first["destinations"] + rest["destinations"]
    assert len(rows) == 3
    targets = {row["message_thread_id"]: row for row in rows}
    for topic, kind, outbound in ((None, "private", False), (TOPIC, "supergroup", False),
                                  (OUTBOUND_TOPIC, "supergroup", True)):
        row = targets[topic]
        assert row == {"destination_ref": row["destination_ref"], "chat_type": kind,
                       "message_thread_id": topic, "outbound_only": outbound,
                       "attachments": False}
        assert re.fullmatch(r"tgdest_[a-f0-9]{32}", row["destination_ref"])
    assert len({row["destination_ref"] for row in rows}) == 3
    assert await _query(owner, peer, ref, "buscar grupo admitido", TARGETS, {"chat_id": GROUP}) == {
        "destinations": [targets[TOPIC], targets[OUTBOUND_TOPIC]], "has_more": False,
    }
    assert await _query(owner, peer, ref, "buscar grupo desconocido", TARGETS, {
        "chat_id": GROUP - 1,
    }) == {"destinations": [], "has_more": False}
    assert not _posts(bot)

    # An inbound message in the extra topic has no route to the model.
    mention = "@fixture_bot"
    await bot.updates.put([fresh_update(12, chat=GROUP, sender=CHAT, chat_type="supergroup",
                                       text=mention + " no iniciar",
                                       entities=[{"type": "mention", "offset": 0,
                                                  "length": len(mention)}],
                                       message_thread_id=OUTBOUND_TOPIC)])
    assert (await event(owner, 12))["status"] == "ignored"
    marker = "MARCADOR DE HISTORIAL SINTÉTICO"
    await bot.updates.put([fresh_update(13, text=marker)])
    assert (await event(owner, 13))["status"] == "completed"
    channel_tools = {spec["name"] for spec in peer.calls[-1][1]["tool_specs"]}
    assert {MESSAGE, TARGETS, HISTORY}.isdisjoint(channel_tools)
    assert len(_posts(bot)) == 1

    private = targets[None]["destination_ref"]
    observed = await _query(owner, peer, ref, "metadatos privados", HISTORY,
                            {"destination_ref": private})
    assert observed["has_more"] is False
    assert {row["direction"] for row in observed["messages"]} == {"incoming", "outgoing"}
    for row in observed["messages"]:
        assert set(row) == {"message_ref", "direction", "kind", "actions"}
        assert re.fullmatch(r"tgmsg_[a-f0-9]{32}", row["message_ref"])
    assert marker not in json.dumps(observed) and TOKEN not in json.dumps(observed)
    for topic in (TOPIC, OUTBOUND_TOPIC):
        assert await _query(owner, peer, ref, f"metadatos tema {topic}", HISTORY, {
            "destination_ref": targets[topic]["destination_ref"],
        }) == {"messages": [], "has_more": False}

    # Even a well-formed opaque reference does not cross destination boundaries.
    incoming = next(row for row in observed["messages"] if row["direction"] == "incoming")
    run_id, card, decision = await _pending(owner, peer, ref, {
        "action": "reply", "destination_ref": targets[OUTBOUND_TOPIC]["destination_ref"],
        "message_ref": incoming["message_ref"], "text": "No enviar al tema incorrecto",
    })
    assert "telegram_destination" not in card
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {**decision, "destination_digest": "a" * 64})
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert not (await settle(owner, ref, run_id))["action_receipts"]
    assert len(_posts(bot)) == 1


async def test_extra_topic_send_requires_exact_fresh_signed_decision(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    await _activate(owner, bot)
    service._telegram_channel.client._transport = _TextAckTransport(connector=bot.connector)
    identity = ClientIdentity.generate()
    await admit(owner, identity)
    ref = await new_session(owner)
    destination_ref = (await _targets(owner, peer, ref))[OUTBOUND_TOPIC]
    args = {"action": "send", "destination_ref": destination_ref, "text": "Sólo tema trece 🤖"}
    run_id, card, decision = await _pending(owner, peer, ref, args)
    destination = card["telegram_destination"]
    assert destination == {
        "destination_ref": destination_ref, "chat_type": "supergroup", "chat_id": GROUP,
        "message_thread_id": OUTBOUND_TOPIC, "bot_id": BOT, "bot_username": "fixture_bot",
        "route_revision": 1, "action": "send", "message_id": None, "attachment": None,
        "digest": destination["digest"],
    }
    proof = {"destination_digest": destination["digest"]}
    for extra in ({}, {"destination_digest": "0" * 64},
                  {**proof, "remember": "session"}, {**proof, "remember": "always"}):
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {**decision, **extra})

    other = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    await other.connect()
    try:
        with pytest.raises(RpcError, match="destino de Telegram cambió"):
            await other.call("approvals.decide", {**decision, **proof})
    finally:
        await other.aclose()
    assert not _posts(bot)
    assert (await owner.call("approvals.decide", {**decision, **proof}))["accepted"]
    receipt, = (await settle(owner, ref, run_id))["action_receipts"]
    assert receipt["succeeded"] and not receipt["verified"]
    output = json.loads(receipt["output"])
    assert output == {"action": "send", "destination_ref": destination_ref,
                      "delivery": "telegram_api_ack", "independently_verified": False,
                      "message_ref": output["message_ref"]}
    assert _posts(bot) == [("POST", "sendMessage", {
        "chat_id": GROUP, "message_thread_id": OUTBOUND_TOPIC, "text": args["text"],
        "link_preview_options": {"is_disabled": True}, "allow_paid_broadcast": False,
    })]
    observed = await _query(owner, peer, ref, "consultar acuse", HISTORY,
                            {"destination_ref": destination_ref})
    assert observed["messages"][0]["message_ref"] == output["message_ref"]
    assert set(observed["messages"][0]["actions"]) == {
        "reply", "pin", "unpin", "delete", "edit", "react",
    }

    retry_id, retry, deny = await _pending(owner, peer, ref, args, request="decisión independiente")
    assert retry["approval_id"] != card["approval_id"]
    assert retry["telegram_destination"]["digest"] != destination["digest"]
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {**deny, **proof})
    assert (await owner.call("approvals.decide", {**deny, "allow": False}))["accepted"]
    rejected = await settle(owner, ref, retry_id)
    assert rejected["error"] == "approval_denied" and rejected["outcome"] == "known"
    assert not rejected["action_receipts"] and len(_posts(bot)) == 1


async def test_stop_invalidates_pending_proof_and_rotates_references(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    previous = (await _targets(owner, peer, ref))[None]
    run_id, card, decision = await _pending(owner, peer, ref, {
        "action": "send", "destination_ref": previous, "text": "Destino antiguo",
    })
    assert not (await owner.call("telegram.stop"))["running"]
    assert "telegram_destination" not in await pending_approval(owner, ref, run_id)
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {
            **decision, "destination_digest": card["telegram_destination"]["digest"],
        })
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(owner, ref, run_id))["error"] == "approval_denied"
    status = await owner.call("telegram.status")
    await owner.call("telegram.start", {"configuration_hash": status["configuration_hash"]})
    assert (await _targets(owner, peer, ref, "destinos tras reiniciar"))[None] != previous
    assert not _posts(bot)


@pytest.mark.parametrize("change", [None, "revoked_before_decision", "renamed_after_decision"])
async def test_document_proof_binds_session_bytes_and_exact_topic(
    telegram_service, monkeypatch, change,
):
    service, owner, peer, bot, _ = telegram_service
    await _activate(owner, bot, attachments=True)
    service._telegram_channel.client._document_transport = _DocumentAckTransport(
        connector=bot.connector,
    )
    ref = await new_session(owner)
    payload = b"DOCUMENTO SINTETICO PARA TEMA EXACTO"
    document = await imported(owner, ref, payload=payload, name="archivo.txt")
    identity = {"attachment_id": document["attachment_id"], "sha256": document["sha256"]}
    reference = (await _targets(owner, peer, ref))[OUTBOUND_TOPIC]
    arguments = {"action": "send_attachment", "destination_ref": reference,
                 **identity, "caption": "Pie aprobado"}
    run_id, card, decision = await _pending(owner, peer, ref, arguments)
    target = card["telegram_destination"]
    assert target["chat_id"] == GROUP and target["message_thread_id"] == OUTBOUND_TOPIC
    assert target["attachment"] == {**identity, "name": "archivo.txt",
                                    "bytes": len(payload), "mime": "text/plain"}
    proof = {"destination_digest": target["digest"]}
    store = service._media_store()
    original_list, original_read = store.list, store.read
    if change == "revoked_before_decision":
        # Owner UI forbids revocation during the run. Simulate an independent
        # change to the observed store before deciding the still-visible card.
        def revoked(*args, **kwargs):
            return [replace(row, revoked=True) for row in original_list(*args, **kwargs)]

        monkeypatch.setattr(store, "list", revoked)
        assert "telegram_destination" not in await pending_approval(owner, ref, run_id)
        with pytest.raises(RpcError, match="destino de Telegram cambió"):
            await owner.call("approvals.decide", {**decision, **proof})
        assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
        assert not (await settle(owner, ref, run_id))["action_receipts"]
        assert not _posts(bot)
        return

    if change == "renamed_after_decision":
        original_decide = service.authority.decide

        def renamed(*args, **kwargs):
            return [replace(row, name="otro.txt") for row in original_list(*args, **kwargs)]

        def read_renamed(*args, **kwargs):
            source = original_read(*args, **kwargs)
            return replace(source, manifest=replace(source.manifest, name="otro.txt"))

        def approve_then_replace(*args, **kwargs):
            accepted = original_decide(*args, **kwargs)
            # The reviewed digest is issued synchronously. Change metadata
            # before the now-runnable waiter can begin the authorized action.
            assert accepted and kwargs["review_digest"] == proof["destination_digest"]
            monkeypatch.setattr(store, "list", renamed)
            monkeypatch.setattr(store, "read", read_renamed)
            return accepted

        monkeypatch.setattr(service.authority, "decide", approve_then_replace)

    assert (await owner.call("approvals.decide", {**decision, **proof}))["accepted"]
    receipt, = (await settle(owner, ref, run_id))["action_receipts"]
    if change == "renamed_after_decision":
        assert not receipt["succeeded"] and receipt["effect_status"] == "known"
        assert receipt["error"] == "telegram_message_review_changed"
        assert not _posts(bot)
        return
    assert receipt["succeeded"] and not receipt["verified"]
    upload, = bot.uploads
    assert (upload["name"], upload["mime"], upload["data"]) == (
        "archivo.txt", "text/plain", payload,
    )
    assert upload["parameters"] == {
        "chat_id": GROUP, "message_thread_id": OUTBOUND_TOPIC, "caption": "Pie aprobado",
        "allow_paid_broadcast": "false", "disable_content_type_detection": "true",
    }


async def test_wrong_remote_ack_pauses_channel_without_second_effect(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = (await _targets(owner, peer, ref))[None]
    run_id, card, decision = await _pending(owner, peer, ref, {
        "action": "send", "destination_ref": reference, "text": "Intento único",
    })
    bot.mode = "invalid-ack"
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    receipt, = (await settle(owner, ref, run_id))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert not service._telegram_channel.running
    assert len(_posts(bot)) == 1
