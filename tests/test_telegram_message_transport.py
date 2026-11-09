"""Exact message action transport against synthetic Telegram responses."""

import asyncio
import json
import ssl
from dataclasses import replace

import pytest
from test_telegram import BOT, TOKEN

from jarvis_core import telegram_files
from jarvis_core.telegram import (
    BotIdentity,
    TelegramCancelled,
    TelegramChannel,
    TelegramClient,
    TelegramError,
    TelegramHTTPTransport,
    TelegramRoute,
)
from jarvis_core.tools import ToolError


class Wire:
    def __init__(self, result, *, status=200, reply=True):
        self.result, self.status, self.reply = result, status, reply
        self.connections = 0
        self.written = asyncio.Event()
        self.writes = []

    async def connector(self, host, port, **options):
        assert (host, port, options["server_hostname"]) == (
            "api.telegram.org",
            443,
            "api.telegram.org",
        )
        assert options["ssl"].check_hostname and options["ssl"].verify_mode == ssl.CERT_REQUIRED
        self.connections += 1
        reader = asyncio.StreamReader()
        if self.reply:
            envelope = (
                {"ok": True, "result": self.result}
                if self.status == 200
                else {"ok": False, "error_code": self.status, "description": "NEVER SHOW " + TOKEN}
            )
            payload = json.dumps(envelope).encode()
            reader.feed_data(
                f"HTTP/1.1 {self.status} Fixture\r\nContent-Length: {len(payload)}\r\n\r\n".encode()
                + payload
            )
            reader.feed_eof()
        return reader, self

    def write(self, data):
        self.writes.append(data)
        self.written.set()

    async def drain(self):
        pass

    def close(self):
        pass

    async def wait_closed(self):
        pass


class Journal:
    bot_id = BOT

    def __init__(self, route):
        self.current = route

    def routes(self):
        return [self.current]

    def configuration_hash(self):
        return "reviewed fixture"

    def _assert_runner(self, _lease):
        pass


@pytest.fixture
def route():
    return TelegramRoute(
        -123456,
        "jarvis",
        "a" * 32,
        2,
        chat_type="supergroup",
        message_thread_id=20,
        outbound_thread_ids=(30,),
        allow_attachments=True,
    )


def setup(route, wire, *, connector=None):
    client = TelegramClient(
        TOKEN, transport=TelegramHTTPTransport(connector=connector or wire.connector)
    )
    client.identity = BotIdentity(BOT)
    journal = Journal(route)
    channel = TelegramChannel(client, journal, lambda _incoming: None)
    channel._reviewed_hash = journal.configuration_hash()
    return channel


def message(route, *, thread=30, identity=103, **fields):
    return {
        "chat": {"id": route.chat_id, "type": route.chat_type},
        "message_id": identity,
        "message_thread_id": thread,
        "from": {"id": BOT, "is_bot": True},
        **fields,
    }


@pytest.mark.parametrize(
    ("action", "method", "params", "fields", "extra", "outcome"),
    [
        (
            "send",
            "sendMessage",
            {"text": "Texto"},
            {"text": "Texto"},
            {
                "text": "Texto",
                "message_thread_id": 30,
                "link_preview_options": {"is_disabled": True},
                "allow_paid_broadcast": False,
            },
            103,
        ),
        (
            "reply",
            "sendMessage",
            {"text": "Texto", "message_id": 17},
            {"text": "Texto", "reply_to_message": {"message_id": 17}},
            {
                "text": "Texto",
                "message_thread_id": 30,
                "link_preview_options": {"is_disabled": True},
                "allow_paid_broadcast": False,
                "reply_parameters": {"message_id": 17, "allow_sending_without_reply": False},
            },
            103,
        ),
        (
            "poll",
            "sendPoll",
            {"question": "¿Cuál?", "options": ["A", "B"]},
            {
                "poll": {
                    "question": "¿Cuál?",
                    "options": [{"text": "A"}, {"text": "B"}],
                    "is_anonymous": True,
                    "type": "regular",
                    "allows_multiple_answers": False,
                }
            },
            {
                "question": "¿Cuál?",
                "options": [{"text": "A"}, {"text": "B"}],
                "is_anonymous": True,
                "type": "regular",
                "allows_multiple_answers": False,
                "message_thread_id": 30,
                "allow_paid_broadcast": False,
            },
            103,
        ),
        (
            "edit",
            "editMessageText",
            {"text": "Nuevo", "message_id": 103},
            {"text": "Nuevo"},
            {
                "text": "Nuevo",
                "message_id": 103,
                "link_preview_options": {"is_disabled": True},
            },
            True,
        ),
        ("delete", "deleteMessage", {"message_id": 103}, None, {"message_id": 103}, True),
        (
            "pin",
            "pinChatMessage",
            {"message_id": 103},
            None,
            {"message_id": 103, "disable_notification": True},
            True,
        ),
        ("unpin", "unpinChatMessage", {"message_id": 103}, None, {"message_id": 103}, True),
        (
            "react",
            "setMessageReaction",
            {"message_id": 103, "emoji": "👍"},
            None,
            {"message_id": 103, "reaction": [{"type": "emoji", "emoji": "👍"}], "is_big": False},
            True,
        ),
        (
            "react",
            "setMessageReaction",
            {"message_id": 103, "emoji": None},
            None,
            {"message_id": 103, "reaction": [], "is_big": False},
            True,
        ),
    ],
)
async def test_message_action_sends_exact_endpoint_and_parameters(
    route, action, method, params, fields, extra, outcome
):
    wire = Wire(True if fields is None else message(route, **fields))
    channel = setup(route, wire)
    reviews = []

    def review():
        assert not wire.writes
        reviews.append(1)

    result = await channel.perform_message_action(route, 30, action, params, before_dispatch=review)
    assert result == outcome and type(result) is type(outcome)
    assert reviews == [1] and wire.connections == len(wire.writes) == 1
    header, body = wire.writes[0].split(b"\r\n\r\n", 1)
    assert header.startswith(f"POST /bot{TOKEN}/{method} HTTP/1.1\r\n".encode())
    assert json.loads(body) == {"chat_id": route.chat_id, **extra}


@pytest.mark.parametrize(
    ("action", "params", "ack"),
    [
        ("send", {"text": "Texto"}, {"message_thread_id": 20}),
        ("send", {"text": "Texto"}, {"message_thread_id": True}),
        ("send", {"text": "Texto"}, {"chat": {"id": -123457, "type": "supergroup"}}),
        ("send", {"text": "Texto"}, {"chat": {"id": -123456, "type": "group"}}),
        ("send", {"text": "Texto"}, {"message_id": True}),
        ("send", {"text": "Texto"}, {"from": {"id": BOT + 1, "is_bot": True}}),
        ("send", {"text": "Texto"}, {"from": {"id": BOT, "is_bot": False}}),
        ("send", {"text": "Texto"}, {"sender_chat": {"id": -123456}}),
        ("send", {"text": "Texto"}, {"text": "Texto distinto"}),
        ("reply", {"text": "Texto", "message_id": 17}, {"reply_to_message": {"message_id": 18}}),
        (
            "poll",
            {"question": "¿Cuál?", "options": ["A", "B"]},
            {
                "poll": {
                    "question": "¿Cuál?",
                    "options": [{"text": "A"}, {"text": "B"}],
                    "is_anonymous": False,
                    "type": "regular",
                    "allows_multiple_answers": False,
                }
            },
        ),
        ("edit", {"text": "Nuevo", "message_id": 104}, {"text": "Nuevo"}),
        ("edit", {"text": "Nuevo", "message_id": 103}, {"text": "Otro"}),
        ("delete", {"message_id": 103}, 1),
        ("unpin", {"message_id": 103}, False),
    ],
)
async def test_invalid_message_ack_never_reports_success_or_retries(route, action, params, ack):
    result = {**message(route, text=params.get("text")), **ack} if isinstance(ack, dict) else ack
    wire = Wire(result)
    channel = setup(route, wire)
    with pytest.raises(TelegramError, match="telegram_delivery_ack_invalid") as failure:
        await channel.perform_message_action(
            route, 30, action, params, before_dispatch=lambda: None
        )
    assert failure.value.effect_status == "unknown" and wire.connections == len(wire.writes) == 1


@pytest.mark.parametrize(
    ("thread_id", "action", "params"),
    [
        (None, "send", {"text": "Texto"}),
        (True, "send", {"text": "Texto"}),
        (31, "send", {"text": "Texto"}),
        (30, "forward", {"message_id": 5}),
        (30, "reply", {"text": "Texto", "message_id": True}),
        (30, "delete", {"message_id": 3, "chat_id": -12}),
        (30, "react", {"message_id": 3, "emoji": "custom_emoji"}),
        (30, "react", {"message_id": 3, "emoji": "👍👍"}),
        (30, "poll", {"question": "¿Cuál?", "options": ["A"]}),
        (30, "poll", {"question": "¿Cuál?", "options": ["A", "A"]}),
        (30, "poll", {"question": "¿Cuál?", "options": ["A", "💭" * 51]}),
    ],
)
async def test_message_input_is_refused_before_any_connection(route, thread_id, action, params):
    wire = Wire(True)
    channel = setup(route, wire)
    with pytest.raises(TelegramError) as failure:
        await channel.perform_message_action(
            route, thread_id, action, params, before_dispatch=lambda: None
        )
    assert failure.value.effect_status == "known" and wire.connections == 0


async def test_route_is_rechecked_and_approval_error_survives_without_a_write(route):
    wire = Wire(True)

    async def connector(*args, **kwargs):
        channel.journal.current = replace(route, revision=route.revision + 1)
        return await wire.connector(*args, **kwargs)

    channel = setup(route, wire, connector=connector)

    def deny():
        pytest.fail("stale route must not consume approval")

    with pytest.raises(TelegramError, match="telegram_route_unavailable"):
        await channel.perform_message_action(
            route, 30, "pin", {"message_id": 17}, before_dispatch=deny
        )
    assert wire.connections == 1 and not wire.writes

    channel = setup(route, wire)

    def revoke():
        raise ToolError("approval_revoked")

    with pytest.raises(ToolError, match="approval_revoked"):
        await channel.perform_message_action(
            route, 30, "pin", {"message_id": 17}, before_dispatch=revoke
        )
    assert wire.connections == 2 and not wire.writes


async def test_shared_custody_blocks_concurrent_text_and_stop_never_retries_post(route):
    wire = Wire(True, reply=False)
    channel = setup(route, wire)
    active = asyncio.create_task(
        channel.perform_message_action(
            route,
            30,
            "delete",
            {"message_id": 17},
            before_dispatch=lambda: None,
        )
    )
    try:
        await asyncio.wait_for(wire.written.wait(), 2)
        with pytest.raises(TelegramError, match="telegram_direct_send_busy"):
            await channel.send_route_text(route, "Otra salida", before_dispatch=lambda: None)
        await channel.stop()
        with pytest.raises(TelegramCancelled) as failure:
            await active
        assert (
            failure.value.effect_status == "unknown" and wire.connections == len(wire.writes) == 1
        )
    finally:
        if not active.done():
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)


async def test_telegram_rejection_is_reported_once_without_peer_text(route):
    wire = Wire(None, status=400)
    channel = setup(route, wire)
    with pytest.raises(TelegramError, match=r"^telegram_api_rejected$") as failure:
        await channel.perform_message_action(
            route, 30, "pin", {"message_id": 17}, before_dispatch=lambda: None
        )
    assert failure.value.effect_status == "known" and wire.connections == len(wire.writes) == 1


@pytest.mark.parametrize("delivery", ["document", "voice"])
async def test_attachment_uses_reviewed_topic_without_implicit_reply(route, delivery, monkeypatch):
    data = b"OggS_fixture" if delivery == "voice" else b"Fichero de prueba"
    name, mime = ("nota.ogg", "audio/ogg") if delivery == "voice" else ("nota.txt", "text/plain")
    fields = {"document": {"file_name": name, "file_size": len(data)}}
    if delivery == "voice":
        fields = {
            "from": {"id": BOT, "is_bot": True},
            "voice": {
                "file_id": "fixture",
                "file_unique_id": "unique",
                "duration": 2,
            },
        }
    wire = Wire(message(route, **fields))
    channel = setup(route, wire)
    approvals = []

    async def prepare(payload, media_type, *, expected_sha256, guard):
        assert payload == data and media_type == mime and len(expected_sha256) == 64
        assert not approvals and not wire.writes
        guard()
        assert not approvals and not wire.writes

    monkeypatch.setattr(telegram_files, "validate_voice_payload", prepare)
    params = {
        "payload": data,
        "name": name,
        "mime": mime,
        "caption": "Adjunto",
        "delivery": delivery,
    }
    assert (
        await channel.perform_message_action(
            route, 30, "send_attachment", params, before_dispatch=lambda: approvals.append(1)
        )
        == 103
    )
    assert approvals == [1] and wire.connections == len(wire.writes) == 1
    method = "sendVoice" if delivery == "voice" else "sendDocument"
    assert wire.writes[0].startswith(f"POST /bot{TOKEN}/{method} HTTP/1.1\r\n".encode())
    assert b'name="message_thread_id"\r\n\r\n30\r\n' in wire.writes[0]
    assert b'name="reply_parameters"' not in wire.writes[0]
    assert data in wire.writes[0]

    blocked = replace(route, allow_attachments=False)
    channel.journal.current = blocked
    with pytest.raises(TelegramError, match="telegram_attachment_not_authorized"):
        await channel.perform_message_action(
            blocked, 30, "send_attachment", params, before_dispatch=lambda: None
        )
    assert wire.connections == 1
