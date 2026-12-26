"""Signed IPC and a synthetic model for the skill workshop lifecycle."""

import asyncio
import base64
import hashlib
import json
from uuid import uuid4

import pytest
from test_product_service import (
    ProductPeer,
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    product_connection,
    settle,
)

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.runtime import ToolResult
from jarvis_core.service import JarvisService
from jarvis_core.skill_workshop import validate_workshop

__all__ = ["product_connection"]

AGENT = {"agent_id": "jarvis", "expected_agent_revision": 1}
PATH = "references/prueba.md"
MANIFEST = ('---\nname: Taller sintético\ndescription: Prueba de cambios locales\n'
            'resources: ["references/prueba.md"]\n---\nMARCADOR_MANIFIESTO_PRIVADO\n')


def _selector(record):
    return {"skill_id": record["skill_id"], "expected_name": record["name"],
            "expected_revision": record["revision"], "expected_sha256": record["sha256"]}


def _native_selector(record):
    return {key: value for key, value in (_selector(record) | {"agent_id": "jarvis"}).items()
            if key != "expected_name"}


async def _start(client, peer, ref, arguments):
    message = "operación de taller " + uuid4().hex
    peer.scoped_calls[message] = [("skill_workshop", arguments)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    approval = await pending_approval(client, ref, run_id)
    assert approval["tool_name"] == "skill_workshop" and approval["arguments"] == arguments
    return message, run_id, approval


async def _apply(client, peer, ref, action, **arguments):
    arguments = {"action": action, **AGENT, **arguments}
    message, run, approval = await _start(client, peer, ref, arguments)
    assert (await decide(client, ref, approval))["accepted"]
    receipt = await settle(client, ref, run)
    return peer.scoped_outputs.get(message, [None])[0], receipt


async def _check_resource(client, record, text):
    payload = await client.call("skills.resource", {**_native_selector(record), "path": PATH})
    resource = payload["resource"]
    raw = text.encode()
    assert resource["path"] == PATH and resource["bytes"] == len(raw)
    assert base64.b64decode(resource["content_base64"], validate=True) == raw
    assert resource["sha256"] == hashlib.sha256(raw).hexdigest()


async def test_workshop_preserves_reviewed_lifecycle_and_keeps_activation_separate(
        product_connection, monkeypatch):
    service, client, peer, _, identity, _ = product_connection
    await initialize(client)
    ref = await new_session(client)
    value, _ = await _apply(client, peer, ref, "create", text=MANIFEST)
    created = model_tool_output(value)["skill"]
    assert (created["revision"], created["enabled"], created["archived"]) == (1, False, False)
    assert created["sha256"] == hashlib.sha256(MANIFEST.encode()).hexdigest()
    assert "source_path" not in json.dumps(value)
    empty, _ = await _apply(client, peer, ref, "view", **_selector(created), path=PATH)
    assert model_tool_output(empty)["resource"]["sha256"] is None
    body = "PRUEBA_RECURSO_PRIVADO_643"
    write, _ = await _apply(client, peer, ref, "write_file", **_selector(created), path=PATH,
                            text=body, expected_resource_sha256=None)
    first = model_tool_output(write)
    edited = first["skill"]
    original_hash = hashlib.sha256(body.encode()).hexdigest()
    assert first["resource_sha256"] == original_hash and edited["revision"] == 2
    assert not first["executed_code"] and first["applies"] == "next_run"

    viewed, read_receipt = await _apply(client, peer, ref, "view", **_selector(edited), path=PATH)
    assert model_tool_output(viewed)["resource"]["text"] == body
    assert body not in read_receipt["action_receipts"][0]["output"]
    assert read_receipt["action_receipts"][0]["output_truncated"]
    stale, _ = await _apply(client, peer, ref, "write_file", **_selector(edited), path=PATH,
                            text="NO DEBE CAMBIAR", expected_resource_sha256="0" * 64)
    assert not stale["success"]
    assert service.skills.get("jarvis", edited["skill_id"]).record.revision == 2
    replacement = "segunda versión"
    changed, _ = await _apply(client, peer, ref, "write_file", **_selector(edited), path=PATH,
                              text=replacement, expected_resource_sha256=original_hash)
    newest = model_tool_output(changed)["skill"]
    assert not newest["enabled"]

    archived, archive_run = await _apply(client, peer, ref, "archive", **_selector(newest))
    parked = model_tool_output(archived)["skill"]
    assert parked["archived"] and not parked["enabled"] and parked["revision"] == 4
    listing, receipt = await _apply(client, peer, ref, "list", query="taller")
    assert model_tool_output(listing)["skills"] == [parked]
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        "action": "list", "skill_count": 1,
    }
    with pytest.raises(RpcError):
        await client.call("skills.enable", {**_native_selector(parked), "enabled": True})
    profile = service.directory
    await client.aclose()
    await service.aclose()

    reopened_peer = ProductPeer()
    reopened = JarvisService(profile, reopened_peer, bootstrap_public_key=identity.public_key)
    reopened_peer.service = reopened
    provider_context = {}
    original_chat = reopened_peer.chat

    async def observe_context(message, **options):
        provider_context[message] = options["context_data"]
        return await original_chat(message, **options)

    monkeypatch.setattr(reopened_peer, "chat", observe_context)
    try:
        await reopened.start()
        async with LocalRpcClient(profile, identity=identity) as owner:
            await initialize(owner)
            durable = await settle(owner, ref, archive_run["run_id"])
            assert durable["action_receipts"] == archive_run["action_receipts"]
            listing, _ = await _apply(owner, reopened_peer, ref, "list", query="taller")
            assert model_tool_output(listing)["skills"] == [parked]
            await _check_resource(owner, parked, replacement)

            restored, _ = await _apply(owner, reopened_peer, ref, "restore", **_selector(parked))
            live = model_tool_output(restored)["skill"]
            assert live == {**newest, "revision": 5}
            await _check_resource(owner, live, replacement)
            rolled = (await owner.call("skills.rollback", {
                **_native_selector(live), "target_revision": edited["revision"],
            }))["skill"]
            assert (rolled["archived"], rolled["enabled"], rolled["revision"]) == (False, False, 6)
            assert rolled["sha256"] == edited["sha256"]
            await _check_resource(owner, rolled, body)

            enable = {**_native_selector(rolled), "enabled": True}
            denied_prompt = "Intento del modelo de habilitar la habilidad"
            reopened_peer.scoped_calls[denied_prompt] = [("skills.enable", enable)]
            denied = await owner.call("runs.start", {**ref, "message": denied_prompt})
            run = await settle(owner, ref, denied["run_id"])
            assert run["error"] == "tool_not_offered" and not run["action_receipts"]

            read_key = ClientIdentity.generate()
            review = await owner.call("clients.review", {"public_key": read_key.public_key,
                                                        "scope": "read", "expected_revision": 1})
            await owner.call("clients.admit", {key: review[key]
                                               for key in ("review_id", "review_digest")})
            async with LocalRpcClient(profile, identity=read_key) as reader:
                skills = await reader.call("skills.list", {"agent_id": "jarvis"})
                assert skills["skills"] == [rolled]
                with pytest.raises(RpcError) as forbidden:
                    await reader.call("skills.enable", enable)
                assert forbidden.value.code == -32003

            with pytest.raises(RpcError):
                await owner.call("skills.enable", {**_native_selector(live), "enabled": True})
            skills = await owner.call("skills.list", {"agent_id": "jarvis"})
            assert skills["skills"] == [rolled]
            assert "MARCADOR_MANIFIESTO_PRIVADO" not in provider_context[denied_prompt]

            enabled = (await owner.call("skills.enable", enable))["skill"]
            assert enabled["enabled"] and enabled["revision"] == rolled["revision"] + 1
            active_prompt = "Turno posterior a la habilitación independiente"
            active = await owner.call("runs.start", {**ref, "message": active_prompt})
            assert (await settle(owner, ref, active["run_id"]))["status"] == "completed"
            assert "MARCADOR_MANIFIESTO_PRIVADO" in provider_context[active_prompt]
            await _check_resource(owner, enabled, body)

            native_parked = (await owner.call("skills.archive", _native_selector(enabled)))["skill"]
            assert native_parked["archived"] and not native_parked["enabled"]
            native_live = await owner.call("skills.restore", _native_selector(native_parked))
            assert not native_live["skill"]["archived"] and not native_live["skill"]["enabled"]
            await _check_resource(owner, native_live["skill"], body)
            restored_prompt = "Turno posterior a restaurar una habilidad antes habilitada"
            active = await owner.call("runs.start", {**ref, "message": restored_prompt})
            assert (await settle(owner, ref, active["run_id"]))["status"] == "completed"
            assert "MARCADOR_MANIFIESTO_PRIVADO" not in provider_context[restored_prompt]
    finally:
        await reopened.aclose()


async def test_workshop_denial_and_revocation_at_publication_leave_registry_unchanged(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    args = {"action": "create", **AGENT, "text": MANIFEST}
    _, run, approval = await _start(client, peer, ref, args)
    decision = {**ref, "approval_id": approval["approval_id"], "digest": approval["digest"]}
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**decision, "allow": True, "remember": "always"})
    assert (await client.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(client, ref, run))["error"] == "approval_denied"
    assert service.skills.list("jarvis") == ()

    # Revoke the grant at the actual staging/publication boundary.
    document = service.skills._resource.document
    update = document.update

    def revoke_before_publish(change, *, before_publish):
        def guard(candidate):
            service.authority.revoke(ref["session_id"])
            before_publish(candidate)

        return update(change, before_publish=guard)

    monkeypatch.setattr(document, "update", revoke_before_publish)
    revoked, receipt = await _apply(client, peer, ref, "create", text=MANIFEST)
    assert not revoked["success"] and receipt["action_receipts"][0]["effect_status"] == "known"
    assert service.skills.list("jarvis") == ()


async def test_workshop_checks_agent_binding_and_other_live_turns(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    origin = await new_session(client)
    other_agent = service.agent_profiles.create("Otro agente")
    message, run, approval = await _start(client, peer, origin, {
        "action": "create", "agent_id": other_agent.agent_id, "expected_agent_revision": 1,
        "text": MANIFEST,
    })
    assert (await decide(client, origin, approval))["accepted"]
    assert (await settle(client, origin, run))["action_receipts"][0]["error"] == (
        "skill_workshop_agent_unavailable")
    assert not peer.scoped_outputs[message][0]["success"]
    other = await new_session(client)
    other_run = (await client.call("runs.start", {**other, "message": "hold"}))["run_id"]
    try:
        await asyncio.wait_for(peer.hold_entered.wait(), 5)
        refused, receipt = await _apply(client, peer, origin, "create", text=MANIFEST)
        assert not refused["success"]
        assert receipt["action_receipts"][0]["error"] == "scoped_tool_agent_not_idle"
    finally:
        peer.hold_release.set()
    await settle(client, other, other_run)
    assert service.skills.list("jarvis") == () and service.skills.list(other_agent.agent_id) == ()


async def test_workshop_preserves_uncertainty_when_publication_ack_is_lost(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    document = service.skills._resource.document
    update = document.update

    def lose_ack(*args, **kwargs):
        update(*args, **kwargs)
        raise PrivateJsonError("registry_durability_uncertain")

    monkeypatch.setattr(document, "update", lose_ack)
    output, receipt = await _apply(client, peer, ref, "create", text=MANIFEST)
    assert output is None and receipt["outcome"] == "unknown"
    [action] = receipt["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert action["error"] == "registry_durability_uncertain"
    assert len(service.skills.list("jarvis")) == 1


@pytest.mark.parametrize("change", [
    {"content_base64": ""}, {"content_base64": "YQ==" + "\n"},
    {"content_base64": "QQ==more"}, {"content_base64": "YR=="},
    {"content_base64": "!!!!"}, {"content_base64": "🌿"},
    {"content_base64": base64.b64encode(b"x" * 8193).decode()},
    {"content_sha256": "1" * 64}, {"content_sha256": None},
    {"expected_resource_sha256": "incorrecta"}, {"text": "mezcla"}, {"enabled": True},
    {"path": "scripts/instalar.sh"}, {"path": "recursos/../fuera.bin"},
    {"path": "SKILL.md"}, {"path": "notas.txt"}, {"path": "assets/bin"},
])
def test_workshop_binary_arguments_are_canonical_bounded_and_inert(change):
    values = {"action": "write_binary", **AGENT, "expected_name": "Ejemplo",
              "skill_id": "skill_" + "a" * 32, "expected_revision": 1, "expected_sha256": "b" * 64,
              "path": "assets/test.bin", "content_base64": "YQ==", "expected_resource_sha256": None}
    validate_workshop(values)
    with pytest.raises(ValueError):
        validate_workshop({**values, **change})


async def test_workshop_binary_signed_lifecycle_omits_payload_and_requires_fresh_decisions(
        product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    path = "recursos/prueba.bin"
    value, _ = await _apply(client, peer, ref, "create", text=MANIFEST.replace(PATH, path))
    created = model_tool_output(value)["skill"]
    payload = b"\x00\xffJARVIS_DATOS_BINARIOS_6619"
    digest = hashlib.sha256(payload).hexdigest()
    encoded = base64.b64encode(payload).decode()
    fields = {**_selector(created), "path": path, "content_base64": encoded,
              "content_sha256": digest, "expected_resource_sha256": None}
    _, run, card = await _start(client, peer, ref, {"action": "write_binary", **AGENT, **fields})
    assert card["arguments"]["content_base64"] == encoded
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"]}
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**decision, "allow": True, "remember": "session"})
    assert (await client.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(client, ref, run))["error"] == "approval_denied"
    assert service.skills.get("jarvis", created["skill_id"]).record.revision == 1
    write, receipt = await _apply(client, peer, ref, "write_binary", **fields)
    result = model_tool_output(write)
    first = result["skill"]
    assert first["revision"] == 2 and not first["enabled"] and not result["executed_code"]
    assert result["resource_sha256"] == digest and result["resource_bytes"] == len(payload)
    assert digest in receipt["action_receipts"][0]["output"]
    assert encoded not in json.dumps([receipt, write])
    view, receipt = await _apply(client, peer, ref, "view", **_selector(first), path=path)
    assert model_tool_output(view)["resource"] == {
        "path": path, "binary": True, "bytes": len(payload), "sha256": digest, "text": None,
    }
    assert encoded not in json.dumps([receipt, view])
    stale, _ = await _apply(client, peer, ref, "write_binary", **fields)
    assert not stale["success"]
    replacement = {**_selector(first), "path": path, "content_base64": "YWJj"}
    wrong, _ = await _apply(client, peer, ref, "write_binary", **replacement,
                            expected_resource_sha256="0" * 64)
    assert not wrong["success"]
    changed, _ = await _apply(client, peer, ref, "write_binary", **replacement,
                              expected_resource_sha256=digest)
    second = model_tool_output(changed)["skill"]
    assert second["revision"] == 3 and not second["enabled"]
    view, _ = await _apply(client, peer, ref, "view", **_selector(second), path=path)
    assert model_tool_output(view)["resource"]["text"] is None
    rolled = (await client.call("skills.rollback", {
        **_native_selector(second), "target_revision": first["revision"],
    }))["skill"]
    assert rolled["revision"] == 4 and not rolled["enabled"]
    checked = await client.call("skills.resource", {**_native_selector(rolled), "path": path})
    assert checked["resource"] == {"path": path, "content_base64": encoded, "sha256": digest,
                                   "bytes": len(payload), "binary": True}
    assert service.skills.context("jarvis").records == ()


def test_workshop_add_requires_a_new_path_and_excludes_replacement_fields():
    selector = {**AGENT, "expected_name": "Taller", "skill_id": "skill_" + "a" * 32,
                "expected_revision": 1, "expected_sha256": "b" * 64}
    text = {"action": "add_file", **selector, "path": "examples/nueva.md", "text": ""}
    binary = {"action": "add_binary", **selector, "path": "assets/nuevo.bin",
              "content_base64": "YQ=="}
    for request in (text, binary):
        validate_workshop(request)
        for change in ({"expected_resource_sha256": None}, {"expected_resource_sha256": "a" * 64},
                       {"enabled": True}, {"path": "SKILL.md"}, {"path": "assets/../otro.bin"}):
            with pytest.raises(ValueError):
                validate_workshop({**request, **change})
    validate_workshop({**text, "text": "é" * 4000})
    for invalid in ({**text, "text": "é" * 4001}, {**text, "path": binary["path"]},
                    {**binary, "path": text["path"]}, {**binary, "content_sha256": "0" * 64},
                    {**binary, "text": ""}, {**text, "content_base64": "YQ=="}):
        with pytest.raises(ValueError):
            validate_workshop(invalid)


@pytest.mark.parametrize(("action", "path", "raw"), [
    ("add_file", "references/guias/nueva.md", "NOTA_PRIVADA_ÁMBAR_731".encode()),
    ("add_binary", "assets/datos/prueba.bin", b"\x00\xffDATOS_PRIVADOS_731"),
])
async def test_workshop_signed_add_reviews_new_declaration_and_bytes_together(
        product_connection, action, path, raw):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref, other = await new_session(client), await new_session(client)
    value, _ = await _apply(client, peer, ref, "create", text=MANIFEST)
    created = model_tool_output(value)["skill"]
    live = (await client.call("skills.enable", {
        **_native_selector(created), "enabled": True,
    }))["skill"]
    assert live["enabled"]
    before = await client.call("skills.versions", _native_selector(live))
    digest = hashlib.sha256(raw).hexdigest()
    encoded = base64.b64encode(raw).decode()
    payload = ({"text": raw.decode()} if action == "add_file" else
               {"content_base64": encoded, "content_sha256": digest})
    fields = {**_selector(live), "path": path, **payload}
    _, run, card = await _start(client, peer, ref, {"action": action, **AGENT, **fields})
    assert not (await decide(client, other, card))["accepted"]
    decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"]}
    assert (await client.call("approvals.decide", {**decision, "allow": False}))["accepted"]
    assert (await settle(client, ref, run))["error"] == "approval_denied"
    assert not (await decide(client, ref, card))["accepted"]
    assert await client.call("skills.versions", _native_selector(live)) == before
    assert service.skills.get("jarvis", live["skill_id"]).text == MANIFEST

    value, receipt = await _apply(client, peer, ref, action, **fields)
    result = model_tool_output(value)
    added = result["skill"]
    assert added["revision"] == live["revision"] + 1 and added["sha256"] != live["sha256"]
    assert not added["enabled"] and service.skills.context("jarvis").records == ()
    assert result["action"] == action and result["path"] == path
    assert result["resource_sha256"] == digest and result["resource_bytes"] == len(raw)
    assert result["applies"] == "next_run" and not result["executed_code"]
    assert digest in receipt["action_receipts"][0]["output"]
    assert payload.get("text", encoded) not in json.dumps([receipt, value], ensure_ascii=False)
    native = _native_selector(added)
    resource = (await client.call("skills.resource", {**native, "path": path}))["resource"]
    assert resource["content_base64"] == encoded and resource["sha256"] == digest
    versions = await client.call("skills.versions", native)
    stale, rejected = await _apply(client, peer, ref, action, **fields)
    assert not stale["success"]
    assert rejected["action_receipts"][0]["error"] == "scoped_tool_skill_changed"
    assert await client.call("skills.versions", native) == versions

    enabled = (await client.call("skills.enable", {**native, "enabled": True}))["skill"]
    assert enabled["enabled"] and enabled["revision"] == added["revision"] + 1
    rolled = (await client.call("skills.rollback", {
        **_native_selector(enabled), "target_revision": live["revision"],
    }))["skill"]
    assert not rolled["enabled"] and rolled["sha256"] == live["sha256"]
    assert service.skills.get("jarvis", rolled["skill_id"]).text == MANIFEST
    with pytest.raises(RpcError):
        await client.call("skills.resource", {**_native_selector(rolled), "path": path})


def test_workshop_patch_and_version_selectors_reject_mixed_or_ambiguous_arguments():
    selector = {**AGENT, "expected_name": "Taller", "skill_id": "skill_" + "a" * 32,
                "expected_revision": 3, "expected_sha256": "b" * 64}
    view = {"action": "view", **selector, "version": 2}
    versions = {"action": "versions", **selector}
    patch = {"action": "patch", **selector, "old_text": " ", "new_text": ""}
    resource = {**patch, "path": PATH, "expected_resource_sha256": "c" * 64}
    for args in (view, {**view, "path": PATH}, versions, patch, resource,
                 {**patch, "old_text": "é" * 2000, "new_text": " " * 4000}):
        validate_workshop(args)
    invalid = [
        *({**view, "version": value} for value in (None, True, 0, -1, 1.0, "1", 3, 4)),
        {**versions, "path": PATH}, {**versions, "version": 1},
        {**view, "expected_resource_sha256": "c" * 64},
        {**patch, "version": 1}, {**patch, "text": MANIFEST}, {**patch, "enabled": True},
        {**patch, "old_text": ""}, {**patch, "new_text": " "},
        {**patch, "path": PATH}, {**patch, "expected_resource_sha256": "c" * 64},
        {**resource, "expected_resource_sha256": None}, {**resource, "path": "SKILL.md"},
        {**resource, "path": "assets/ejemplo.bin"}, {**resource, "path": "../archivo.md"},
    ]
    for key in ("old_text", "new_text"):
        invalid.append({field: value for field, value in patch.items() if field != key})
        invalid.extend({**patch, key: value} for value in (None, 1, "\0", "é" * 2000 + "a"))
    for args in invalid:
        with pytest.raises(ValueError):
            validate_workshop(args)


async def test_workshop_signed_patches_preserve_exact_versions_and_omit_private_text(
        product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    original = MANIFEST.replace("\n---\n", "\nversion: 1.2.3\n---\n")
    previous = "1.2.3\n---\nMARCADOR_MANIFIESTO_PRIVADO"
    replacement = "1.2.4\n---\nMARCADOR_NUEVO_PRIVADO"
    updated = original.replace(previous, replacement)
    created, _ = await _apply(client, peer, ref, "create", text=original)
    first = model_tool_output(created)["skill"]
    literal = "[x]*.PRIVADO"
    body = f"línea uno\n{literal}  línea dos\n"
    write, _ = await _apply(client, peer, ref, "write_file", **_selector(first),
                            path=PATH, text=body, expected_resource_sha256=None)
    second = model_tool_output(write)["skill"]
    patch, receipt = await _apply(client, peer, ref, "patch", **_selector(second),
                                  old_text=previous, new_text=replacement)
    third = {**second, "revision": 3, "sha256": hashlib.sha256(updated.encode()).hexdigest()}
    assert model_tool_output(patch) == {
        "action": "patch", "applies": "next_run", "executed_code": False, "skill": third,
    }
    private = json.dumps([patch, receipt["action_receipts"]])
    for key in ("old_text", "new_text", "MARCADOR_MANIFIESTO_PRIVADO", "MARCADOR_NUEVO_PRIVADO"):
        assert key not in private
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        "action": "patch", "skill_id": third["skill_id"], "revision": 3, "sha256": third["sha256"],
    }
    await _check_resource(client, third, body)

    # Treat punctuation literally and preserve the spaces and final newline around the deletion.
    result = body.replace(literal, "")
    patch, receipt = await _apply(
        client, peer, ref, "patch", **_selector(third), path=PATH,
        expected_resource_sha256=hashlib.sha256(body.encode()).hexdigest(),
        old_text=literal, new_text="",
    )
    fourth = {**third, "revision": 4}
    assert model_tool_output(patch) == {
        "action": "patch", "applies": "next_run", "executed_code": False, "skill": fourth,
        "path": PATH, "resource_sha256": hashlib.sha256(result.encode()).hexdigest(),
    }
    audit = json.loads(receipt["action_receipts"][0]["output"])
    assert audit == {"action": "patch", "skill_id": fourth["skill_id"],
                     "revision": 4, "sha256": fourth["sha256"],
                     "resource_sha256": hashlib.sha256(result.encode()).hexdigest()}
    assert literal not in json.dumps([patch, receipt["action_receipts"]])
    await _check_resource(client, fourth, result)

    native = await client.call("skills.versions", _native_selector(fourth))
    versions, receipt = await _apply(client, peer, ref, "versions", **_selector(fourth))
    current = {"skill_id": fourth["skill_id"], "revision": 4, "sha256": fourth["sha256"]}
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        **current, "action": "versions", "revisions": [4, 3, 2, 1],
    }
    rows = native["versions"]
    assert model_tool_output(versions) == {
        "action": "versions", "skill": fourth, "versions": rows,
    }
    assert rows == [
        {"revision": revision, "sha256": skill["sha256"], "version": version,
         "current": revision == 4, "resources_count": int(revision > 1)}
        for revision, skill, version in (
            (4, fourth, "1.2.4"), (3, third, "1.2.4"), (2, second, "1.2.3"), (1, first, "1.2.3"))
    ]
    history = {**_selector(fourth), "version": 2}
    viewed, receipt = await _apply(client, peer, ref, "view", **history)
    assert model_tool_output(viewed) == {
        "action": "view", "skill": fourth, "version": rows[2], "text": original,
    }
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        **current, "action": "view", "read_revision": 2, "read_sha256": second["sha256"],
    }
    assert "MARCADOR_MANIFIESTO_PRIVADO" not in json.dumps(receipt["action_receipts"])
    viewed, receipt = await _apply(client, peer, ref, "view", **history, path=PATH)
    assert model_tool_output(viewed) == {
        "action": "view", "skill": fourth, "version": rows[2],
        "resource": {"path": PATH, "text": body, "bytes": len(body.encode()),
                     "sha256": hashlib.sha256(body.encode()).hexdigest()},
    }
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        **current, "action": "view", "read_revision": 2, "read_sha256": second["sha256"],
        "resource_sha256": hashlib.sha256(body.encode()).hexdigest(),
    }
    assert literal not in json.dumps(receipt["action_receipts"])
    missing, _ = await _apply(client, peer, ref, "view", **_selector(fourth),
                              version=1, path=PATH)
    assert model_tool_output(missing)["resource"]["sha256"] is None
    assert await client.call("skills.versions", _native_selector(fourth)) == native
    await _check_resource(client, fourth, result)
    assert service.skills.context("jarvis").records == ()

    retired = (await client.call("skills.retire_version", {
        **_native_selector(fourth), "target_revision": 2,
    }))["skill"]
    gone, _ = await _apply(client, peer, ref, "view", **_selector(retired), version=2, path=PATH)
    assert not gone["success"] and literal not in json.dumps(gone)


async def test_workshop_patch_conflicts_do_not_create_a_version_or_touch_other_resources(
        product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    created, _ = await _apply(client, peer, ref, "create", text=MANIFEST)
    first = model_tool_output(created)["skill"]
    text = "ababa\n"
    written, _ = await _apply(client, peer, ref, "write_file", **_selector(first),
                              path=PATH, text=text, expected_resource_sha256=None)
    skill = model_tool_output(written)["skill"]
    resource = {"path": PATH, "expected_resource_sha256": hashlib.sha256(text.encode()).hexdigest()}
    before = await client.call("skills.versions", _native_selector(skill))
    for change, code in [
        ({**resource, "old_text": "aba", "new_text": "x"}, "skill_patch_ambiguous"),
        ({**resource, "old_text": "ausente", "new_text": "x"}, "skill_patch_not_found"),
        ({**resource, "expected_resource_sha256": "0" * 64, "old_text": "bab", "new_text": "x"},
         "skill_resource_revision_conflict"),
        ({**resource, "path": "references/ajeno.md", "old_text": "bab", "new_text": "x"},
         "skill_resource_not_declared"),
        ({"old_text": PATH, "new_text": "references/ajeno.md"},
         "skill_resource_change_requires_owner_editor"),
        ({"old_text": "Taller sintético", "new_text": "Otro nombre"},
         "skill_name_change_requires_owner_editor"),
        ({"old_text": "MARCADOR_MANIFIESTO_PRIVADO", "new_text": ""}, "skill_text_invalid"),
    ]:
        rejected, receipt = await _apply(client, peer, ref, "patch", **_selector(skill), **change)
        assert not rejected["success"]
        assert receipt["action_receipts"][0]["error"] == code
        assert receipt["action_receipts"][0]["effect_status"] == "known"
    assert await client.call("skills.versions", _native_selector(skill)) == before
    await _check_resource(client, skill, text)


async def test_workshop_versions_and_patch_are_bound_to_approval_chat_and_current_revision(
        product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref, other = await new_session(client), await new_session(client)
    value, _ = await _apply(client, peer, ref, "create", text=MANIFEST)
    first = model_tool_output(value)["skill"]
    written, _ = await _apply(client, peer, ref, "write_file", **_selector(first),
                              path=PATH, text="PRIVADO", expected_resource_sha256=None)
    second = model_tool_output(written)["skill"]
    edits = {"action": "patch", "old_text": "MARCADOR_MANIFIESTO_PRIVADO", "new_text": "CAMBIO"}
    operations = [{"action": "versions"}, {"action": "view", "version": 1}, edits]
    for fields in operations:
        _, run, card = await _start(client, peer, ref, {**AGENT, **_selector(second), **fields})
        assert not (await decide(client, other, card))["accepted"]
        decision = {**ref, "approval_id": card["approval_id"], "digest": card["digest"]}
        with pytest.raises(RpcError, match="aprobación nueva"):
            await client.call("approvals.decide",
                              {**decision, "allow": True, "remember": "session"})
        assert (await client.call("approvals.decide", {**decision, "allow": False}))["accepted"]
        assert (await settle(client, ref, run))["error"] == "approval_denied"
        assert not (await decide(client, ref, card))["accepted"]
    before = await client.call("skills.versions", _native_selector(second))
    other_agent = service.agent_profiles.create("Otro agente del taller")
    for fields in operations:
        message, run, card = await _start(client, peer, ref, {
            **AGENT, **_selector(second), **fields, "agent_id": other_agent.agent_id,
        })
        assert (await decide(client, ref, card))["accepted"]
        result = await settle(client, ref, run)
        assert result["action_receipts"][0]["error"] == "skill_workshop_agent_unavailable"
        assert not peer.scoped_outputs[message][0]["success"]
    assert await client.call("skills.versions", _native_selector(second)) == before

    # A resource-only revision leaves the manifest hash unchanged during review.
    message, run, card = await _start(client, peer, ref, {**AGENT, **_selector(second), **edits})
    updated = service.skills.write_workshop_resource(
        **_native_selector(second), path=PATH, text="NUEVO",
        expected_resource_sha256=hashlib.sha256(b"PRIVADO").hexdigest(),
        assert_current=lambda: None,
    )
    assert updated.sha256 == second["sha256"] and updated.revision == 3
    assert (await decide(client, ref, card))["accepted"]
    result = await settle(client, ref, run)
    assert result["action_receipts"][0]["error"] == "scoped_tool_skill_changed"
    assert not peer.scoped_outputs[message][0]["success"]
    for fields in operations[:2]:
        stale, _ = await _apply(client, peer, ref, **_selector(second), **fields)
        assert not stale["success"]
    await _check_resource(client, {**second, "revision": 3}, "NUEVO")
    assert service.skills.context("jarvis").records == ()


@pytest.mark.parametrize("binary", [False, True])
async def test_workshop_receipts_retain_a_maximum_path_and_both_hashes_without_payloads(
        product_connection, binary):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    description = "DESCRIPCION_PRIVADA_" + "á" * 140
    manifest = MANIFEST.replace("Prueba de cambios locales", description)
    created, _ = await _apply(client, peer, ref, "create", text=manifest)
    first = model_tool_output(created)["skill"]
    prefix = 'assets/prueba/"' if binary else 'references/guía/"'
    suffix = '".bin' if binary else '".txt'
    prefix += "ñ/" * 12
    path = prefix + "x" * (512 - len((prefix + suffix).encode())) + suffix
    assert len(path.encode()) == 512
    raw = b"\x00\xffDATO_PRIVADO" if binary else b"CONTENIDO_PRIVADO"
    digest = hashlib.sha256(raw).hexdigest()
    encoded = base64.b64encode(raw).decode()
    value = ({"content_base64": encoded, "content_sha256": digest}
             if binary else {"text": raw.decode()})
    action = "add_binary" if binary else "add_file"
    added, run = await _apply(client, peer, ref, action, **_selector(first), path=path, **value)
    second = model_tool_output(added)["skill"]
    assert second["revision"] == 2 and not second["enabled"]
    viewed, read = await _apply(client, peer, ref, "view", **_selector(second), path=path)
    assert model_tool_output(viewed)["resource"]["sha256"] == digest
    for operation, row, reply in ((action, run, added), ("view", read, viewed)):
        [receipt] = row["action_receipts"]
        raw_output = json.loads(reply["contentItems"][0]["text"])["output"].encode()
        assert receipt["output_sha256"] == hashlib.sha256(raw_output).hexdigest()
        assert receipt["output_bytes"] == len(raw_output)
        assert receipt["verified"] and receipt["output_truncated"]
        assert len(receipt["output"].encode()) <= 4096
        assert "DESCRIPCION_PRIVADA" not in receipt["output"] and "PRIVADO" not in receipt["output"]
        assert encoded not in receipt["output"]
        audit = json.loads(receipt["output"])
        assert audit["action"] == operation
        assert audit["skill"]["skill_id"] == first["skill_id"]
        assert audit["skill"]["revision"] == 2 and audit["skill"]["sha256"] == second["sha256"]
        if operation == "view":
            assert audit["resource"]["path"] == path and audit["resource"]["sha256"] == digest
            assert audit["resource"]["bytes"] == len(raw) and "text" not in audit["resource"]
        else:
            assert audit["path"] == path and audit["resource_sha256"] == digest
            assert audit["resource_bytes"] == len(raw) and not audit["executed_code"]
        events = (await client.call("events.poll", {**ref, "run_id": row["run_id"]}))["events"]
        completed = [e["payload"]["receipt"] for e in events if e["kind"] == "tool.completed"]
        assert completed == [receipt]


async def test_legacy_workshop_receipt_survives_json_escaping_and_a_full_turn(product_connection):
    service, *_ = product_connection
    # A previously declared path may use characters excluded from new additions.
    path = "assets/" + "\x01" * 500 + "a.txt"
    assert len(path.encode()) == 512
    payload = {
        "action": "view",
        "skill": {"skill_id": "skill_" + "a" * 32, "agent_id": "jarvis",
                  "revision": 2, "sha256": "b" * 64, "enabled": False, "archived": False,
                  "name": "NOMBRE_PRIVADO", "description": "DESCRIPCION_PRIVADA"},
        "resource": {"path": path, "sha256": "c" * 64, "bytes": 7, "text": "PRIVADO"},
    }
    receipts = [
        service._receipt(ToolResult("skill_workshop", True, True, output=json.dumps(payload),
                                    operation_id=uuid4().hex))
        for _ in range(32)
    ]
    snapshot = service.store._json({"action_receipts": receipts})
    assert "PRIVAD" not in snapshot
    for receipt in json.loads(snapshot)["action_receipts"]:
        assert json.loads(receipt["output"])["resource"]["path"] == path
