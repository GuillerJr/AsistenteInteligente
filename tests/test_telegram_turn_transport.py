"""Correlate Telegram replies through the existing synthetic loopback poller."""

import asyncio
from contextvars import ContextVar

import pytest
from test_telegram import BOT, CHAT, NOW, SESSION, TOKEN, final_event, update
from test_telegram import bot as bot
from test_telegram import channel_factory as channel_factory

from jarvis_core.telegram import TelegramDispatchResult, TelegramError

QUESTION = "¿Confirmas el marcador de prueba?"
ANSWER = "RESPUESTA SINTÉTICA PRIVADA"


def _parent(*, chat=CHAT, kind="private", thread=None, message_id=500, author=BOT):
    result = {
        "chat": {"id": chat, "type": kind},
        "from": {"id": author, "is_bot": True},
        "message_id": message_id,
        "text": QUESTION,
    }
    if thread is not None:
        result["message_thread_id"] = thread
    return result


def _turn(channel, route, sent, *, seconds=3, guard=lambda: None):
    return channel.exchange_route_text(
        route, QUESTION, timeout_seconds=seconds, before_dispatch=lambda: None,
        while_waiting=guard, on_sent=sent,
    )


async def test_reply_before_ack_waits_and_is_claimed_once_without_inbound_run(
    bot, channel_factory, monkeypatch,
):
    channel, journal, received = await channel_factory()
    channel.start(expected_configuration_hash=journal.configuration_hash())
    bot.post_release.clear()
    matched = asyncio.Event()
    original = channel._exchange_reply_parent
    origin = ContextVar("telegram_test_origin", default="polling")
    checked = []

    def check():
        checked.append((asyncio.current_task(), origin.get()))

    def mark_candidate(*args):
        result = original(*args)
        matched.set()
        return result

    monkeypatch.setattr(channel, "_exchange_reply_parent", mark_candidate)
    sent = []
    token = origin.set("turn")
    try:
        waiting = asyncio.create_task(_turn(channel, journal.routes()[0], sent.append, guard=check))
    finally:
        origin.reset(token)
    try:
        await asyncio.wait_for(bot.post_received.wait(), 2)
        incoming = update(text=ANSWER, reply_to_message=_parent())
        await bot.updates.put([incoming])
        await asyncio.wait_for(matched.wait(), 2)
        assert not waiting.done() and not sent and not received and not journal.history()
        bot.post_release.set()
        reply = await asyncio.wait_for(waiting, 2)
        assert reply.text == ANSWER and reply.message_id == 11 and sent == [500]
        assert not received and len(bot.sent()) == 1
        assert checked and {context for _, context in checked} == {"turn"}
        assert {task for task, _ in checked} == {waiting, channel._worker}

        row = await final_event(channel, journal)
        assert row["status"] == "completed" and row["outcome"] == "known"
        assert row["outgoing_message_id"] == 500 and row["run_id"] is None
        assert row["session_id"] == SESSION and row["message_id"] == 11
        assert ANSWER not in journal.document.path.read_text()
        assert QUESTION not in journal.document.path.read_text()
        assert TOKEN not in journal.document.path.read_text()

        # A different update ID must not create a new run for the same physical
        # Telegram message after the pending exchange has already been retired.
        await bot.updates.put([{**incoming, "update_id": 2}, {"update_id": 3}])
        await final_event(channel, journal, identity=3)
        assert not received and len(bot.sent()) == 1
        assert all(item["update_id"] != 2 for item in journal.history())
    finally:
        bot.post_release.set()
        if not waiting.done():
            waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


async def test_group_turn_requires_exact_parent_chat_topic_and_sender(bot, channel_factory):
    routed = []

    async def dispatch(incoming):
        routed.append(incoming.text)
        return TelegramDispatchResult("a" * 32, "completed", "known")

    channel, journal, _ = await channel_factory(dispatch)
    group, topic = -CHAT, 13
    journal.set_route(group, "jarvis", "b" * 32, chat_type="supergroup",
                      allowed_sender_ids=(CHAT,), message_thread_id=topic)
    route = next(item for item in journal.routes() if item.chat_id == group)
    channel.start(expected_configuration_hash=journal.configuration_hash())
    ack = asyncio.Event()
    waiting = asyncio.create_task(_turn(channel, route, lambda _: ack.set()))

    def group_reply(identity, parent, *, sender=CHAT, thread=topic):
        return update(identity, chat=group, sender=sender, text=f"Mensaje {identity}",
                      chat_type="supergroup", message_thread_id=thread, reply_to_message=parent)

    try:
        await asyncio.wait_for(ack.wait(), 2)
        assert bot.sent()[0][2]["message_thread_id"] == topic
        parent = _parent(chat=group, kind="supergroup", thread=topic)
        await bot.updates.put([
            update(1, reply_to_message=_parent()),
            group_reply(2, parent, sender=CHAT + 1),
            group_reply(3, parent, thread=topic + 1),
            group_reply(4, {**parent, "message_thread_id": topic + 1}),
            group_reply(5, {**parent, "message_id": 499}),
            group_reply(6, parent),
        ])
        reply = await asyncio.wait_for(waiting, 2)
        assert reply.update_id == 6 and reply.text == "Mensaje 6" and reply.chat_id == group
        assert routed == ["Consulta de prueba", "Mensaje 4", "Mensaje 5"]
        assert len(bot.sent()) == 1
        assert (await final_event(channel, journal, identity=2))["error_code"] == (
            "telegram_sender_ignored"
        )
        assert (await final_event(channel, journal, identity=3))["error_code"] == (
            "telegram_thread_ignored"
        )
    finally:
        if not waiting.done():
            waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


async def test_turn_timeout_retires_waiter_and_routes_late_reply_normally(bot, channel_factory):
    channel, journal, received = await channel_factory()
    route = journal.routes()[0]
    channel.start(expected_configuration_hash=journal.configuration_hash())
    ack = asyncio.Event()
    waiting = asyncio.create_task(_turn(channel, route, lambda _: ack.set(), seconds=1))
    try:
        await asyncio.wait_for(ack.wait(), 2)
        with pytest.raises(TelegramError, match="telegram_turn_busy"):
            await _turn(channel, route, lambda _: None)
        assert await asyncio.wait_for(waiting, 2) is None
        assert channel._exchange is None and channel.running and len(bot.sent()) == 1
        await bot.updates.put([update(date=NOW + 2, text=ANSWER, reply_to_message=_parent())])
        row = await final_event(channel, journal)
        assert row["run_id"] is not None and received[0].text == ANSWER
        assert len(bot.sent()) == 2  # The ordinary routed run, not a retry.
    finally:
        if not waiting.done():
            waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


@pytest.mark.parametrize("end", ["stop", "revoked", "cancelled"])
async def test_acknowledged_turn_cleans_up_when_stopped_revoked_or_cancelled(
    bot, channel_factory, end,
):
    channel, journal, _ = await channel_factory()
    channel.start(expected_configuration_hash=journal.configuration_hash())
    ack, revoked = asyncio.Event(), asyncio.Event()
    sent = []

    def confirm(message_id):
        sent.append(message_id)
        ack.set()

    def guard():
        if revoked.is_set():
            raise TelegramError("telegram_turn_authority_revoked")

    waiting = asyncio.create_task(_turn(channel, journal.routes()[0], confirm, guard=guard))
    try:
        await asyncio.wait_for(ack.wait(), 2)
        if end == "stop":
            await channel.stop()
            with pytest.raises(TelegramError, match="telegram_configuration_changed"):
                await asyncio.wait_for(waiting, 2)
        elif end == "revoked":
            revoked.set()
            with pytest.raises(TelegramError, match="telegram_turn_authority_revoked"):
                await asyncio.wait_for(waiting, 2)
            assert channel.running
        else:
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
            assert channel.running
        assert sent == [500] and channel._exchange is None and len(bot.sent()) == 1
    finally:
        if not waiting.done():
            waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


async def test_turn_with_invalid_ack_never_returns_guessed_delivery(bot, channel_factory):
    channel, journal, received = await channel_factory()
    channel.start(expected_configuration_hash=journal.configuration_hash())
    bot.mode = "invalid-ack"
    sent = []
    with pytest.raises(TelegramError, match="telegram_delivery_ack_invalid") as error:
        await _turn(channel, journal.routes()[0], sent.append)
    assert error.value.effect_status == "unknown"
    assert not sent and not received and channel._exchange is None and len(bot.sent()) == 1
