"""Signed handoff and successor through the live Jarvis runtime with a synthetic peer."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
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

from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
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


@asynccontextmanager
async def _reopen_profile(profile, identity, peer):
    service = JarvisService(profile, peer, bootstrap_public_key=identity.public_key)
    peer.service = service
    try:
        await service.start()
        async with LocalRpcClient(profile, identity=identity) as client:
            await initialize(client)
            yield service, client
    finally:
        await service.aclose()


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


async def test_signed_yield_preserves_frozen_context_and_one_use_claim_across_restarts(
        product_connection, monkeypatch):
    service, client, peer, source, controller, source_binding, fixture = await _setup(
        product_connection, monkeypatch)
    identity = product_connection[4]
    other = await new_session(client, title="Chat no designado")
    source_ref = SessionRef(source["session_id"])
    source_marker = "Historial privado del chat que cedió"
    controller_marker = "Historial privado del chat que recibió"
    other_marker = "Historial privado del chat ajeno a la cesión"
    for ref, marker in (
        (source, source_marker), (controller, controller_marker), (other, other_marker),
    ):
        service.store.append_message(SessionRef(ref["session_id"]), "user", marker)

    source_run, review = await _start_yield(client, source)
    assert review["arguments"] == fixture["yield_args"]
    assert (await decide(client, source, review))["accepted"]
    try:
        await asyncio.wait_for(fixture["before_interrupt"].wait(), 5)
        yield_id = service.session_yields.pending[source_run]["yield_id"]
        link = {"source": source_binding, "source_run_id": source_run, "yield_id": yield_id}
        status = {"mode": "status", **link}
        resume = {"mode": "resume", **link, "message": "continuación exclusiva",
                  "timeout_seconds": 5}
        closing, result = await _approved(client, peer, controller, status)
        assert model_tool_output(result)["status"] == "closing"
        assert closing["run_id"] != source_run
        pending_run = (await client.call("runs.get", {**source, "run_id": source_run}))["run"]
        assert pending_run["status"] == "running" and "turn_handoff" not in pending_run
        too_soon, result = await _approved(client, peer, controller, resume)
        assert not result["success"] and not fixture["successor_calls"]
        assert too_soon["action_receipts"][0]["error"] == "session_yield_not_ready"
    finally:
        fixture["release"].set()

    closed = await settle(client, source, source_run)
    assert closed["status"] == "completed" and closed["outcome"] == "known"
    assert closed["cleanup_confirmed"] and closed["answer"] is None
    assert closed["turn_handoff"]["yield_id"] == yield_id
    assert closed["turn_handoff"]["controller_session_id"] == controller["session_id"]
    assert not fixture["unexpected_followthrough"]
    profile = service.directory
    physical = profile.stat()
    await client.aclose()
    await service.aclose()

    successor_calls = []
    continuation_peer = ProductPeer()
    original_chat = continuation_peer.chat

    async def chat(message, **options):
        if message != resume["message"]:
            return await original_chat(message, **options)
        successor_calls.append(options)
        options["on_thread"]("hilo-nuevo-del-sucesor")
        return {"thread_id": "hilo-nuevo-del-sucesor", "answer": "Resultado del sucesor exacto"}

    monkeypatch.setattr(continuation_peer, "chat", chat)
    monkeypatch.setattr(continuation_peer, "supports_turn_handoff", True, raising=False)
    async with _reopen_profile(profile, identity, continuation_peer) as (reopened, signed):
        physical_after = reopened.directory.stat()
        assert (physical_after.st_dev, physical_after.st_ino) == (physical.st_dev, physical.st_ino)
        assert (await settle(signed, source, source_run))["turn_handoff"] == closed["turn_handoff"]
        rejected, result = await _approved(signed, continuation_peer, other, resume)
        assert not result["success"] and not successor_calls
        [denial] = rejected["action_receipts"]
        assert denial["error"] == "session_yield_link_unavailable"
        assert denial["effect_status"] == "known"
        _, result = await _approved(signed, continuation_peer, controller, status)
        assert model_tool_output(result)["status"] == "ready"
        record = reopened.store.session_yield_record(source_ref, source_run, yield_id)
        assert record["claim"] is None
        assert record["intent"]["controller_binding"] == fixture["yield_args"]["controller"]

        resumed, result = await _approved(signed, continuation_peer, controller, resume)
        response = model_tool_output(result)
        successor_run = response["successor_run_id"]
        assert response["yield_id"] == yield_id and response["source_run_id"] == source_run
        assert response["status"] == "completed" and response["permits_replay"] is False
        assert (await settle(signed, source, successor_run))["answer"] == response["reply"]
        assert reopened.store.get_session(source_ref).provider_thread_id == "hilo-nuevo-del-sucesor"
        [receipt] = resumed["action_receipts"]
        assert receipt["operation_id"] == successor_run
        assert response["reply"] not in receipt["output"]
        full_output = result["contentItems"][1]["text"].split(":\n", 1)[1].encode()
        assert receipt["output_sha256"] == hashlib.sha256(full_output).hexdigest()

    [successor] = successor_calls
    assert successor["thread_id"] is None and successor["tool_specs"] == []
    intent = record["intent"]
    history = successor["history"]
    assert history[:-2] == intent["history"]
    assert history[-2]["content"][0]["text"] == intent["user_message"]
    checkpoint = history[-1]["content"][0]["text"].split("\n", 1)[1]
    assert json.loads(checkpoint) == {
        "checkpoint": intent["checkpoint"], "prior_effects": intent["prior_effects"],
        "steering": intent["steering"], "permits_replay": False,
    }
    context = json.dumps(history, ensure_ascii=False)
    assert source_marker in context
    assert controller_marker not in context and other_marker not in context

    recovery_peer = ProductPeer()
    monkeypatch.setattr(recovery_peer, "supports_turn_handoff", True, raising=False)
    async with _reopen_profile(profile, identity, recovery_peer) as (recovered, signed):
        current = recovered.store.session_yield_record(source_ref, source_run, yield_id)
        assert current["intent"] == intent and current["status"] == "claimed"
        claim = {key: value for key, value in current["claim"].items() if key != "claimed_at_ns"}
        assert claim == {
            "yield_id": yield_id, "controller_session_id": controller["session_id"],
            "controller_run_id": resumed["run_id"], "successor_run_id": successor_run,
            "message_sha256": hashlib.sha256(resume["message"].encode()).hexdigest(),
        }
        assert (await settle(signed, controller, resumed["run_id"]))["action_receipts"] == [receipt]
        _, result = await _approved(signed, recovery_peer, controller, status)
        observed = model_tool_output(result)
        assert observed["status"] == "claimed" and observed["successor_status"] == "completed"
        assert observed["successor_run_id"] == successor_run
        assert observed["reply"] == response["reply"]
        repeated, result = await _approved(signed, recovery_peer, controller, resume)
        assert not result["success"]
        assert repeated["action_receipts"][0]["error"] == "session_yield_not_ready"
        assert all(call["message"] != resume["message"] for call in recovery_peer.calls)
        events = (await signed.call("events.poll", {**source, "run_id": source_run}))["events"]
        assert [item["payload"] for item in events if item["kind"] == "session_yield.claim"] == [
            {"yield_id": yield_id},
        ]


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
