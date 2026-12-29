"""Encrypted vault, signed owner IPC and actual adapters with synthetic peers."""

import asyncio
import json

import pytest
from test_service import session, settled
from test_service_media import admit
from test_service_media import media_service as media_service
from test_service_telegram import telegram_service as telegram_service
from test_telegram import BOT, CHAT, TOKEN

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.host_profile import freeze_sources
from jarvis_core.product_projects import ProjectError
from jarvis_core.product_projects_github import GitHubHTTPS, GitHubResponse
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.telegram import TelegramError
from jarvis_core.workspace import WorkspaceError, WorkspaceTools

PASS = "clave sintética bóveda 7421"
GH_VALUE = "github_pat_jv_fixture_83571"
GH_NEW = "github_pat_jv_fixture_10759"
GH_TARGET = "https://api.github.com/repos/FixtureOwner/fixture-repo"
TG_TARGET = f"https://api.telegram.org/bot/{BOT}"


class GitHubFixture(GitHubHTTPS):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.before_wire = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    async def request(self, method, path, headers, body, *, before_dispatch=None):
        assert method == "GET" and not body and callable(before_dispatch)
        self.before_wire.set()
        await self.release.wait()
        before_dispatch()
        self.calls.append((path, headers["Authorization"]))
        if path == "/user":
            result = {"id": 42, "login": "fixture-user"}
        else:
            assert path == "/repos/FixtureOwner/fixture-repo"
            result = {"id": 54, "full_name": "FixtureOwner/fixture-repo", "default_branch": "main"}
        return GitHubResponse(200, json.dumps(result).encode())


async def state(client):
    return (await client.call("secrets.status"))["vault"]


async def open_vault(client, *, create=True, passphrase=PASS):
    return (await client.call("secrets.open", {
        "action": "create" if create else "unlock", "passphrase": passphrase,
    }))["vault"]


async def review(client, action, *, target=None, record=None, **overrides):
    fields = {"action": action, "expected_revision": (await state(client))["revision"], **overrides}
    if record is not None:
        fields.update(secret_id=record["secret_id"], revision=record["revision"])
    elif target is not None:
        adapter, destination = target
        fields.update(label="Credencial de prueba", adapter=adapter, destination=destination)
    return (await client.call("secrets.review", fields))["review"]


async def decide(client, ticket, *, allow=True, value=None, **overrides):
    fields = {"review_id": ticket["review_id"], "digest": ticket["digest"], "allow": allow}
    if value is not None:
        fields["value"] = value
    return await client.call("secrets.decide", {**fields, **overrides})


async def save(client, adapter, destination, value):
    ticket = await review(client, "put", target=(adapter, destination))
    assert "value" not in ticket
    return (await decide(client, ticket, value=value))["secret"]


async def use(client, record):
    return await decide(client, await review(client, "use", record=record))


async def test_vault_github_exact_use_model_projection_and_revocation(media_service):
    service, client, model, root = media_service
    fake = service.secrets.github_transport = GitHubFixture()
    assert (await state(client)) == {"state": "unconfigured", "revision": 0, "secrets": []}
    assert (await open_vault(client))["state"] == "unlocked"
    target = ("github", GH_TARGET)
    ticket = await review(client, "put", target=target)
    with pytest.raises(RpcError):
        await decide(client, ticket, value=GH_VALUE, digest="0" * 64)
    ticket = await review(client, "put", target=target)
    assert await decide(client, ticket, allow=False) == {"denied": True}
    with pytest.raises(RpcError):
        await decide(client, ticket, value=GH_VALUE)
    assert not (await state(client))["secrets"] and not fake.calls
    record = await save(client, *target, GH_VALUE)
    assert record["revision"] == 2
    assert not fake.calls
    result = await use(client, record)
    assert result["connection"] == {"adapter": "github", "destination": GH_TARGET,
                                    "status": "connected"}
    assert fake.calls == [("/user", "Bearer " + GH_VALUE),
                          ("/repos/FixtureOwner/fixture-repo", "Bearer " + GH_VALUE)]
    [binding] = service.product.github.values()
    backend = binding["backend"]
    with pytest.raises(ProjectError, match="github_destination_changed"):
        await backend.verify_destination("OtherOwner", "other-repo")
    ref = await session(client)
    status = (await client.call("product.projects", {
        **ref, "kind": "github.status", "arguments": {},
    }))["result"]
    assert status["configured"] and not status["attachment_upload_allowed"]
    assert GH_VALUE not in json.dumps(status)
    model.plans["Referencias"] = [("secrets", {"action": "list"})]
    run_id = (await client.call("runs.start", {**ref, "message": "Referencias"}))["run_id"]
    [action] = (await settled(client, ref, run_id))["action_receipts"]
    provider_reply = json.loads(model.replies[-1]["contentItems"][0]["text"])
    assert json.loads(provider_reply["output"]) == {"state": "unlocked", "references": [
        {"secret_id": record["secret_id"], "revision": 2, "adapter": "github"}
    ]}
    assert json.loads(action["output"]) == {"state": "unlocked"}
    assert GH_TARGET not in provider_reply["output"] and GH_VALUE not in json.dumps(model.replies)
    new = (await decide(client, await review(client, "rotate", record=record),
                        value=GH_NEW))["secret"]
    assert new["secret_id"] == record["secret_id"] and new["revision"] == 3
    assert not service.product.github
    with pytest.raises(ProjectError):
        await backend.identity()
    with pytest.raises(RpcError):
        await use(client, record)
    assert len(fake.calls) == 2
    assert (await use(client, new))["connection"]["status"] == "connected"
    assert fake.calls[-1][1] == "Bearer " + GH_NEW
    assert (await client.call("secrets.lock"))["vault"]["secrets"] == []
    assert not service.product.github
    assert (await open_vault(client, create=False))["secrets"] == [new]
    assert not service.product.github
    revoked = await decide(client, await review(client, "revoke", record=new))
    assert revoked["secret"] == new and revoked["vault"]["secrets"] == []
    with pytest.raises(RpcError):
        await use(client, new)
    assert (service.directory / ".jarvis-vault/vault.json").is_file()
    markers = [item.encode() for item in (PASS, GH_VALUE, GH_NEW)]
    assert not any(mark in path.read_bytes() for path in root.rglob("*") if path.is_file()
                   for mark in markers)


async def test_signed_vault_write_rejects_credential_embedded_in_public_label(media_service):
    service, owner, _, _ = media_service
    initial = await open_vault(owner)
    ticket = (await owner.call("secrets.review", {
        "action": "put", "expected_revision": initial["revision"],
        "adapter": "github", "destination": GH_TARGET, "label": f"Prueba {GH_VALUE} fin",
    }))["review"]
    with pytest.raises(RpcError) as refused:
        await decide(owner, ticket, value=GH_VALUE)
    assert refused.value.code == -32011 and GH_VALUE not in str(refused.value)
    assert await state(owner) == initial
    assert GH_VALUE.encode() not in (service.directory / ".jarvis-vault/vault.json").read_bytes()


@pytest.mark.parametrize("adapter,destination", [
    ("github", "https://api.github.com/repos/FixtureOwner/fixture-repo?key=sensitive"),
    ("github", "https://github.com/FixtureOwner/fixture-repo"),
    ("github", "https://api.github.com/repos/FixtureOwner/../fixture-repo"),
    ("telegram", "https://api.telegram.org/bot/012345"),
    ("telegram", "https://api.telegram.org:443/bot/12345"),
    ("mcp", "https://example.org/sse"),
])
async def test_only_explicit_adapter_destinations_can_be_reviewed(media_service, adapter,
                                                                destination):
    service, client, _, _ = media_service
    await open_vault(client)
    with pytest.raises(RpcError):
        await review(client, "put", target=(adapter, destination))
    assert not (await state(client))["secrets"] and not service.secrets._reviews


@pytest.mark.parametrize("interrupt", ["revoke", "expire"])
async def test_pending_github_dispatch_cannot_send_after_authority_lost(media_service, interrupt):
    service, client, _, root = media_service
    fake = service.secrets.github_transport = GitHubFixture()
    fake.release.clear()
    await open_vault(client)
    record = await save(client, "github", GH_TARGET, GH_VALUE)
    ticket = await review(client, "use", record=record)
    retained = service.secrets._reviews[ticket["review_id"]]
    # A separate signed connection avoids serializing the revocation behind
    # the pending verification on the same IPC stream.
    async with LocalRpcClient(root / "profile") as second:
        pending = asyncio.create_task(decide(client, ticket))
        try:
            await asyncio.wait_for(fake.before_wire.wait(), 3)
            if interrupt == "revoke":
                revoke = await review(second, "revoke", record=record)
                assert not (await decide(second, revoke))["vault"]["secrets"]
            else:
                retained["deadline"] = 0
        finally:
            fake.release.set()
        with pytest.raises(RpcError):
            await pending
    assert not fake.calls and not service.product.github and not service.secrets._using


async def test_telegram_reference_pins_bot_and_revocation_stops_polling(telegram_service):
    service, client, _, bot, root = telegram_service
    await open_vault(client)
    wrong = await review(client, "put", target=("telegram", f"{TG_TARGET}9"))
    with pytest.raises(RpcError):
        await decide(client, wrong, value=TOKEN)
    assert not bot.requests
    record = await save(client, "telegram", TG_TARGET, TOKEN)
    assert not bot.requests
    assert (await use(client, record))["connection"]["status"] == "connected"
    assert [row[1] for row in bot.requests] == ["getMe", "getWebhookInfo"]
    foreign = ClientIdentity.generate()
    await admit(client, foreign)
    async with LocalRpcClient(root / "profile", identity=foreign) as other:
        with pytest.raises(RpcError) as error:
            await other.call("telegram.pairing.open", {"challenge_id": "0" * 32})
        assert error.value.code == -32003
    channel = service._telegram_channel
    snapshot = await client.call("telegram.routes.create", {"chat_id": CHAT, "agent_id": "jarvis"})
    await client.call("telegram.start", {"configuration_hash": snapshot["configuration_hash"]})
    async with asyncio.timeout(3):
        while not bot.poll_count:
            await asyncio.sleep(.002)
    revoked = await decide(client, await review(client, "revoke", record=record))
    assert revoked["vault"]["secrets"] == [] and "cleanup_pending" not in revoked
    assert not (await client.call("telegram.status"))["connected"]
    assert service._telegram_channel is None and channel.client.closed
    assert channel.client._token is None and not channel.running
    previous = bot.poll_count
    with pytest.raises(TelegramError):
        await channel.client.get_updates(0)
    assert bot.poll_count == previous
    assert not bot.sent() and (await client.call("telegram.status"))["routes"]


async def test_vault_file_is_excluded_from_profile_cut_and_workspace(media_service):
    service, client, _, _ = media_service
    await open_vault(client)
    await save(client, "github", GH_TARGET, GH_VALUE)
    path = service.directory / ".jarvis-vault"
    with service.profile_gate.exclusive() as cut:
        frozen = freeze_sources(service, cut)
        assert all("vault" not in row["role"] for row in frozen.metadata)
    with pytest.raises(WorkspaceError, match="workspace_private_path"):
        WorkspaceTools(path)
    with pytest.raises(WorkspaceError, match="workspace_private_path"):
        WorkspaceTools(service.directory).read_browser_upload(".jarvis-vault/vault.json", "0" * 64)


async def test_same_physical_profile_restarts_locked_without_connecting(media_service):
    service, client, _, _ = media_service
    await open_vault(client)
    record = await save(client, "github", GH_TARGET, GH_VALUE)
    await client.aclose()
    await service.aclose()
    replacement = JarvisService(service.directory, service.provider)
    await replacement.start()
    try:
        async with LocalRpcClient(service.directory) as restarted:
            assert await state(restarted) == {"state": "locked", "revision": 2, "secrets": []}
            with pytest.raises(RpcError):
                await open_vault(restarted, create=False, passphrase="otra clave sintética falsa")
            assert (await open_vault(restarted, create=False))["secrets"] == [record]
            assert not replacement.product.github and replacement._telegram_channel is None
    finally:
        await replacement.aclose()


async def test_other_owner_cannot_resolve_and_client_revocation_withdraws_binding(media_service):
    service, admin, _, root = media_service
    service.secrets.github_transport = GitHubFixture()
    identity = ClientIdentity.generate()
    await admit(admin, identity)
    async with LocalRpcClient(root / "profile", identity=identity) as owner:
        await open_vault(owner)
        record = await save(owner, "github", GH_TARGET, GH_VALUE)
        assert (await use(owner, record))["connection"]["status"] == "connected"
        backend = service.product.github[identity.client_id, "jarvis"]["backend"]
        with pytest.raises(RpcError):
            await state(admin)
        with pytest.raises(RpcError):
            await open_vault(admin, create=False)
        await admin.call("clients.revoke", {
            "client_id": identity.client_id, "expected_revision": 2,
        })
        assert not service.product.github and service.secrets.vault.unlocked_owner is None
        with pytest.raises(ProjectError):
            await backend.identity()
