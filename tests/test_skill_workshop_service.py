"""Signed IPC and a synthetic model for the skill workshop lifecycle."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest
from test_product_service import (
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    product_connection,
    settle,
)

from jarvis_core.private_json import PrivateJsonError
from jarvis_core.protocol import RpcError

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


async def test_workshop_creates_edits_archives_restores_and_keeps_resource_versions(
        product_connection):
    service, client, peer, *_ = product_connection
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
    changed, _ = await _apply(client, peer, ref, "write_file", **_selector(edited), path=PATH,
                              text="segunda versión", expected_resource_sha256=original_hash)
    newest = model_tool_output(changed)["skill"]

    archived, _ = await _apply(client, peer, ref, "archive", **_selector(newest))
    parked = model_tool_output(archived)["skill"]
    assert parked["archived"] and not parked["enabled"] and parked["revision"] == 4
    listing, receipt = await _apply(client, peer, ref, "list", query="taller")
    assert model_tool_output(listing)["skills"] == [parked]
    assert json.loads(receipt["action_receipts"][0]["output"]) == {
        "action": "list", "skill_count": 1,
    }
    with pytest.raises(RpcError):
        await client.call("skills.enable", {**_native_selector(parked), "enabled": True})
    restored, _ = await _apply(client, peer, ref, "restore", **_selector(parked))
    live = model_tool_output(restored)["skill"]
    assert (live["archived"], live["enabled"], live["revision"]) == (False, False, 5)
    rolled = (await client.call("skills.rollback", {
        **_native_selector(live), "target_revision": 2,
    }))["skill"]
    contents, _ = await _apply(client, peer, ref, "view", **_selector(rolled), path=PATH)
    assert model_tool_output(contents)["resource"]["text"] == body
    native_parked = (await client.call("skills.archive", _native_selector(rolled)))["skill"]
    native_live = (await client.call("skills.restore", _native_selector(native_parked)))["skill"]
    assert native_parked["archived"] and not native_live["archived"] and not native_live["enabled"]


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
