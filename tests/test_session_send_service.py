"""Signed IPC, actual runtime and a synthetic provider for sessions_send."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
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

from jarvis_core.codex import CodexClient
from jarvis_core.state import SessionRef
from jarvis_core.tools import ToolError

__all__ = ["product_connection"]


async def _start(client, peer, origin, arguments):
    message = "envío sintético " + uuid4().hex
    peer.scoped_calls[message] = [("sessions_send", arguments)]
    run_id = (await client.call("runs.start", {**origin, "message": message}))["run_id"]
    approval = await pending_approval(client, origin, run_id)
    assert approval["tool_name"] == "sessions_send" and approval["arguments"] == arguments
    return message, run_id, approval


async def _run(client, peer, origin, arguments):
    message, run, approval = await _start(client, peer, origin, arguments)
    assert (await decide(client, origin, approval))["accepted"]
    receipt = await settle(client, origin, run)
    return receipt, peer.scoped_outputs.get(message, [None])[0]


async def _inspect(client, peer, origin, ref, title="Destino sintético"):
    _, result = await _run(client, peer, origin, {
        "mode": "inspect", "session_id": ref["session_id"], "expected_title": title,
    })
    return model_tool_output(result)


def _link(value):
    return {key: value[key] for key in ("source_run_id", "send_id")}


async def test_signed_followup_and_one_use_resume_return_only_the_linked_result(
        product_connection, monkeypatch):
    service, client, peer, *_ = product_connection
    await initialize(client)
    origin = await new_session(client, title="Origen sintético")
    dest = await new_session(client, title="Destino sintético")
    third = await new_session(client, title="Otro origen")
    service.store.append_message(SessionRef(dest["session_id"]), "user", "HISTORIAL_DESTINO")
    service.store.append_message(SessionRef(origin["session_id"]), "user", "HISTORIAL_ORIGEN")
    calls = []
    original_chat = peer.chat

    async def chat(message, **options):
        if message in {"mensaje primero", "mensaje sucesor"}:
            calls.append((message, options["tool_specs"], options["thread_id"], options["history"]))
            thread = options["thread_id"] or "turno-destino-sintetico"
            if options["thread_id"] is None:
                options["on_thread"](thread)
            return {"thread_id": thread, "answer": "RESPUESTA_DESTINO " + message}
        return await original_chat(message, **options)

    monkeypatch.setattr(peer, "chat", chat)
    selector = (await _inspect(client, peer, origin, dest))["target"]
    first_request = {"mode": "followup", "target": selector, "message": "mensaje primero",
                     "timeout_seconds": 5}
    receipt, output = await _run(client, peer, origin, first_request)
    first = model_tool_output(output)
    assert first["status"] == "completed" and first["reply"] == "RESPUESTA_DESTINO mensaje primero"
    assert first["target_run_id"] == first["send_id"]
    assert first["source_run_id"] == receipt["run_id"]
    assert "RESPUESTA_DESTINO" not in receipt["action_receipts"][0]["output"]
    assert first["reply_source"] == "destination_model" and first["permits_replay"] is False
    assert calls[0][:3] == ("mensaje primero", [], None)
    assert "HISTORIAL_DESTINO" in json.dumps(calls[0][3])
    assert "HISTORIAL_ORIGEN" not in json.dumps(calls)
    target_run = await client.call("runs.get", {**dest, "run_id": first["target_run_id"]})
    assert target_run["run"]["answer"] == first["reply"]
    origin_messages = (await client.call("sessions.messages", origin))["messages"]
    assert "mensaje primero" not in {row["text"] for row in origin_messages}
    events = (await client.call("events.poll", {**origin, "run_id": receipt["run_id"]}))["events"]
    [intent] = [event["payload"] for event in events if event["kind"] == "session_send.intent"]
    assert intent == {"send_id": first["send_id"], "mode": "followup"}

    _, result = await _run(client, peer, origin, {"mode": "status", **_link(first)})
    assert model_tool_output(result)["reply"] == first["reply"]
    _, forbidden = await _run(client, peer, third, {"mode": "status", **_link(first)})
    assert not forbidden["success"] and first["reply"] not in json.dumps(forbidden)

    resume = {**first_request, **_link(first), "mode": "resume", "message": "mensaje sucesor"}
    _, output = await _run(client, peer, origin, resume)
    second = model_tool_output(output)
    assert second["reply"] == "RESPUESTA_DESTINO mensaje sucesor"
    assert second["target_run_id"] != first["target_run_id"]
    assert calls[1][:3] == ("mensaje sucesor", [], "turno-destino-sintetico")
    _, replay = await _run(client, peer, origin, resume)
    assert not replay["success"] and len(calls) == 2


async def test_signed_steer_returns_ack_without_cancelling_active_destination(
        product_connection, monkeypatch):
    _, client, peer, *_ = product_connection
    await initialize(client)
    origin = await new_session(client)
    dest = await new_session(client, title="Destino sintético")
    active, release = asyncio.Event(), asyncio.Event()
    original_chat = peer.chat
    steers = []

    async def chat(message, **options):
        if message == "turno activo":
            options["on_thread"]("destino-activo")
            active.set()
            await release.wait()
            return {"thread_id": "destino-activo", "answer": "Respuesta del turno preexistente"}
        return await original_chat(message, **options)

    async def steer(thread, turn, message, *, request_id):
        steers.append((thread, turn, message, request_id))
        return {"turn_id": turn, "accepted": True}

    def active_turn(thread):
        return "turno-activo-exacto" if thread == "destino-activo" and active.is_set() else None

    monkeypatch.setattr(peer, "chat", chat)
    monkeypatch.setattr(peer, "steer", steer, raising=False)
    monkeypatch.setattr(peer, "active_turn_id", active_turn, raising=False)
    dest_run = (await client.call("runs.start", {**dest, "message": "turno activo"}))["run_id"]
    try:
        await asyncio.wait_for(active.wait(), 5)
        inspected = await _inspect(client, peer, origin, dest)
        assert inspected["active_run_id"] == dest_run
        steer_args = {"mode": "steer", "target": inspected["target"], "expected_run_id": dest_run,
                      "message": "corrección exacta", "timeout_seconds": 1}
        _, refused = await _run(client, peer, origin,
                                {**steer_args, "expected_run_id": uuid4().hex})
        assert not refused["success"] and steers == []
        _, ack = await _run(client, peer, origin, steer_args)
        value = model_tool_output(ack)
        assert steers == [("destino-activo", "turno-activo-exacto", "corrección exacta",
                           value["send_id"])]
        assert value["status"] == value["steering_status"] == "accepted"
        assert "reply" not in value and value["reply_attributed_to_steering"] is False
        target_status = await client.call("runs.get", {**dest, "run_id": dest_run})
        assert target_status["run"]["status"] == "running"
    finally:
        release.set()
    assert (await settle(client, dest, dest_run))["status"] == "completed"
    _, correlated = await _run(client, peer, origin, {"mode": "status", **_link(value)})
    observed = model_tool_output(correlated)
    assert observed["reply"] == "Respuesta del turno preexistente"
    assert observed["reply_attributed_to_steering"] is False and len(steers) == 1


@pytest.mark.parametrize("withdraw", ["timeout", "cancel", "revoke"])
async def test_signed_send_withdrawal_cancels_only_owned_run_and_retains_uncertainty(
        product_connection, monkeypatch, withdraw):
    service, client, peer, *_ = product_connection
    await initialize(client)
    origin = await new_session(client)
    dest = await new_session(client, title="Destino sintético")
    active, released = asyncio.Event(), asyncio.Event()
    original_chat = peer.chat

    async def chat(message, **options):
        if message == "turno enlazado lento":
            options["on_thread"]("destino-lento")
            active.set()
            try:
                await asyncio.Event().wait()
            finally:
                released.set()
        return await original_chat(message, **options)

    monkeypatch.setattr(peer, "chat", chat)
    selector = (await _inspect(client, peer, origin, dest))["target"]
    _, run, approval = await _start(client, peer, origin, {
        "mode": "followup", "target": selector, "message": "turno enlazado lento",
        "timeout_seconds": 1 if withdraw == "timeout" else 10,
    })
    assert (await decide(client, origin, approval))["accepted"]
    await asyncio.wait_for(active.wait(), 5)
    if withdraw == "cancel":
        assert (await client.call("runs.cancel", {**origin, "run_id": run}))["accepted"]
    elif withdraw == "revoke":
        await client.call("approvals.revoke", origin)
    result = await settle(client, origin, run)
    await asyncio.wait_for(released.wait(), 5)
    receipt = result["action_receipts"][0]
    assert receipt["effect_status"] == "unknown"
    reference = json.loads(receipt["output"])
    assert reference["permits_replay"] is False
    target_status = await settle(client, dest, reference["target_run_id"])
    assert target_status["status"] in {"cancelled", "failed"}
    ledger = service.store.session_send_record(
        SessionRef(origin["session_id"]), run, reference["send_id"])
    assert ledger["receipt"]["status"] == "unknown"
    _, status = await _run(client, peer, origin, {"mode": "status", **_link(reference)})
    assert model_tool_output(status)["status"] == "unknown"
    assert len((await client.call("sessions.messages", dest))["runs"]) == 1


async def test_denied_and_stale_destination_reviews_do_not_record_or_dispatch(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    origin = await new_session(client)
    dest = await new_session(client, title="Destino sintético")
    selector = (await _inspect(client, peer, origin, dest))["target"]
    arguments = {"mode": "followup", "target": selector, "message": "NO_DESPACHAR",
                 "timeout_seconds": 5}
    _, run, approval = await _start(client, peer, origin, arguments)
    denied = {**origin, "approval_id": approval["approval_id"], "digest": approval["digest"],
              "allow": False}
    assert (await client.call("approvals.decide", denied))["accepted"]
    assert (await settle(client, origin, run))["error"] == "approval_denied"
    message, run, approval = await _start(client, peer, origin, arguments)
    await client.call("sessions.update", {**dest, "title": "Destino actualizado"})
    assert (await decide(client, origin, approval))["accepted"]
    result = await settle(client, origin, run)
    assert not peer.scoped_outputs[message][0]["success"]
    assert result["action_receipts"][0]["error"] == "session_send_target_unavailable"
    for event in (await client.call("events.poll", {**origin, "run_id": run}))["events"]:
        assert event["kind"] != "session_send.intent"
    assert (await client.call("sessions.messages", dest))["runs"] == []
    assert not any(call["message"] == "NO_DESPACHAR" for call in peer.calls)


@pytest.mark.parametrize("method", ["turn/steer", "thread/start", "turn/start"])
async def test_sessions_send_checks_revocation_inside_codex_write_lock(
        product_connection, monkeypatch, method):
    service, _, _, root, *_ = product_connection
    provider = CodexClient(Path("/bin/false"), root / "provider-guard")
    writes = []
    revoked = False

    async def drain():
        pass

    def guard():
        if revoked:
            raise ToolError("session_send_revoked_at_wire_cut")

    provider._process = SimpleNamespace(returncode=None,
                                        stdin=SimpleNamespace(write=writes.append, drain=drain))
    provider.before_io = service._provider_io
    provider_epoch = service._provider_context.set(service.provider_choice.epoch())
    run_id = uuid4().hex
    steer = service._provider_steer_guard.set(guard if method == "turn/steer" else None)
    memory = service._memory_run_id.set(run_id if method != "turn/steer" else None)
    if method != "turn/steer":
        service.session_sends.linked_runs.add(run_id)
        monkeypatch.setattr(service, "_assert_run_client", lambda current: guard())
    try:
        async with provider._write_lock:
            task = asyncio.create_task(provider._write({"id": 1, "method": method, "params": {}}))
            await asyncio.sleep(0)
            assert not task.done() and writes == []
            revoked = True
        with pytest.raises(ToolError, match="revoked_at_wire_cut"):
            await task
        assert writes == []
    finally:
        service.session_sends.linked_runs.discard(run_id)
        service._provider_steer_guard.reset(steer)
        service._memory_run_id.reset(memory)
        service._provider_context.reset(provider_epoch)
