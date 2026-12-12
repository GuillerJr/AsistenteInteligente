"""Two owner reviews across the real signed socket and a synthetic Codex peer."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest
from test_service_management import run, session
from test_service_session_context import context_host as context_host

from jarvis_core import session_summary
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.state import SessionRef, StateError


async def prepare(host, *, temporary=False, product=False):
    _, client, _, _ = host
    if product:
        await client.call("product.initialize", {})
    ref = await session(client, temporary=temporary)
    await run(client, ref, "Marcador uno")
    await run(client, ref, "Marcador dos")
    scope = {**ref, "operation_id": uuid4().hex}
    request = {**scope, "expected_revision": 4, "keep_recent": 1,
               "retained_decisions": ["Solo del dueño"]}
    return ref, scope, request


async def start(client, request):
    plan = await client.call("sessions.summary_plan", request)
    pending = await client.call("sessions.summary_start", {
        **request, "source_sha256": plan["source_sha256"],
    })
    assert pending["status"] == "running"
    return plan


async def result(client, scope):
    async with asyncio.timeout(6):
        while True:
            value = await client.call("sessions.summary_status", scope)
            if value["status"] != "running":
                return value
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("temporary", [False, True])
async def test_summary_exact_source_and_second_review(context_host, temporary):
    service, client, peer, _ = context_host
    ref, scope, request = await prepare(context_host, temporary=temporary, product=True)
    before = service.store.list_messages(SessionRef(**ref))
    plan = await client.call("sessions.summary_plan", request)
    assert len(peer.calls) == 2
    assert len(plan) == 10 and plan["source_count"] == 2 and plan["omitted_count"] == 0
    assert not any(s in json.dumps(plan) for s in ("Marcador", "Solo del"))
    send = {**request, "source_sha256": plan["source_sha256"]}
    for invalid in ({"source_sha256": "b" * 64}, {"text": "otro"}, {"keep_recent": True},
                    {"expected_revision": 5}, {"retained_decisions": []}):
        with pytest.raises(RpcError):
            await client.call("sessions.summary_start", {**send, **invalid})
    assert len(peer.calls) == 2
    assert await client.call("sessions.summary_start", send) == {**scope, "status": "running"}
    ready = await result(client, scope)
    assert ready["status"] == "ready" and len(ready) == 8
    assert ready["source_sha256"] == plan["source_sha256"]
    source, options = peer.calls[2]
    assert len(source.encode()) == plan["source_bytes"]
    assert json.loads(source) == [
        {"role": "assistant", "text": "Respuesta de prueba: Marcador uno"},
        {"role": "user", "text": "Marcador dos"},
    ]
    assert options["temporary"] and options["thread_id"] is None
    assert options["history"] == options["tool_specs"] == []
    assert "Marcador" not in options["instructions"]
    assert ready["summary_sha256"] == hashlib.sha256(ready["summary"].encode()).hexdigest()
    assert "summary" not in ready["preview"]
    assert service.store.list_messages(SessionRef(**ref)) == before
    for method, args in (("sessions.summary_start", send), ("sessions.summary_plan", request)):
        with pytest.raises(RpcError):
            await client.call(method, args)
    assert len(peer.calls) == 3
    other = await session(client, temporary=temporary)
    proof = {**request, "preview_digest": ready["preview"]["preview_digest"],
             "summary_sha256": ready["summary_sha256"]}
    for invalid in ({"summary_sha256": None}, {"preview_digest": "f" * 64},
                    {"model_summary": ready["summary"]}, {"budget_bytes": 4500}, other):
        with pytest.raises(RpcError):
            await client.call("sessions.compact", {**proof, **invalid})
    assert service.store.list_messages(SessionRef(**ref)) == before
    snapshot = await client.call("sessions.compact", proof)
    assert snapshot["context"]["checkpoint"]["receipts_count"] == 2
    assert "Marcador" not in json.dumps(snapshot)
    assert await result(client, scope) == {**scope, "status": "cancelled"}
    with pytest.raises(RpcError):
        await client.call("sessions.compact", proof)
    assert "Marcador" not in json.dumps(await client.call("sessions.operation", scope))
    await run(client, ref, "Turno posterior")
    assert peer.calls[-1][1]["thread_id"] is None
    assert "historical_model_summary" in json.dumps(peer.calls[-1][1]["history"])


@pytest.mark.parametrize("reason", ["cancel", "revoke", "timeout", "client"])
async def test_cancel_and_revocation_wait_for_cleanup_and_ignore_late_summary(
        context_host, reason, monkeypatch):
    service, client, peer, _ = context_host
    ref, scope, request = await prepare(context_host)
    started, interrupted, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    if reason == "timeout":
        monkeypatch.setattr(session_summary, "INFERENCE_SECONDS", 0.25)

    async def delayed(message, **options):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            interrupted.set()
            await release.wait()
            return {"answer": "Respuesta atrasada"}

    peer.chat = delayed
    await start(client, request)
    try:
        await asyncio.wait_for(started.wait(), 4)
        if reason == "cancel":
            assert await client.call("sessions.summary_cancel", scope) == {
                **scope, "status": "cancelled",
            }
        if reason == "revoke":
            service._provider_account_revoked()
        if reason == "client":
            service.summaries.revoke(next(iter(service.summaries._reviews)))
        await asyncio.wait_for(interrupted.wait(), 4)
        with pytest.raises(RpcError) as error:
            await client.call("runs.start", {**ref, "message": "antes de terminar"})
        assert error.value.code == -32011
        with pytest.raises(RpcError) as blocked:
            await client.call("sessions.delete", ref)
        assert blocked.value.code == -32011
    finally:
        release.set()
    async with asyncio.timeout(4):
        while service.summaries.busy():
            await asyncio.sleep(0.01)
    value = await result(client, scope)
    if reason == "cancel":
        assert value == {**scope, "status": "cancelled"}
    else:
        code = "context_summary_timeout" if reason == "timeout" else "context_summary_revoked"
        assert value == {**scope, "status": "failed", "error": code}
    assert (await client.call("sessions.context", ref))["context"]["revision"] == 4


@pytest.mark.parametrize("case", ["expired", "revoked", "cancelled", "stale"])
async def test_review_no_longer_current_discards_summary(context_host, case, monkeypatch):
    service, client, _, _ = context_host
    ref, scope, request = await prepare(context_host)
    if case == "expired":
        monkeypatch.setattr(session_summary, "REVIEW_SECONDS", 0.5)
    await start(client, request)
    ready = await result(client, scope)
    assert ready["status"] == "ready"
    if case == "expired":
        await asyncio.sleep(0.55)
    if case == "revoked":
        service._provider_account_revoked()
    if case == "cancelled":
        await client.call("sessions.summary_cancel", scope)
    if case == "stale":
        await run(client, ref, "Mensaje posterior")
    with pytest.raises(RpcError):
        await client.call("sessions.compact", {**request,
            "summary_sha256": ready["summary_sha256"],
            "preview_digest": ready["preview"]["preview_digest"]})
    status = await result(client, scope)
    assert status["status"] == (case if case in {"expired", "cancelled"} else "failed")
    assert "summary" not in status and "preview" not in status
    assert (await client.call("sessions.context", ref))["context"]["checkpoint"] is None


@pytest.mark.parametrize("mode", ["tool", "oversized", "native", "exception", "dispatch"])
async def test_no_tools_private_errors_or_stale_dispatch(context_host, mode, monkeypatch):
    service, client, peer, _ = context_host
    ref, scope, request = await prepare(context_host)
    effects = []

    async def synthetic(message, **options):
        if mode == "tool":
            with pytest.raises(StateError):
                await options["on_tool_call"]("workspace_write", {})
        if mode == "native":
            options["on_event"]("provider.item.native", {"item_type": "commandExecution"})
        if mode == "exception":
            raise ValueError(message)
        if mode == "oversized":
            return {"answer": "👋" * 769}
        if mode == "dispatch":
            service._provider_io("thread/start")
            monkeypatch.setattr(service, "telegram_uses_session", lambda _: True)
            service._provider_io("turn/start")
            effects.append(message)
        return {"answer": "No conservar"}

    peer.chat = synthetic
    await start(client, request)
    value = await result(client, scope)
    assert not effects
    assert value["status"] == "failed" and len(value) == 5
    assert "Marcador" not in json.dumps(value)
    assert (await client.call("sessions.context", ref))["context"]["checkpoint"] is None


@pytest.mark.parametrize("scope", ["owner", "read"])
async def test_summary_owner_only_no_shared_sessions(context_host, scope):
    _, client, peer, root = context_host
    ref, key, request = await prepare(context_host, product=True)
    plan = await client.call("sessions.summary_plan", request)
    identity = ClientIdentity.generate()
    ticket = await client.call("clients.review", {
        "public_key": identity.public_key, "scope": scope, "expected_revision": 1,
    })
    await client.call("clients.admit", {k: ticket[k] for k in ("review_id", "review_digest")})
    await client.call("product.coordination", {**ref, "kind": "session.member", "arguments": {
        "member_id": identity.client_id, "expected_revision": 1,
        "role": "read" if scope == "read" else "collaborate",
    }})
    other = LocalRpcClient(root / "profile", identity=identity, max_frame_bytes=1024 * 1024)
    await other.connect()
    try:
        for who in (other, client):
            for method, params in (
                ("sessions.summary_plan", request),
                ("sessions.summary_start", {**request, "source_sha256": plan["source_sha256"]}),
            ):
                with pytest.raises(RpcError):
                    await who.call(method, params)
        for method in ("sessions.summary_status", "sessions.summary_cancel"):
            with pytest.raises(RpcError):
                await other.call(method, key)
        assert len(peer.calls) == 2
    finally:
        await other.aclose()


async def test_summary_is_charged_to_configured_session_budget(context_host):
    _, client, peer, _ = context_host
    ref, key, request = await prepare(context_host, product=True)
    await client.call("product.coordination", {**ref, "kind": "budget.configure",
        "arguments": {"token_limit": 10, "expected_revision": 0}})

    async def metered(message, **options):
        options["on_event"]("usage.final", {"run_total_tokens": 3})
        return {"answer": "Resumen medido"}

    peer.chat = metered
    await start(client, request)
    assert (await result(client, key))["status"] == "ready"
    budget = (await client.call("product.snapshot", ref))["budget"]
    assert budget["actual_tokens"] == budget["committed_tokens"] == 3


@pytest.mark.parametrize("action", ["expire", "cancel", "logout"])
async def test_rejected_or_expired_plan_never_sends_any_source(context_host, action, monkeypatch):
    service, client, peer, _ = context_host
    ref, key, request = await prepare(context_host)
    if action == "expire":
        monkeypatch.setattr(session_summary, "REVIEW_SECONDS", 0.05)
    plan = await client.call("sessions.summary_plan", request)
    if action == "expire":
        await asyncio.sleep(0.08)
    elif action == "cancel":
        await client.call("sessions.summary_cancel", key)
    else:
        await client.call("provider.logout", {})
    with pytest.raises(RpcError):
        await client.call("sessions.summary_start", {**request,
            "source_sha256": plan["source_sha256"]})
    with pytest.raises(RpcError):
        await client.call("sessions.summary_plan", request)
    assert len(peer.calls) == 2
    assert all("retained_decisions" not in job.options
               for job in service.summaries._reviews.values())
    assert (await client.call("sessions.context", ref))["context"]["revision"] == 4


async def test_summary_aborts_on_budget_signal_even_if_peer_returns_text(context_host):
    _, client, peer, _ = context_host
    ref, scope, request = await prepare(context_host, product=True)
    await client.call("product.coordination", {**ref, "kind": "budget.configure",
        "arguments": {"token_limit": 10, "expected_revision": 0}})

    async def over_budget(message, **options):
        with pytest.raises(StateError):
            options["on_event"]("usage.update", {"run_total_tokens": 10})
        return {"answer": "Descartar"}

    peer.chat = over_budget
    await start(client, request)
    assert await result(client, scope) == {
        **scope, "status": "failed", "error": "coordination_budget_exceeded",
    }
    assert (await client.call("sessions.context", ref))["context"]["checkpoint"] is None


async def test_revocation_before_provider_contact_releases_summary_reservation(
        context_host, monkeypatch):
    service, client, peer, _ = context_host
    ref, scope, request = await prepare(context_host, product=True)
    await client.call("product.coordination", {**ref, "kind": "budget.configure",
        "arguments": {"token_limit": 100, "expected_revision": 0}})
    reserve = service.product.reserve_run

    def revoke_after_reserving(*args):
        reserve(*args)
        service._provider_account_revoked()

    monkeypatch.setattr(service.product, "reserve_run", revoke_after_reserving)
    await start(client, request)
    assert await result(client, scope) == {
        **scope, "status": "failed", "error": "context_summary_revoked",
    }
    assert len(peer.calls) == 2
    budget = (await client.call("product.snapshot", ref))["budget"]
    assert budget["committed_tokens"] == 0
    assert (await client.call("sessions.context", ref))["context"]["revision"] == 4
