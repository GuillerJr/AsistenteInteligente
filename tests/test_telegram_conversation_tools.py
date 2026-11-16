"""Signed model-tool admission over a synthetic Telegram transport."""

import asyncio
import json
import re
from types import SimpleNamespace

import pytest
from test_product_service import new_session, pending_approval, settle
from test_service_telegram import event, fresh_update, ready
from test_service_telegram import telegram_service as telegram_service
from test_telegram import BOT, CHAT, TOKEN

from jarvis_core import tools
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.telegram import TelegramClient, TelegramHTTPTransport, TelegramRoute
from jarvis_core.telegram_conversation_tools import NAME, SEND_NAME, TURN_NAME


async def _run(client, ref, message):
    run = await client.call("runs.start", {**ref, "message": message})
    return await settle(client, ref, run["run_id"])


def _receipt(reply):
    return json.loads(reply["contentItems"][0]["text"])


async def test_lists_only_active_reviewed_routes_without_sending(telegram_service):
    _, client, peer, bot, _ = telegram_service
    await client.call("product.initialize")
    await client.call("telegram.connect", {"token": TOKEN})
    await client.call("telegram.routes.create", {"chat_id": CHAT, "agent_id": "jarvis"})
    added = await client.call("telegram.routes.create", {"chat_id": CHAT + 1, "agent_id": "jarvis"})
    snapshot = await client.call("telegram.routes.update", {
        "chat_id": CHAT + 1, "expected_revision": 1, "enabled": False,
    })
    await client.call("telegram.start", {"configuration_hash": snapshot["configuration_hash"]})

    ref = await new_session(client)
    peer.plans["rutas"] = [(NAME, {}), (NAME, {"limit": 1})]
    run = await _run(client, ref, "rutas")
    assert run["status"] == "completed"
    assert NAME in {spec["name"] for spec in peer.calls[-1][1]["tool_specs"]}
    assert all(reply["success"] for reply in peer.replies)
    first, second = [_receipt(reply)["output"] for reply in peer.replies]
    assert first == second
    listing = json.loads(first)
    assert listing["has_more"] is False
    assert len(listing["conversations"]) == 1
    row = listing["conversations"][0]
    assert row == {"conversation_ref": row["conversation_ref"], "channel": "telegram",
                   "chat_type": "private", "threaded": False}
    assert re.fullmatch(r"conv_[a-f0-9]{32}", row["conversation_ref"])
    assert all(route["session_id"] not in first for route in added["routes"])
    assert all(request[1] in {"getMe", "getWebhookInfo", "getUpdates"} for request in bot.requests)


async def test_hidden_for_other_owner_temporary_and_revoked_runner(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    conversations = {NAME, SEND_NAME, TURN_NAME}
    await ready(owner)
    key = ClientIdentity.generate()
    review = await owner.call("clients.review", {
        "public_key": key.public_key, "scope": "owner", "expected_revision": 1,
    })
    await owner.call("clients.admit", {field: review[field]
                                       for field in ("review_id", "review_digest")})
    other = LocalRpcClient(service.directory, identity=key, max_frame_bytes=1024 * 1024)
    await other.connect()
    try:
        assert (await _run(other, await new_session(other), "otro"))["status"] == "completed"
        assert conversations.isdisjoint(spec["name"] for spec in peer.calls[-1][1]["tool_specs"])
    finally:
        await other.aclose()
    ref = await new_session(owner, temporary=True)
    assert (await _run(owner, ref, "temporal"))["status"] == "completed"
    assert conversations.isdisjoint(spec["name"] for spec in peer.calls[-1][1]["tool_specs"])

    peer.entered.clear()
    peer.plans["esperar"] = [(NAME, {})]
    ref = await new_session(owner)
    pending = await owner.call("runs.start", {**ref, "message": "esperar"})
    await asyncio.wait_for(peer.entered.wait(), 5)
    assert conversations <= {spec["name"] for spec in peer.calls[-1][1]["tool_specs"]}
    assert (await owner.call("telegram.stop"))["running"] is False
    peer.release.set()
    assert (await settle(owner, ref, pending["run_id"]))["status"] == "completed"
    assert peer.replies[-1]["success"] is False
    assert _receipt(peer.replies[-1])["error"] == "telegram_conversations_unavailable"
    assert all(request[1] in {"getMe", "getWebhookInfo", "getUpdates"} for request in bot.requests)


async def _route_reference(client, peer, ref, message="lista para envío"):
    peer.plans[message] = [(NAME, {})]
    assert (await _run(client, ref, message))["status"] == "completed"
    return json.loads(_receipt(peer.replies[-1])["output"])["conversations"][0]["conversation_ref"]


async def _pending_send(client, peer, ref, reference, message="envío directo"):
    peer.plans[message] = [(SEND_NAME, {"conversation_ref": reference, "text": "Texto exacto 🤖"})]
    run = await client.call("runs.start", {**ref, "message": message})
    card = await pending_approval(client, ref, run["run_id"])
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"], "allow": True}
    return run["run_id"], card, decision


async def test_send_requires_current_review_and_posts_exact_text_without_reply(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_send(owner, peer, ref, reference)
    destination = card["telegram_destination"]
    assert destination == {
        "conversation_ref": reference, "chat_id": CHAT, "chat_type": "private",
        "message_thread_id": None, "bot_id": BOT, "bot_username": "fixture_bot",
        "route_revision": 1, "digest": destination["digest"],
    }
    assert re.fullmatch(r"[a-f0-9]{64}", destination["digest"])
    for extra in ({}, {"destination_digest": "0" * 64},
                  {"destination_digest": destination["digest"], "remember": "session"}):
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {**decision, **extra})
    assert not bot.post_received.is_set()
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": destination["digest"],
    }))["accepted"] is True
    run = await settle(owner, ref, run_id)
    receipt, = run["action_receipts"]
    assert receipt["succeeded"] and not receipt["verified"]
    assert json.loads(receipt["output"]) == {
        "delivery": "telegram_api_ack", "independently_verified": False,
        "conversation_ref": reference, "message_id": 500,
    }
    assert [row for row in bot.requests if row[0] == "POST"] == [
        ("POST", "sendMessage", {
            "chat_id": CHAT, "text": "Texto exacto 🤖",
            "link_preview_options": {"is_disabled": True},
            "allow_paid_broadcast": False,
        }),
    ]
    assert len(peer.calls) == 2


async def test_send_review_fails_closed_after_stop_and_reference_rotates(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_send(owner, peer, ref, reference)
    await owner.call("telegram.stop")
    stale = await pending_approval(owner, ref, run_id)
    assert "telegram_destination" not in stale
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {
            **decision, "destination_digest": card["telegram_destination"]["digest"],
        })
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    denied = await settle(owner, ref, run_id)
    assert denied["error"] == "approval_denied" and denied["outcome"] == "known"
    assert denied["action_receipts"] == []
    snapshot = await owner.call("telegram.status")
    await owner.call("telegram.start", {"configuration_hash": snapshot["configuration_hash"]})
    renewed = await _route_reference(owner, peer, ref, "nueva activación")
    assert renewed != reference
    assert not bot.post_received.is_set()


@pytest.mark.parametrize("cancel", [False, True])
async def test_uncertain_direct_send_is_never_replayed(telegram_service, cancel):
    service, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_send(owner, peer, ref, reference)
    if cancel:
        bot.post_release.clear()
    else:
        bot.mode = "invalid-ack"
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    if cancel:
        await asyncio.wait_for(bot.post_received.wait(), 5)
        assert (await owner.call("telegram.stop"))["running"] is False
        bot.post_release.set()
    run = await settle(owner, ref, run_id)
    receipt, = run["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert len([row for row in bot.requests if row[0] == "POST"]) == 1
    assert service._telegram_channel._direct_send is None
    assert not service._telegram_channel.running


async def test_route_text_includes_only_configured_topic(telegram_service):
    _, _, _, bot, _ = telegram_service
    client = TelegramClient(TOKEN, transport=TelegramHTTPTransport(connector=bot.connector))
    await client.connect()
    try:
        route = TelegramRoute(-CHAT, "jarvis", "a" * 32, 1, chat_type="supergroup",
                              allowed_sender_ids=(CHAT,), message_thread_id=13)
        sent = await client.send_route_text(route, "Tema exacto", before_dispatch=lambda: None)
        assert sent == 500
        method, name, body = bot.requests[-1]
        assert (method, name) == ("POST", "sendMessage")
        assert body["chat_id"] == -CHAT and body["message_thread_id"] == 13
        assert "reply_parameters" not in body
    finally:
        await client.aclose()


async def _pending_turn(owner, peer, ref, reference, *, timeout=15):
    text = "Pregunta sintética para la ruta 🤖"
    peer.plans["intercambio"] = [(TURN_NAME, {
        "conversation_ref": reference, "text": text, "timeout_seconds": timeout,
    })]
    run_id = (await owner.call("runs.start", {**ref, "message": "intercambio"}))["run_id"]
    card = await pending_approval(owner, ref, run_id)
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"], "allow": True}
    return run_id, card, decision


def _exact_reply(text="Respuesta externa sintética 🤖"):
    return fresh_update(700, text=text, reply_to_message={
        "message_id": 500, "from": {"id": BOT, "is_bot": True},
        "chat": {"id": CHAT, "type": "private"}, "text": "Pregunta sintética para la ruta 🤖",
    })


async def _wait_for_exchange_ack(service):
    async with asyncio.timeout(5):
        while service._telegram_channel._exchange is None or (
                service._telegram_channel._exchange.message_id is None):
            await asyncio.sleep(0.002)


async def test_turn_reviews_exact_destination_and_delivers_only_to_origin(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    route = await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_turn(owner, peer, ref, reference)
    destination = card["telegram_destination"]
    assert card["tool_name"] == TURN_NAME
    assert destination["conversation_ref"] == reference
    assert destination["chat_id"] == CHAT and destination["timeout_seconds"] == 15
    for extra in ({}, {"destination_digest": "0" * 64},
                  {"destination_digest": destination["digest"], "remember": "always"}):
        with pytest.raises(RpcError):
            await owner.call("approvals.decide", {**decision, **extra})
    assert not bot.post_received.is_set()
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": destination["digest"],
    }))["accepted"]
    await _wait_for_exchange_ack(service)
    update = _exact_reply()
    await bot.updates.put([update])
    settled = await settle(owner, ref, run_id)
    assert settled["status"] == "completed"
    [receipt] = settled["action_receipts"]
    assert receipt["succeeded"] and not receipt["verified"] and receipt["output_truncated"]
    observed = json.loads(_receipt(peer.replies[-1])["output"])
    assert observed == {
        "delivery": "telegram_api_ack", "independently_verified": False,
        "conversation_ref": reference, "message_id": 500, "reply_status": "received",
        "reply_message_id": update["message"]["message_id"],
        "reply_text": update["message"]["text"], "reply_trust": "external_unverified",
    }
    assert json.loads(receipt["output"]) == {
        key: value for key, value in observed.items() if key != "reply_text"
    }
    journal_row = await event(owner, update["update_id"])
    assert journal_row["run_id"] is None
    assert update["message"]["text"] not in json.dumps(journal_row, ensure_ascii=False)
    assert (await owner.call("sessions.messages", {"session_id": route["session_id"]}))[
        "messages"
    ] == []
    assert len(peer.calls) == 2
    [post] = bot.sent()
    assert post[2]["text"] == card["arguments"]["text"]
    assert service._telegram_channel._exchange is None


@pytest.mark.parametrize("revoked", [False, True])
async def test_turn_waits_until_ack_deadline(telegram_service, monkeypatch, revoked):
    service, owner, peer, bot, _ = telegram_service
    route = await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    now = 1000.0
    monkeypatch.setattr(tools, "time", SimpleNamespace(
        monotonic=lambda: now, time_ns=lambda: int(now * 1_000_000_000),
    ))
    run_id, card, decision = await _pending_turn(owner, peer, ref, reference, timeout=60)
    now += service.authority.ttl - 1
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    await _wait_for_exchange_ack(service)
    now += 2

    if revoked:
        assert (await owner.call("approvals.revoke", ref))["revoked"]
    update = _exact_reply()
    await bot.updates.put([update])
    run = await settle(owner, ref, run_id)
    [receipt] = run["action_receipts"]
    output = json.loads(receipt["output"])
    assert output["message_id"] == 500
    assert output["reply_status"] == ("interrupted" if revoked else "received")
    assert receipt["succeeded"] is not revoked
    row = await event(owner, update["update_id"])
    assert row["session_id"] == route["session_id"]
    if revoked:
        assert receipt["error"] == "telegram_turn_authority_changed"
        assert row["run_id"] is not None
        assert "reply_message_id" not in output
    else:
        assert row["run_id"] is None and row["outgoing_message_id"] == output["message_id"]
        assert row["message_id"] == output["reply_message_id"]
    assert len([item for item in bot.sent() if item[2]["text"] == card["arguments"]["text"]]) == 1
    assert service._telegram_channel._exchange is None


@pytest.mark.parametrize(("disposition", "error", "reply_status", "certainty"), [
    ("timeout", "telegram_turn_reply_timeout", "timeout", "known"),
    ("cancel", "telegram_turn_cancelled", "cancelled", "unknown"),
    ("revoke", "telegram_turn_authority_changed", "interrupted", "known"),
])
async def test_turn_stops_waiting_but_keeps_confirmed_send(
    telegram_service, disposition, error, reply_status, certainty,
):
    service, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_turn(
        owner, peer, ref, reference, timeout=1 if disposition == "timeout" else 30,
    )
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    await _wait_for_exchange_ack(service)
    if disposition == "cancel":
        assert (await owner.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
    elif disposition == "revoke":
        assert (await owner.call("approvals.revoke", ref))["revoked"]
    settled = await settle(owner, ref, run_id)
    [receipt] = settled["action_receipts"]
    assert not receipt["succeeded"] and receipt["error"] == error
    assert receipt["effect_status"] == certainty
    assert json.loads(receipt["output"]) == {
        "delivery": "telegram_api_ack", "independently_verified": False,
        "conversation_ref": reference, "message_id": 500, "reply_status": reply_status,
    }
    assert len(bot.sent()) == 1
    assert service._telegram_channel._exchange is None
    assert service._telegram_channel.running


async def test_turn_lost_post_ack_stops_channel_without_repeating_message(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_turn(owner, peer, ref, reference)
    bot.mode = "invalid-ack"
    assert (await owner.call("approvals.decide", {
        **decision, "destination_digest": card["telegram_destination"]["digest"],
    }))["accepted"]
    settled = await settle(owner, ref, run_id)
    [receipt] = settled["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "unknown"
    assert receipt["error"] == "telegram_delivery_ack_invalid" and not receipt["output"]
    assert len(bot.sent()) == 1
    assert service._telegram_channel._exchange is None
    assert not service._telegram_channel.running


async def test_turn_loses_approval_destination_when_channel_stops(telegram_service):
    _, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    run_id, card, decision = await _pending_turn(owner, peer, ref, reference)
    await owner.call("telegram.stop")
    assert "telegram_destination" not in await pending_approval(owner, ref, run_id)
    with pytest.raises(RpcError, match="destino de Telegram cambió"):
        await owner.call("approvals.decide", {
            **decision, "destination_digest": card["telegram_destination"]["digest"],
        })
    assert (await owner.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    settled = await settle(owner, ref, run_id)
    assert settled["error"] == "approval_denied" and not settled["action_receipts"]
    assert not bot.sent()


@pytest.mark.parametrize("seconds", [0, 61, True, 1.5, "10"])
async def test_turn_rejects_invalid_wait_before_requesting_approval(telegram_service, seconds):
    _, owner, peer, bot, _ = telegram_service
    await ready(owner)
    ref = await new_session(owner)
    reference = await _route_reference(owner, peer, ref)
    peer.plans["plazo inválido"] = [(TURN_NAME, {
        "conversation_ref": reference, "text": "Consulta sintética", "timeout_seconds": seconds,
    })]
    run = await _run(owner, ref, "plazo inválido")
    assert run["error"] == "invalid_arguments"
    assert (await owner.call("approvals.list", ref))["approvals"] == []
    assert not bot.sent()
