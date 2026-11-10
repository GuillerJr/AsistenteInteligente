"""Signed handoff and successor through the live Jarvis runtime with a synthetic peer."""

import asyncio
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

from jarvis_core.protocol import RpcError
from jarvis_core.state import SessionRef

__all__ = ["product_connection"]


async def _approved(client, peer, ref, arguments):
    prompt = "control sintético " + uuid4().hex
    peer.scoped_calls[prompt] = [("sessions_yield", arguments)]
    run_id = (await client.call("runs.start", {**ref, "message": prompt}))["run_id"]
    review = await pending_approval(client, ref, run_id)
    assert review["tool_name"] == "sessions_yield" and review["arguments"] == arguments
    assert (await decide(client, ref, review))["accepted"]
    return await settle(client, ref, run_id), peer.scoped_outputs.get(prompt, [None])[0]


async def _inspect(client, peer, ref, other, title):
    _, output = await _approved(client, peer, ref, {"mode": "inspect",
        "session_id": other["session_id"], "expected_title": title})
    return model_tool_output(output)["target"]


async def _setup(product_connection, monkeypatch, *, confirmed=True):
    service, client, peer, *_ = product_connection
    await initialize(client)
    source = await new_session(client, title="Origen sintético")
    controller = await new_session(client, title="Controlador sintético")
    fixture = {"before_interrupt": asyncio.Event(), "release": asyncio.Event(),
               "yield_args": None, "successor_calls": [], "unexpected_followthrough": False}
    original_chat = peer.chat
    monkeypatch.setattr(peer, "supports_turn_handoff", True, raising=False)

    async def chat(message, *, on_interrupt_settled, **options):
        if message == "trabajo pendiente del origen":
            if options["thread_id"] is None:
                options["on_thread"]("hilo-que-cede")
            try:
                await options["on_tool_call"]("sessions_yield", fixture["yield_args"])
                fixture["unexpected_followthrough"] = True
                return {"thread_id": "hilo-que-cede", "answer": "RESPUESTA INCORRECTA"}
            except asyncio.CancelledError:
                fixture["before_interrupt"].set()
                await fixture["release"].wait()
                if confirmed:
                    on_interrupt_settled()
                raise
        if message == "continuación exclusiva":
            fixture["successor_calls"].append(options)
            if options["thread_id"] is None:
                options["on_thread"]("hilo-sucesor-sintetico")
            return {"thread_id": "hilo-sucesor-sintetico", "answer": "RESULTADO_CORRELACIONADO"}
        return await original_chat(message, **options)

    monkeypatch.setattr(peer, "chat", chat)
    source_binding = await _inspect(client, peer, controller, source, "Origen sintético")
    controller_binding = await _inspect(client, peer, source, controller, "Controlador sintético")
    fixture["yield_args"] = {"mode": "yield", "controller": controller_binding,
                             "checkpoint": "CHECKPOINT_PRIVADO_4631", "expires_in_seconds": 120}
    return service, client, peer, source, controller, source_binding, fixture


async def _start_yield(client, source):
    result = await client.call("runs.start", {**source, "message": "trabajo pendiente del origen"})
    run_id = result["run_id"]
    approval = await pending_approval(client, source, run_id)
    assert approval["tool_name"] == "sessions_yield"
    return run_id, approval


async def test_signed_yield_waits_for_closure_then_resumes_once_with_frozen_source_context(
        product_connection, monkeypatch):
    service, client, peer, source, controller, source_binding, fixture = await _setup(
        product_connection, monkeypatch)
    source_ref = SessionRef(source["session_id"])
    service.store.append_message(source_ref, "user", "HISTORIAL_DEL_ORIGEN_247")
    service.store.append_message(SessionRef(controller["session_id"]), "user",
                                 "HISTORIAL_DEL_CONTROLADOR_726")
    run_id, review = await _start_yield(client, source)
    decision = {**source, "approval_id": review["approval_id"], "digest": review["digest"],
                "allow": True, "remember": "session"}
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", decision)
    assert (await decide(client, source, review))["accepted"]
    try:
        await asyncio.wait_for(fixture["before_interrupt"].wait(), 5)
        yield_id = service.session_yields.pending[run_id]["yield_id"]
        link = {"source": source_binding, "source_run_id": run_id, "yield_id": yield_id}
        _, pending = await _approved(client, peer, controller, {"mode": "status", **link})
        assert model_tool_output(pending)["status"] == "closing"
        resume = {"mode": "resume", **link, "message": "continuación exclusiva",
                  "timeout_seconds": 5}
        _, unavailable = await _approved(client, peer, controller, resume)
        assert not unavailable["success"] and fixture["successor_calls"] == []
    finally:
        fixture["release"].set()

    closed = await settle(client, source, run_id)
    assert closed["status"] == "completed" and closed["cleanup_confirmed"]
    assert closed["answer"] is None and closed["answer_source"] is None
    assert closed["turn_handoff"]["yield_id"] == yield_id
    assert closed["turn_handoff"]["controller_session_id"] == controller["session_id"]
    assert service.store.get_session(source_ref).provider_thread_id is None
    assert not fixture["unexpected_followthrough"]
    events = (await client.call("events.poll", {**source, "run_id": run_id}))["events"]
    assert "CHECKPOINT_PRIVADO" not in json.dumps(events)
    source_messages = (await client.call("sessions.messages", source))["messages"]
    assert {row["text"] for row in source_messages}.isdisjoint({
        "RESPUESTA INCORRECTA", "RESULTADO_CORRELACIONADO",
    })

    other = await new_session(client, title="Otro controlador")
    _, forbidden = await _approved(client, peer, other, {"mode": "status", **link})
    assert not forbidden["success"] and "CHECKPOINT_PRIVADO" not in json.dumps(forbidden)
    _, ready = await _approved(client, peer, controller, {"mode": "status", **link})
    assert model_tool_output(ready)["status"] == "ready"
    receipt, resumed = await _approved(client, peer, controller, resume)
    response = model_tool_output(resumed)
    assert response["reply"] == "RESULTADO_CORRELACIONADO"
    assert "RESULTADO_CORRELACIONADO" not in receipt["action_receipts"][0]["output"]
    [successor] = fixture["successor_calls"]
    assert successor["thread_id"] is None and successor["tool_specs"] == []
    context = json.dumps(successor["history"], ensure_ascii=False)
    for marker in ("HISTORIAL_DEL_ORIGEN_247", "trabajo pendiente del origen",
                   "CHECKPOINT_PRIVADO_4631"):
        assert marker in context
    assert "HISTORIAL_DEL_CONTROLADOR_726" not in context
    successor_receipt = await settle(client, source, response["successor_run_id"])
    assert successor_receipt["answer"] == response["reply"]
    _, repeated = await _approved(client, peer, controller, resume)
    assert not repeated["success"] and len(fixture["successor_calls"]) == 1
    _, recovered = await _approved(client, peer, controller, {"mode": "status", **link})
    assert model_tool_output(recovered)["reply"] == response["reply"]


@pytest.mark.parametrize("failure", ["unconfirmed", "revoked", "retargeted"])
async def test_yield_without_final_authority_or_interruption_cannot_be_resumed(
        product_connection, monkeypatch, failure):
    service, client, peer, source, controller, source_binding, fixture = await _setup(
        product_connection, monkeypatch, confirmed=failure != "unconfirmed")
    run_id, review = await _start_yield(client, source)
    assert (await decide(client, source, review))["accepted"]
    try:
        await asyncio.wait_for(fixture["before_interrupt"].wait(), 5)
        yield_id = service.session_yields.pending[run_id]["yield_id"]
        if failure == "revoked":
            await client.call("approvals.revoke", source)
        elif failure == "retargeted":
            await client.call("sessions.update", {**controller, "title": "Controlador actualizado"})
    finally:
        fixture["release"].set()
    closed = await settle(client, source, run_id)
    assert closed["status"] == "failed" and closed["outcome"] == "unknown"
    assert "turn_handoff" not in closed and closed["answer"] is None
    _, result = await _approved(client, peer, controller, {
        "mode": "resume", "source": source_binding, "source_run_id": run_id,
        "yield_id": yield_id, "message": "continuación exclusiva", "timeout_seconds": 5,
    })
    assert not result["success"] and fixture["successor_calls"] == []
