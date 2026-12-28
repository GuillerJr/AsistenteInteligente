"""A-11. One signed Jarvis chat, a synthetic model and a disposable stdio MCP server."""

import hashlib
import json

import pytest
from test_service_mcp import completed, mcp_name, session, spec, ticket, wire
from test_service_mcp import mcp_service as mcp_service


def _model_receipt(reply, stored):
    """Compare the complete model response to the durable, possibly truncated, preview."""
    full = json.loads(reply["contentItems"][0]["text"])
    assert reply["success"] == full["succeeded"] == stored["succeeded"]
    assert full["tool_name"] == stored["tool_name"]
    assert full["operation_id"] == stored["operation_id"]
    assert full["error"] == stored["error"]
    raw = full["output"].encode()
    assert stored["output_bytes"] == len(raw)
    assert stored["output_sha256"] == hashlib.sha256(raw).hexdigest()
    return json.loads(full["output"]) if raw else None


@pytest.mark.parametrize(("withdraw", "flag"), [
    ("mcp.disconnect", "disconnected"), ("mcp.remove", "removed"),
])
async def test_discovery_tracks_the_live_offer_across_turns_in_one_chat(
        mcp_service, withdraw, flag):
    service, client, peer, root, script = mcp_service
    assert client.identity is not None
    server = spec(root, script, mode="modern")
    await client.call("mcp.add", server)
    await client.call("mcp.connect", server)
    ref = await session(client)

    async def start(message, *calls):
        peer.plans[message] = calls
        return (await client.call("runs.start", {**ref, "message": message}))["run_id"]

    search = ("tool_search", {"query": "fixture_write"})
    key = await start("Busca la herramienta por su descripción", search)
    found = await completed(client, ref, key)
    assert found["status"] == "completed"
    receipt, = found["action_receipts"]
    assert receipt["tool_name"] == "tool_search" and receipt["succeeded"]
    result, = _model_receipt(peer.receipts[-1], receipt)["results"]
    match, = result["matches"]
    name = match["id"]
    assert name == match["invoke_as"] == await mcp_name(client)
    assert match["requires_confirmation"] and match["required"] == ["text"]

    describe = ("tool_describe", {"id": name})
    key = await start("Describe la herramienta encontrada", describe)
    described = await completed(client, ref, key)
    assert described["status"] == "completed"
    receipt, = described["action_receipts"]
    assert receipt["tool_name"] == "tool_describe" and receipt["succeeded"]
    tool = _model_receipt(peer.receipts[-1], receipt)["tool"]
    offered, = [row for row in peer.calls[-1][1]["tool_specs"] if row["name"] == name]
    assert tool == {**offered, "id": name, "invoke_as": name, "requires_confirmation": True}
    assert tool["inputSchema"]["properties"]["text"] == {"type": "string"}

    args = {"text": "Prueba A-11"}
    key = await start("Usa la herramienta", (tool["invoke_as"], args))
    card = await ticket(client, ref, key)
    assert card["tool_name"] == name and json.loads(card["arguments_json"]) == args
    effect = root / "effect-fixture.txt"
    assert not effect.exists() and not any(row["method"] == "tools/call" for row in wire(root))
    decision = {**ref, "allow": True, **{k: card[k] for k in (
        "approval_id", "run_id", "operation_id", "digest")}}
    assert (await client.call("approvals.decide", decision))["accepted"]
    used = await completed(client, ref, key)
    assert used["status"] == "completed"
    receipt, = used["action_receipts"]
    assert receipt["operation_id"] == card["operation_id"] and receipt["tool_name"] == name
    assert receipt["succeeded"] and not receipt["verified"]
    assert _model_receipt(peer.receipts[-1], receipt)["verification"] == "external_report_only"
    assert effect.read_text() == "Prueba A-11\n"
    call, = [row for row in wire(root) if row["method"] == "tools/call"]
    assert call["params"]["name"] == "fixture_write" and call["params"]["arguments"] == args

    assert (await client.call(withdraw, {"server_id": "fixture"}))[flag]
    before = wire(root)
    assert not (await client.call("approvals.decide", decision))["accepted"]
    key = await start("Busca y describe tras la retirada", search, describe)
    retired = await completed(client, ref, key)
    assert retired["status"] == "completed"
    options = peer.calls[-1][1]
    assert options["thread_id"] is None
    assert "Usa la herramienta" in json.dumps(options["history"], ensure_ascii=False)
    assert name not in {row["name"] for row in options["tool_specs"]}
    assert name not in {row["name"] for row in (await client.call("tools.list"))["tools"]}
    empty, missing = retired["action_receipts"]
    assert empty["tool_name"] == "tool_search" and empty["succeeded"]
    assert _model_receipt(peer.receipts[-2], empty)["results"] == [
        {"query": "fixture_write", "matches": []}]
    assert missing["tool_name"] == "tool_describe" and not missing["succeeded"]
    assert missing["error"] == "tool_not_offered"
    assert _model_receipt(peer.receipts[-1], missing) is None

    key = await start("Reutiliza el identificador antiguo", (name, {"text": "NO"}))
    stale = await completed(client, ref, key)
    assert stale["status"] == "failed" and stale["error"] == "tool_not_offered"
    assert not stale["action_receipts"] and not service.authority.list_pending()
    assert wire(root) == before and effect.read_text() == "Prueba A-11\n"


async def test_model_catalog_and_invocation_agree_on_mcp_audiences(mcp_service):
    service, client, peer, root, script = mcp_service
    server = spec(root, script, mode="visibility")
    await client.call("mcp.add", server)
    await client.call("mcp.connect", server)
    owner = await client.call("mcp.catalog", {"server_id": "fixture"})
    rows = {row["name"]: row for row in owner["tools"]}
    assert rows["audience_app"]["ui"]["visibility"] == ["app"]
    assert rows["fixture_write"]["ui"]["visibility"] == ["model", "app"]
    assert rows["audience_model"]["ui"]["visibility"] == ["model"]
    for suffix in ("string", "null", "nested", "empty", "unknown"):
        assert rows["audience_" + suffix]["ui"]["visibility"] == []
    visible = {rows[name]["public_name"] for name in ("fixture_write", "audience_model")}
    hidden = {row["public_name"] for row in rows.values()} - visible
    ref = await session(client)
    peer.plans["Visibilidad"] = [
        ("mcp_catalog", {"server_id": "fixture"}),
        ("tool_search", {"query": "audience"}),
        *(("tool_describe", {"id": name}) for name in sorted(hidden)),
    ]
    key = (await client.call("runs.start", {**ref, "message": "Visibilidad"}))["run_id"]
    run = await completed(client, ref, key)
    assert run["status"] == "completed"
    offered = {row["name"] for row in peer.calls[-1][1]["tool_specs"]}
    assert offered & (visible | hidden) == visible
    catalog, search, *refusals = [
        _model_receipt(reply, receipt)
        for reply, receipt in zip(peer.receipts, run["action_receipts"], strict=True)
    ]
    assert {row["public_name"] for row in catalog["tools"]} == visible
    assert [row["id"] for row in search["results"][0]["matches"]] == [
        rows["audience_model"]["public_name"]]
    assert refusals == [None] * len(hidden)
    assert all(row["error"] == "tool_not_offered" for row in run["action_receipts"][2:])

    for name in sorted(hidden):
        peer.plans[name] = [(name, {"text": "NO"})]
        key = (await client.call("runs.start", {**ref, "message": name}))["run_id"]
        denied = await completed(client, ref, key)
        assert denied["status"] == "failed" and denied["error"] == "tool_not_offered"
    assert not service.authority.list_pending()
    assert not any(row["method"] == "tools/call" for row in wire(root))
    assert not (root / "effect-fixture.txt").exists()
