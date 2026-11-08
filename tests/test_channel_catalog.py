"""The catalog is metadata. Only the selected connector has a live adapter."""

import asyncio
import json
from pathlib import Path

import pytest
from test_service_telegram import ready
from test_service_telegram import telegram_service as telegram_service
from test_telegram import CHAT, TOKEN
from test_telegram import bot as bot
from test_telegram import channel_factory as channel_factory

from jarvis_core.channel_catalog import ConnectorCatalog, ConnectorRegistration, ConnectorRuntime
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.product_client import ProductClient, ProductClientError, execute_cli, parser
from jarvis_core.protocol import LocalRpcClient, RpcError


async def test_catalog_selection_and_live_telegram_lifecycle(telegram_service):
    service, owner, peer, bot, _ = telegram_service
    inventory = json.loads((Path(__file__).resolve().parents[1]
                            / "docs/rebuild/OPENCLAW_BASELINE_PARITY.json").read_text())
    catalog = (await owner.call("channels.catalog"))["connectors"]
    assert len(catalog) == inventory["catalogs"]["channels"]["count"]
    assert {row["name"] for row in catalog} == {
        row["name"] for row in inventory["catalogs"]["channels"]["entries"]
    }
    assert len({row["id"] for row in catalog}) == len(catalog)
    telegram = next(row for row in catalog if row["id"] == "telegram")
    assert telegram["selected"] and telegram["registered"]
    assert telegram["adapter_revision"] > 0 and telegram["transport"] == "bot-api-polling"
    assert {"private-pairing", "text-reply", "attachment-reply", "voice-reply"} <= set(
        telegram["capabilities"])
    for row in catalog:
        if row["id"] != "telegram":
            assert not row["selected"] and not row["registered"]
            assert row["adapter_revision"] is None and row["transport"] is None
            assert row["capabilities"] == []

    async def runtime():
        status = await owner.call("channels.status", {"connector_id": "telegram"})
        assert status["connector"] == telegram and TOKEN not in json.dumps(status)
        assert set(status["runtime"]) == {"connected", "polling", "routes", "enabled_routes"}
        return status["runtime"]

    assert await runtime() == {
        "connected": False, "polling": "inactive", "routes": 0, "enabled_routes": 0,
    }
    assert (await owner.call("channels.status", {"connector_id": "slack"}))["runtime"] is None
    assert not bot.requests and not peer.calls and service._telegram_channel is None
    await ready(owner)
    assert await runtime() == {
        "connected": True, "polling": "running", "routes": 1, "enabled_routes": 1,
    }
    await owner.call("telegram.stop")
    assert (await runtime())["polling"] == "inactive"
    await owner.call("telegram.disconnect")
    assert await runtime() == {
        "connected": False, "polling": "inactive", "routes": 1, "enabled_routes": 1,
    }
    assert not peer.calls and not bot.sent()


async def test_reader_gets_catalog_but_cannot_probe_owner_runtime(telegram_service):
    service, owner, _, bot, _ = telegram_service
    reader = ClientIdentity.generate()
    revision = (await owner.call("clients.status"))["revision"]
    review = await owner.call("clients.review", {
        "public_key": reader.public_key, "scope": "read", "expected_revision": revision,
    })
    await owner.call("clients.admit", {key: review[key] for key in ("review_id", "review_digest")})
    async with LocalRpcClient(service.directory, identity=reader) as client:
        assert (await client.call("channels.catalog", {"connector_id": "telegram"}))[
            "connectors"][0]["registered"]
        with pytest.raises(RpcError) as denied:
            await client.call("channels.status", {"connector_id": "telegram"})
        assert denied.value.code == -32003
    assert not bot.requests


@pytest.mark.parametrize("params", [
    {"connector_id": None}, {"connector_id": {}}, {"connector_id": "Telegram"},
    {"connector_id": "../../telegram"}, {"connector_id": "unregistered"}, {"probe": True},
])
async def test_catalog_does_not_accept_untrusted_lookup_options(telegram_service, params):
    service, owner, _, bot, _ = telegram_service
    with pytest.raises(RpcError) as rejected:
        await owner.call("channels.catalog", params)
    assert rejected.value.code == -32602
    assert not bot.requests and service._telegram_channel is None


def test_connector_registrations_cannot_replace_unselected_or_duplicate_ids():
    def status():
        return ConnectorRuntime(False, "inactive", 0, 0)

    with pytest.raises(ValueError, match="connector_registration_invalid"):
        ConnectorRegistration("slack", 1, "bot-api-polling", ("text-reply",), status)
    telegram = ConnectorRegistration("telegram", 1, "bot-api-polling", ("text-reply",), status)
    with pytest.raises(ValueError, match="connector_registration_invalid"):
        ConnectorCatalog(telegram, telegram)


async def test_cli_catalog_and_status_use_the_signed_read_routes(telegram_service):
    _, owner, _, bot, _ = telegram_service
    cli = ProductClient(owner.call)
    selected = await execute_cli(cli, parser().parse_args(["channels", "--id", "telegram"]))
    assert [row["id"] for row in selected["connectors"]] == ["telegram"]
    status = await execute_cli(cli, parser().parse_args(["channels", "--id", "slack", "--status"]))
    assert status["runtime"] is None and not status["connector"]["registered"]
    with pytest.raises(ProductClientError, match="client_selection_invalid"):
        await execute_cli(cli, parser().parse_args(["channels", "--status"]))
    assert not bot.requests


@pytest.mark.parametrize("explicit_stop", [False, True])
async def test_cancel_before_first_poll_step_releases_the_runner(
    channel_factory, bot, explicit_stop,
):
    channel, journal, received = await channel_factory()
    channel.start(expected_configuration_hash=journal.configuration_hash())
    assert channel.running and channel._lease is not None
    if explicit_stop:
        await channel.stop()
    else:
        worker = channel._worker
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    assert not channel.running and channel._lease is None
    assert [row[1] for row in bot.requests] == ["getMe", "getWebhookInfo"]
    route, = journal.routes()
    assert route.chat_id == CHAT
    journal.remove_route(CHAT, expected_revision=route.revision)
    assert not received
