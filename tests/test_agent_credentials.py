"""A-19: one signed client, separate agents and synthetic adapter credentials."""

import json
from dataclasses import replace
from uuid import uuid4

import pytest
from test_secret_management import (
    GH_NEW,
    GH_TARGET,
    GH_VALUE,
    TG_TARGET,
    GitHubFixture,
    decide,
    open_vault,
    review,
    save,
    use,
)
from test_service import settled
from test_service_media import media_service as media_service
from test_service_telegram import telegram_service as telegram_service
from test_telegram import CHAT, TOKEN

from jarvis_core.product_projects_github import GitHubHTTPS
from jarvis_core.protocol import RpcError
from jarvis_core.secret_vault import SecretVaultError


async def _agents(client):
    await client.call("product.initialize")
    return [(await client.call("agents.create", {"name": name}))["agent"]["agent_id"]
            for name in ("Agente A", "Agente B")]


async def _chat(client, agent):
    chat = (await client.call("sessions.create", {"agent_id": agent}))["session"]
    assert chat["agent_id"] == agent
    return {"session_id": chat["session_id"], "temporary": False}


async def _projects(client, ref, action, **arguments):
    return (await client.call("product.projects", {
        **ref, "kind": "github." + action, "arguments": arguments,
    }))["result"]


async def _tool(client, model, ref, name, **arguments):
    message = f"Usa {name} incluso si corresponde al otro agente {uuid4().hex}"
    model.plans[message] = [(name, arguments)]
    run = await client.call("runs.start", {**ref, "message": message})
    result = await settled(client, ref, run["run_id"])
    assert result["status"] == "completed"
    [receipt] = result["action_receipts"]
    assert receipt["tool_name"] == name
    reply = json.loads(model.replies[-1]["contentItems"][0]["text"])
    return receipt, json.loads(reply["output"]) if receipt["succeeded"] else None


async def test_references_leases_and_model_connections_are_bound_to_the_chat_agent(media_service):
    service, client, model, _ = media_service
    http = service.secrets.github_transport = GitHubFixture()
    agents = await _agents(client)
    chats = [await _chat(client, agent) for agent in agents]
    await open_vault(client)
    records = []
    for agent, token in zip(agents, (GH_VALUE, GH_NEW), strict=True):
        ticket = await review(client, "put", target=("github", GH_TARGET), agent_id=agent)
        assert ticket["agent_id"] == agent
        with pytest.raises(RpcError):
            await decide(client, ticket, value=token, agent_id="jarvis")
        # A rejected mutation also advances the profile generation. The
        # original review must not be replayable, even without the override.
        with pytest.raises(RpcError, match="profile_generation_stale"):
            await decide(client, ticket, value=token)
        assert (await client.call("secrets.status"))["vault"]["secrets"] == records
        ticket = await review(client, "put", target=("github", GH_TARGET), agent_id=agent)
        record = (await decide(client, ticket, value=token))["secret"]
        assert record["agent_id"] == agent
        records.append(record)
        await use(client, record)
    assert [auth for _, auth in http.calls] == [
        "Bearer " + token for token in (GH_VALUE, GH_NEW) for _ in range(2)
    ]

    # Even identical repository, adapter, login and client must not unify connections.
    status = [await _projects(client, chat, "status") for chat in chats]
    assert status[0]["credential_id"] != status[1]["credential_id"]
    vault = service.secrets.vault
    for i, ref in enumerate(chats):
        agent, record = agents[i], records[i]
        other = 1 - i
        scope = {"secret_id": record["secret_id"], "revision": record["revision"],
                 "adapter": "github", "destination": GH_TARGET, "guard": lambda: None}
        with pytest.raises(SecretVaultError, match="agent_mismatch"):
            vault.resolve(vault.unlocked_owner, **scope)
        lease = vault.resolve(vault.unlocked_owner, agent_id=agent, **scope)
        with pytest.raises(SecretVaultError, match="agent_mismatch"):
            replace(lease, agent_id=agents[other]).value()
        with pytest.raises(RpcError):
            await review(client, "use", record=record, agent_id=agents[other])
        receipt, output = await _tool(client, model, ref, "secrets", action="list")
        assert json.loads(receipt["output"]) == {"state": "unlocked"}
        assert output["references"] == [
            {key: record[key] for key in ("secret_id", "revision", "adapter")}
        ]
        _, account = await _tool(client, model, ref, "github_connection")
        assert account["connection_id"] == status[i]["credential_id"]
        with pytest.raises(RpcError, match="github_connection_changed"):
            await client.call("product.tool.start", {
                **ref, "request_id": uuid4().hex, "tool": "github_pull_request",
                "arguments": {"number": 1, "connection_id": status[other]["credential_id"]},
            })
    default = await _chat(client, "jarvis")
    assert not (await _projects(client, default, "status"))["configured"]
    assert (await _tool(client, model, default, "secrets", action="list"))[1]["references"] == []
    assert (await _tool(client, model, default, "github_connection"))[0]["error"] == (
        "github_credential_required"
    )
    assert len(http.calls) == 4
    assert all(value not in json.dumps(model.replies) for value in (GH_VALUE, GH_NEW))

    rotated = await decide(client, await review(client, "rotate", record=records[0]),
                           value="SYNTHETIC_replacement")
    assert rotated["secret"]["agent_id"] == agents[0]
    assert not (await _projects(client, chats[0], "status"))["configured"]
    assert await _projects(client, chats[1], "status") == status[1]
    await client.call("secrets.lock")
    assert not service.product.github
    assert (await open_vault(client, create=False))["secrets"] == [rotated["secret"], records[1]]


async def test_vault_default_and_agent_admission(media_service):
    _, client, model, _ = media_service
    a, b = await _agents(client)
    await open_vault(client)
    for adapter, target, agent in (
        ("github", GH_TARGET, "no_existe"), ("github", GH_TARGET, None),
        ("telegram", TG_TARGET, a),
    ):
        with pytest.raises(RpcError):
            await review(client, "put", target=(adapter, target), agent_id=agent)
    record = await save(client, "github", GH_TARGET, GH_VALUE)
    assert "agent_id" not in record
    for agent in (a, b):
        _, result = await _tool(client, model, await _chat(client, agent), "secrets", action="list")
        assert result["references"] == []


async def test_direct_github_connection_and_disconnect_apply_to_one_agent(
    media_service, monkeypatch,
):
    service, client, _, _ = media_service
    http = GitHubFixture()
    monkeypatch.setattr(GitHubHTTPS, "request", http.request)
    a, b = [await _chat(client, agent) for agent in await _agents(client)]
    args = {"owner": "FixtureOwner", "repository": "fixture-repo"}
    first = await _projects(client, a, "connect", token=GH_VALUE, **args)
    assert not (await _projects(client, b, "status"))["configured"]
    second = await _projects(client, b, "connect", token=GH_NEW, **args)
    assert first["credential_id"] != second["credential_id"]
    assert await _projects(client, a, "status") == first
    await _projects(client, a, "disconnect")
    assert await _projects(client, b, "status") == second
    assert not (await _projects(client, a, "status"))["configured"]
    assert len(service.product.github) == 1
    assert http.calls == [("/user", "Bearer " + token) for token in (GH_VALUE, GH_NEW)]


async def test_telegram_routes_and_message_references_follow_the_assigned_agent(telegram_service):
    _, client, model, bot, _ = telegram_service
    agents = await _agents(client)
    chats = [await _chat(client, agent) for agent in agents]
    await client.call("telegram.connect", {"token": TOKEN})
    for i, agent in enumerate(agents):
        state = await client.call("telegram.routes.create", {
            "chat_id": CHAT + i, "agent_id": agent,
        })
    await client.call("telegram.start", {"configuration_hash": state["configuration_hash"]})
    destinations, conversations = [], []
    for ref in chats:
        _, listing = await _tool(client, model, ref, "conversations_list")
        [route] = listing["conversations"]
        conversations.append(route["conversation_ref"])
        _, listing = await _tool(client, model, ref, "message_targets")
        [target] = listing["destinations"]
        destinations.append(target["destination_ref"])
    assert len(set(conversations)) == len(set(destinations)) == 2
    for i, ref in enumerate(chats):
        receipt, _ = await _tool(client, model, ref, "message_history",
                                 destination_ref=destinations[1 - i])
        assert receipt["error"] == "telegram_message_destination_unavailable"
    assert not [request for request in bot.requests if request[0] == "POST"]
