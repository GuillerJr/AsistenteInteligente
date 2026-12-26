"""Profile theme lifecycle through signed IPC, Runtime and a synthetic model."""

import asyncio
import copy
import hashlib
import json
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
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

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.config import ProfileConfig
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.service import JarvisService
from jarvis_core.tools import ApprovalAuthority, ToolCatalog, ToolSpec

LIGHT = {
    "background": "#FFFFFF", "foreground": "#171717",
    "surface": "#F0F0F0", "surface_foreground": "#202020",
    "secondary_foreground": "#454545", "accent": "#17395C",
    "accent_foreground": "#FFFFFF", "border": "#777777",
}
DARK = {
    "background": "#101010", "foreground": "#F5F5F5",
    "surface": "#242424", "surface_foreground": "#FFFFFF",
    "secondary_foreground": "#C0C0C0", "accent": "#BCD9FA",
    "accent_foreground": "#19212B", "border": "#999999",
}
DEFINITION = {
    "name": "Noche y papel",
    "description": "Paleta sintética de dos apariencias",
    "light": LIGHT,
    "dark": DARK,
    "font": "rounded",
}
EMPTY = {"revision": 0, "selection": {"id": None, "mode": "system"}, "themes": []}


def _import(theme_id="papel", revision=0, **changes):
    return {
        "action": "import", "id": theme_id, "definition": copy.deepcopy(DEFINITION),
        "expected_revision": revision, **changes,
    }


def _select(theme_id, revision, mode):
    return {"action": "set", "id": theme_id, "mode": mode, "expected_revision": revision}


async def _status(client):
    return await client.call("themes.status", {})


async def _start(client, peer, ref, arguments):
    key = uuid4().hex
    params = {**ref, "message": f"Tema sintético {key}", "request_id": key}
    peer.scoped_calls[params["message"]] = [("theme", arguments)]
    assert (await client.call("runs.start", params))["run_id"] == key
    return params


async def _review(client, peer, ref, arguments):
    params = await _start(client, peer, ref, arguments)
    approval = await pending_approval(client, ref, params["request_id"])
    assert approval["tool_name"] == "theme"
    assert approval["arguments"] == arguments
    assert params["message"] not in peer.scoped_outputs
    return params, approval


async def _approved(client, peer, ref, arguments):
    params, approval = await _review(client, peer, ref, arguments)
    assert (await decide(client, ref, approval))["accepted"]
    result = await settle(client, ref, params["request_id"])
    return peer.scoped_outputs.get(params["message"], [None])[0], result


async def _query(client, peer, ref, **arguments):
    params = await _start(client, peer, ref, arguments)
    result = await settle(client, ref, params["request_id"])
    assert result["status"] == "completed"
    [response] = peer.scoped_outputs[params["message"]]
    return model_tool_output(response)


async def _admit(owner, service, clients, scope):
    identity = ClientIdentity.generate()
    revision = (await owner.call("clients.status"))["revision"]
    review = await owner.call("clients.review", {
        "public_key": identity.public_key, "scope": scope, "expected_revision": revision,
    })
    await owner.call("clients.admit", {
        name: review[name] for name in ("review_id", "review_digest")
    })
    client = LocalRpcClient(service.directory, identity=identity, max_frame_bytes=1024 * 1024)
    clients.append(client)
    await client.connect()
    return client, identity


@asynccontextmanager
async def _profile(path, identity):
    path.mkdir(mode=0o700, exist_ok=True)
    peer = ProductPeer()
    service = JarvisService(path, peer, bootstrap_public_key=identity.public_key)
    peer.service = service
    client = LocalRpcClient(path, identity=identity, max_frame_bytes=1024 * 1024)
    try:
        await service.start()
        await client.connect()
        yield client, peer
    finally:
        await client.aclose()
        await service.aclose()


async def test_receipts_keep_theme_selection_distinct_from_reviewed_definition(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    response, row = await _approved(client, peer, ref, _import())
    output = model_tool_output(response)
    raw = json.dumps(output, ensure_ascii=False).encode()
    [receipt] = row["action_receipts"]
    assert receipt["output_bytes"] == len(raw) > 512
    assert receipt["output_sha256"] == hashlib.sha256(raw).hexdigest()
    assert receipt["output_truncated"]
    assert json.loads(receipt["output"]) == {
        "revision": 1, "selection": EMPTY["selection"], "theme_id": "papel",
        "application": "saved", "permits_replay": False,
    }
    for action, expected in (("get", {"theme_id": "papel"}), ("list", {"theme_ids": ["papel"]})):
        args = {"action": action, "id": "papel"} if action == "get" else {"action": action}
        pending = await _start(client, peer, ref, args)
        run = await settle(client, ref, pending["request_id"])
        [audit] = run["action_receipts"]
        assert json.loads(audit["output"]) == {
            "revision": 1, "selection": EMPTY["selection"], **expected,
        }


async def test_theme_catalogue_import_activate_and_restore_are_separate_and_reviewed(
        product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    assert await _status(client) == EMPTY
    assert await _query(client, peer, ref, action="list") == EMPTY
    initial = await _query(client, peer, ref, action="get")
    assert initial == {"revision": 0, "selection": EMPTY["selection"], "theme": None}

    pending, approval = await _review(client, peer, ref, _import())
    assert await _status(client) == EMPTY
    assert (await decide(client, ref, approval))["accepted"]
    await settle(client, ref, pending["request_id"])
    [response] = peer.scoped_outputs[pending["message"]]
    imported = model_tool_output(response)
    theme = {"id": "papel", "definition": DEFINITION}
    assert imported["theme"] == theme
    assert imported["selection"] == EMPTY["selection"]
    assert imported["application"] == "saved" and imported["permits_replay"] is False
    assert await _status(client) == {
        "revision": 1, "selection": EMPTY["selection"], "themes": [theme],
    }
    assert await _query(client, peer, ref, action="list") == {
        "revision": 1, "selection": EMPTY["selection"],
        "themes": [{"id": "papel", "name": DEFINITION["name"],
                    "description": DEFINITION["description"]}],
    }
    assert (await _query(client, peer, ref, action="get", id="papel"))["theme"] == theme
    assert (await _query(client, peer, ref, action="get"))["theme"] is None

    response, receipt = await _approved(client, peer, ref, _select("papel", 1, "dark"))
    assert receipt["action_receipts"][0]["succeeded"] is True
    assert model_tool_output(response)["selection"] == {"id": "papel", "mode": "dark"}
    assert (await _query(client, peer, ref, action="get"))["theme"] == theme
    response, _ = await _approved(client, peer, ref, _select(None, 2, "system"))
    reset = model_tool_output(response)
    assert reset["theme"] is None and reset["selection"] == EMPTY["selection"]
    assert await _status(client) == {
        "revision": 3, "selection": EMPTY["selection"], "themes": [theme],
    }


async def test_theme_atomic_import_and_mode_change_survive_rejection_and_service_restart(
        product_connection):
    _, primary, _, root, identity, _ = product_connection
    path = root / "t"
    configuration = path / "configuration.json"
    dark_selection = {"id": "noche", "mode": "dark"}
    theme = {"id": "noche", "definition": DEFINITION}
    dark_snapshot = {"revision": 1, "selection": dark_selection, "themes": [theme]}
    light_selection = {"id": "noche", "mode": "light"}
    light_snapshot = {"revision": 2, "selection": light_selection, "themes": [theme]}
    async with _profile(path, identity) as (client, peer):
        await initialize(client)
        ref = await new_session(client)
        response, receipt = await _approved(
            client, peer, ref, _import("noche", apply=True, mode="dark"))
        assert model_tool_output(response) == {
            "revision": 1, "selection": dark_selection, "theme": theme,
            "application": "saved", "permits_replay": False,
        }
        assert receipt["action_receipts"][0]["succeeded"] is True
        assert await _status(client) == dark_snapshot

        pending, approval = await _review(client, peer, ref, _select("noche", 1, "light"))
        assert await _status(client) == dark_snapshot
        assert (await decide(client, ref, approval))["accepted"]
        [receipt] = (await settle(client, ref, pending["request_id"]))["action_receipts"]
        assert receipt["succeeded"] is True
        assert await _status(client) == light_snapshot

        saved_configuration = configuration.read_bytes()
        pending, approval = await _review(
            client, peer, ref, _import("rechazado", 2, apply=True, mode="dark"))
        assert (await client.call("approvals.decide", {
            **ref, "approval_id": approval["approval_id"], "digest": approval["digest"],
            "allow": False,
        }))["accepted"]
        result = await settle(client, ref, pending["request_id"])
        assert result["error"] == "approval_denied"
        assert await _status(client) == light_snapshot
        assert configuration.read_bytes() == saved_configuration
        assert await _status(primary) == EMPTY
    async with _profile(path, identity) as (client, _):
        assert await _status(client) == light_snapshot
        assert configuration.read_bytes() == saved_configuration
        assert await _status(primary) == EMPTY


async def test_theme_mutation_rejects_wrong_digest_remember_and_replayed_denial(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    params, approval = await _review(client, peer, ref, _import(apply=True, mode="light"))
    proof = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    wrong = "0" * 64 if proof["digest"] != "0" * 64 else "1" * 64
    assert (await client.call("approvals.decide", {
        **proof, "digest": wrong, "allow": True,
    }))["accepted"] is False
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**proof, "allow": True, "remember": "always"})
    assert await _status(client) == EMPTY
    assert (await client.call("approvals.decide", {**proof, "allow": False}))["accepted"] is True
    assert (await settle(client, ref, params["request_id"]))["error"] == "approval_denied"
    assert (await client.call("approvals.decide", {**proof, "allow": True}))["accepted"] is False
    assert (await client.call("runs.start", params))["run_id"] == params["request_id"]
    assert sum(call["message"] == params["message"] for call in peer.calls) == 1
    assert await _status(client) == EMPTY


async def test_theme_revision_is_rechecked_after_review_and_duplicates_leave_selection_intact(
        product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    one = await new_session(client)
    two = await new_session(client)
    old, approved_later = await _review(
        client, peer, one, _import("obsoleto", apply=True, mode="light"))
    response, _ = await _approved(client, peer, two, _import("vigente", apply=True, mode="dark"))
    assert model_tool_output(response)["revision"] == 1
    state = await _status(client)

    assert (await decide(client, one, approved_later))["accepted"]
    receipt = (await settle(client, one, old["request_id"]))["action_receipts"][0]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    assert await _status(client) == state

    duplicate = _import("vigente", revision=1, apply=True, mode="light")
    duplicate["definition"]["name"] = "No debe sustituir la paleta"
    response, result = await _approved(client, peer, two, duplicate)
    assert response["success"] is False and result["action_receipts"][0]["effect_status"] == "known"
    response, result = await _approved(client, peer, two, _select("inexistente", 1, "light"))
    assert response["success"] is False and result["action_receipts"][0]["effect_status"] == "known"
    assert await _status(client) == state
    assert state["selection"] == {"id": "vigente", "mode": "dark"}


@pytest.mark.parametrize("invalid", [
    "only_one_palette", "unknown_token", "missing_token", "invalid_hex", "low_contrast",
    "indistinct_accent", "bad_font", "unsafe_id", "nonboolean_apply", "unapplied_mode",
    "boolean_revision",
])
async def test_theme_rejects_invalid_definition_before_requesting_approval(product_connection,
                                                                          invalid):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    args = _import()
    if invalid == "only_one_palette":
        args["definition"].pop("dark")
    elif invalid == "unknown_token":
        args["definition"]["dark"]["remote_css"] = "https://example.invalid/theme.css"
    elif invalid == "missing_token":
        args["definition"]["light"].pop("border")
    elif invalid == "invalid_hex":
        args["definition"]["dark"]["accent"] = "#00000080"
    elif invalid == "low_contrast":
        args["definition"]["light"]["secondary_foreground"] = "#CCCCCC"
    elif invalid == "indistinct_accent":
        args["definition"]["light"]["accent"] = LIGHT["surface"]
        args["definition"]["light"]["accent_foreground"] = LIGHT["surface_foreground"]
    elif invalid == "bad_font":
        args["definition"]["font"] = "https://example.invalid/font"
    elif invalid == "unsafe_id":
        args["id"] = "../papel"
    elif invalid == "nonboolean_apply":
        args["apply"] = 1
    elif invalid == "unapplied_mode":
        args["mode"] = "dark"
    else:
        args["expected_revision"] = True
    params = await _start(client, peer, ref, args)
    result = await settle(client, ref, params["request_id"])
    assert result["error"] == "invalid_arguments"
    assert (await client.call("approvals.list", {
        **ref, "run_id": params["request_id"],
    }))["approvals"] == []
    assert await _status(client) == EMPTY


async def test_theme_status_and_mutations_require_signed_private_owner_scope(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    origin = await new_session(owner)
    temporary = await new_session(owner, temporary=True)
    reader, _ = await _admit(owner, service, clients, "read")
    collaborator, identity = await _admit(owner, service, clients, "owner")
    with pytest.raises(RpcError):
        await _status(reader)
    with pytest.raises(RpcError):
        await _status(collaborator)
    with pytest.raises(RpcError):
        await owner.call("themes.status", {"client_id": identity.client_id})
    pending, approval = await _review(owner, peer, origin, _import())
    with pytest.raises(RpcError):
        await decide(collaborator, origin, approval)
    assert await _status(owner) == EMPTY
    assert (await owner.call("approvals.decide", {
        **origin, "approval_id": approval["approval_id"], "digest": approval["digest"],
        "allow": False,
    }))["accepted"]
    await settle(owner, origin, pending["request_id"])
    await coordinate(owner, origin, "session.member", {
        "member_id": identity.client_id, "role": "collaborate", "expected_revision": 1,
    })
    original = peer.chat
    offers = {}

    async def observe(message, **options):
        offers[message] = {row["name"] for row in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = observe
    for actor, ref in ((owner, temporary), (owner, origin), (collaborator, origin)):
        params = await _start(actor, peer, ref, _import())
        await settle(actor, ref, params["request_id"])
        # A provider proposing an unavailable action can never obtain a ticket.
        assert (await actor.call("approvals.list", {
            **ref, "run_id": params["request_id"],
        }))["approvals"] == []
    assert len(offers) == 3
    assert await _status(owner) == EMPTY


async def test_theme_revocation_after_staging_leaves_previous_palette_selected(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    response, _ = await _approved(client, peer, ref, _import(apply=True, mode="dark"))
    assert model_tool_output(response)["selection"] == {"id": "papel", "mode": "dark"}
    original = await _status(client)

    params, approval = await _review(
        client, peer, ref, _import("revocado", 1, apply=True, mode="light"))
    configuration = service.config._resource
    stage = configuration._write_temporary
    revoked = []

    def revoke_before_publish(parent, data):
        name = stage(parent, data)
        service.authority.revoke(ref["session_id"])
        revoked.append(name)
        return name

    monkeypatch.setattr(configuration, "_write_temporary", revoke_before_publish)
    assert (await decide(client, ref, approval))["accepted"]
    [receipt] = (await settle(client, ref, params["request_id"]))["action_receipts"]
    assert revoked and not receipt["succeeded"]
    assert receipt["effect_status"] == "known"
    assert await _status(client) == original
    assert all(not (service.directory / name).exists() for name in revoked)


async def test_theme_lost_durability_receipt_is_unknown_and_is_never_replayed(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    params, approval = await _review(
        client, peer, ref, _import("acuse", apply=True, mode="dark"))
    directory = service.directory.stat()
    sync = os.fsync
    lost = []

    def lose_theme_ack(descriptor):
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) == (directory.st_dev, directory.st_ino):
            lost.append(True)
            raise OSError("acuse sintético perdido tras publicar")
        sync(descriptor)

    with monkeypatch.context() as fault:
        fault.setattr(os, "fsync", lose_theme_ack)
        assert (await decide(client, ref, approval))["accepted"]
        result = await settle(client, ref, params["request_id"])
    [receipt] = result["action_receipts"]
    assert lost == [True] and not receipt["succeeded"]
    assert result["outcome"] == "unknown" and receipt["effect_status"] == "unknown"
    assert params["message"] not in peer.scoped_outputs
    saved = service.config.theme_state()
    assert saved["revision"] == 1 and saved["selection"] == {"id": "acuse", "mode": "dark"}
    retry = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    assert (await client.call("approvals.decide", {**retry, "allow": True}))["accepted"] is False
    with pytest.raises(RpcError):
        await client.call("runs.start", {**ref, "message": "Repetición bloqueada"})
    assert sum(call["message"] == params["message"] for call in peer.calls) == 1
    assert service.config.theme_state() == saved


def test_profile_theme_capacity_and_config_fields_survive_reopen(tmp_path):
    directory = tmp_path / "profile"
    config = ProfileConfig(directory)
    workspace = tmp_path / "workspace"
    config.set_workspace(workspace)
    config.bind("a" * 32, "b" * 64)
    for index in range(16):
        args = _import(f"paleta-{index:02d}", revision=index)
        config.change_theme(args, before_publish=lambda: None)
    assert config.theme_state()["revision"] == 16
    with pytest.raises(ValueError):
        config.change_theme(_import("paleta-extra", 16, apply=True), before_publish=lambda: None)
    stored = config.theme_state()
    assert stored["selection"] == EMPTY["selection"] and len(stored["themes"]) == 16
    reopened = ProfileConfig(directory)
    assert reopened.theme_state() == stored
    assert reopened.workspace == str(workspace)
    assert reopened.binding_matches("a" * 32, "b" * 64)


async def test_tool_catalog_applies_the_action_confirmation_predicate():
    authority = ApprovalAuthority()
    effects = []
    name = "theme_confirmation_fixture"

    def validate(arguments):
        if arguments.get("action") not in {"list", "set"}:
            raise ValueError("fixture_action_invalid")

    async def execute(arguments, _):
        effects.append(arguments["action"])
        return ToolResult(name, True, True)

    catalog = ToolCatalog(
        [ToolDefinition(name, validate, execute, requires_confirmation=True,
                        confirmation_predicate=lambda args: args["action"] == "set")],
        [ToolSpec(name, "Operación sintética", {"type": "object"})],
        authority=authority,
    )
    scope = {"session_id": "fixture", "run_id": "fixture"}
    async with asyncio.timeout(2):
        read = await catalog.execute(name, {"action": "list"}, **scope)
        assert read.succeeded and effects == ["list"] and not authority.list_pending()
        write = asyncio.create_task(catalog.execute(name, {"action": "set"}, **scope))
        try:
            while not (tickets := authority.list_pending()):
                await asyncio.sleep(0.001)
            [ticket] = tickets
            assert effects == ["list"] and ticket.arguments_json == '{"action":"set"}'
            assert authority.decide(ticket.approval_id, False)
            denied = await write
            assert not denied.succeeded and denied.error == "approval_denied"
            assert effects == ["list"]
        finally:
            if not write.done():
                write.cancel()
                await asyncio.gather(write, return_exceptions=True)
