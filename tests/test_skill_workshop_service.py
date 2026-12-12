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
