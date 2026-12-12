"""Signed owner decisions and real scheduler custody with synthetic inference."""

import asyncio
import json
import time

import pytest
from test_product_service import (
    coordinate,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_service_management import start_scheduler, synthetic_decision

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.codex import CodexError
from jarvis_core.protocol import LocalRpcClient, RpcError

_TOOL = "automations"
_ORIGIN = "Programa un seguimiento sintético"
_PROMPT = "Continúa aquí con el marcador sintético"
_CREATE = {"action": "schedule_continuation", "title": "Seguimiento sintético",
           "prompt": _PROMPT, "delay_seconds": 5}


class Clock:
    def __init__(self, service):
        self.service = service
        self.now = time.time()
        service.schedule_store._resource.clock = lambda: self.now

    def advance(self):
        self.now += 6
        self.service.scheduler.wake()


async def _propose(client, peer, ref, message, arguments):
    peer.scoped_calls[message] = [(_TOOL, arguments)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    decision = await pending_approval(client, ref, run_id)
    assert decision["tool_name"] == _TOOL and decision["arguments"] == arguments
    return run_id, decision


async def _create(client, peer, ref):
    run_id, decision = await _propose(client, peer, ref, _ORIGIN, _CREATE)
    assert not (await client.call("schedules.list"))["schedules"]
    assert (await synthetic_decision(client, ref, decision))["accepted"]
    receipt = await settle(client, ref, run_id)
    assert receipt["status"] == "completed", receipt
    schedule = model_tool_output(peer.scoped_outputs[_ORIGIN][0])["schedule"]
    assert schedule["enabled"] and schedule["spec"]["kind"] == "once"
    return schedule


async def _history(client, schedule, count, *, final=True):
    async with asyncio.timeout(5):
        while True:
            rows = (await client.call("schedules.history", {
                "schedule_id": schedule["schedule_id"],
            }))["occurrences"]
            if len(rows) == count and (not final or rows[0]["outcome"] != "pending"):
                return rows
            await asyncio.sleep(0.005)


def _next_check(peer, schedule):
    arguments = {"action": "next_check", "schedule_id": schedule["schedule_id"],
                 "expected_revision": schedule["revision"], "delay_seconds": 5}
    peer.scoped_calls[_PROMPT] = [(_TOOL, arguments)]
    return arguments


async def _scheduled_approval(service, client, ref, run_id):
    async with asyncio.timeout(5):
        while run_id not in service._handles:
            await asyncio.sleep(0.005)
    return await pending_approval(client, ref, run_id)


async def _admit_owner(service, owner, clients):
    key = ClientIdentity.generate()
    review = await owner.call("clients.review", {"public_key": key.public_key,
                                                 "scope": "owner", "expected_revision": 1})
    await owner.call("clients.admit", {field: review[field]
                                      for field in ("review_id", "review_digest")})
    second = LocalRpcClient(service.directory, identity=key, max_frame_bytes=1024 * 1024)
    clients.append(second)
    await second.connect()
    return key.client_id, second


async def _share(service, owner, ref, clients):
    identity, collaborator = await _admit_owner(service, owner, clients)
    await coordinate(owner, ref, "session.member", {
        "member_id": identity, "role": "collaborate", "expected_revision": 1,
    })
    return collaborator


async def test_approved_continuation_rearms_same_job_and_chat_once(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    schedule = await _create(client, peer, ref)
    assert [call["message"] for call in peer.calls] == [_ORIGIN]

    arguments = _next_check(peer, schedule)
    original_chat = peer.chat

    async def inspect_before_settlement(message, **options):
        result = await original_chat(message, **options)
        if message == _PROMPT:
            assert model_tool_output(peer.scoped_outputs[message][0]) == {
                "schedule_id": schedule["schedule_id"], "status": "proposed", "delay_seconds": 5,
            }
            current = service.schedule_store.get(schedule["schedule_id"])
            assert not current.enabled and current.next_at is None
            assert current.revision == schedule["revision"]
        return result

    peer.chat = inspect_before_settlement
    clock.advance()
    [first] = await _history(client, schedule, 1, final=False)
    decision = await _scheduled_approval(service, client, ref, first["occurrence_id"])
    assert decision["tool_name"] == _TOOL and decision["arguments"] == arguments
    row = service.schedule_store.get(schedule["schedule_id"])
    assert not row.enabled and row.next_at is None and row.revision == schedule["revision"]
    assert (await synthetic_decision(client, ref, decision))["accepted"]
    [first] = await _history(client, schedule, 1)
    assert first["session_id"] == ref["session_id"]
    assert (first["status"], first["outcome"]) == ("completed", "known")

    [rearmed] = (await client.call("schedules.list"))["schedules"]
    assert rearmed["schedule_id"] == schedule["schedule_id"]
    assert rearmed["enabled"] and rearmed["revision"] == schedule["revision"] + 1
    assert rearmed["prompt"] == _PROMPT and rearmed["next_at"] > first["scheduled_at"]
    del peer.scoped_calls[_PROMPT]
    peer.chat = original_chat
    await client.call("scheduler.stop")
    await start_scheduler(client)
    clock.advance()
    second, original = await _history(client, schedule, 2)
    assert original == first and second["occurrence_id"] != first["occurrence_id"]
    assert second["session_id"] == first["session_id"]
    assert (second["status"], second["outcome"]) == ("completed", "known")
    assert [call["message"] for call in peer.calls] == [_ORIGIN, _PROMPT, _PROMPT]
    origin, continuation, rearm = peer.calls
    # The dynamic catalog can require a new provider thread. The persisted chat
    # still supplies the exact prior context through the bounded recovery path.
    assert continuation["thread_id"] == origin["bound_thread_id"] or _ORIGIN in json.dumps(
        continuation["history"], ensure_ascii=False,
    )
    assert rearm["thread_id"] == continuation["bound_thread_id"] or _PROMPT in json.dumps(
        rearm["history"], ensure_ascii=False,
    )

    await client.call("scheduler.stop")
    await start_scheduler(client)
    clock.advance()
    assert not service.schedule_store.get(schedule["schedule_id"]).enabled
    assert service.schedule_store.claim_due() == ()
    assert len(service.schedule_store.history(schedule["schedule_id"])) == 2


async def test_denied_continuation_does_not_create_a_job(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    run_id, decision = await _propose(client, peer, ref, _ORIGIN, _CREATE)
    review = {**ref, "approval_id": decision["approval_id"], "digest": decision["digest"],
              "allow": True}
    with pytest.raises(RpcError) as error:
        await client.call("approvals.decide", {**review, "remember": "always"})
    assert error.value.code == -32602
    assert not (await client.call("approvals.decide", {**review, "digest": "0" * 64}))["accepted"]
    assert (await synthetic_decision(client, ref, decision, allow=False))["accepted"]
    receipt = await settle(client, ref, run_id)
    assert (receipt["status"], receipt["outcome"], receipt["error"]) == (
        "failed", "known", "approval_denied",
    )
    assert not receipt["action_receipts"] and _ORIGIN not in peer.scoped_outputs
    assert not (await client.call("schedules.list"))["schedules"]
    assert [call["message"] for call in peer.calls] == [_ORIGIN]


@pytest.mark.parametrize("recurring", [False, True])
async def test_continuation_cannot_use_its_approval_to_write(product_connection, recurring):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    if recurring:
        schedule = (await _change(client, peer, ref, _PERIODIC))["schedule"]
        prompt = _PERIODIC["prompt"]
    else:
        schedule = await _create(client, peer, ref)
        prompt = _PROMPT
    arguments = {"path": "continuation.txt", "text": "MARCADOR SINTÉTICO"}
    peer.scoped_calls[prompt] = [("workspace_write", arguments)]
    clock.now = schedule["next_at"] + 1
    service.scheduler.wake()
    [first] = await _history(client, schedule, 1, final=False)
    decision = await _scheduled_approval(service, client, ref, first["occurrence_id"])
    assert decision["tool_name"] == "workspace_write" and decision["arguments"] == arguments
    assert decision["requires_fresh_approval"] is True
    before = service.automation_permissions.snapshot()
    for mode in ("session", "always"):
        with pytest.raises(RpcError) as error:
            await client.call("approvals.decide", {
                **ref, "approval_id": decision["approval_id"], "digest": decision["digest"],
                "allow": True, "remember": mode,
            })
        assert error.value.code == -32602
    assert service.automation_permissions.snapshot() == before
    assert not (service._workspace_path / arguments["path"]).exists()
    assert (await synthetic_decision(client, ref, decision, allow=False))["accepted"]
    [first] = await _history(client, schedule, 1)
    assert (first["status"], first["outcome"], first["error_code"]) == (
        "failed", "known", "approval_denied",
    )
    assert not (service._workspace_path / arguments["path"]).exists()
    assert prompt not in peer.scoped_outputs


async def test_sharing_the_chat_invalidates_the_pending_continuation(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    ref = await new_session(owner)
    clock = Clock(service)
    await start_scheduler(owner)
    schedule = await _create(owner, peer, ref)
    await _share(service, owner, ref, clients)
    clock.advance()
    [first] = await _history(owner, schedule, 1)
    assert (first["status"], first["outcome"]) == ("failed", "known")
    assert first["run_id"] is None
    assert [call["message"] for call in peer.calls] == [_ORIGIN]


@pytest.mark.parametrize("operation", ["pause", "remove"])
async def test_revoking_a_waiting_continuation_frees_scheduler_without_cancelling_chat(
    product_connection, monkeypatch, operation,
):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    schedule = await _create(client, peer, ref)
    later_prompt = "Otra tarea sintética del planificador"
    later = (await client.call("schedules.create", {
        "title": "Tarea posterior", "prompt": later_prompt, "agent_id": "jarvis",
        "enabled": True, "spec": {"kind": "once", "at": clock.now + 10},
    }))["schedule"]
    foreground = (await client.call("runs.start", {**ref, "message": "hold"}))["run_id"]
    await asyncio.wait_for(peer.hold_entered.wait(), timeout=5)
    waiting = asyncio.Event()
    await_receipt = service._await_run_receipt

    async def observe_wait(source, handle):
        if handle.run_id == foreground:
            waiting.set()
        return await await_receipt(source, handle)

    monkeypatch.setattr(service, "_await_run_receipt", observe_wait)
    clock.advance()
    await asyncio.wait_for(waiting.wait(), timeout=5)
    [claimed] = await _history(client, schedule, 1, final=False)
    assert claimed["status"] == "running" and claimed["run_id"] is None

    revision = {"schedule_id": schedule["schedule_id"], "expected_revision": schedule["revision"]}
    if operation == "pause":
        paused = (await client.call("schedules.update", {**revision, "enabled": False}))["schedule"]
        assert not paused["enabled"]
    else:
        assert (await client.call("schedules.remove", revision))["removed"]
    [cancelled] = await _history(client, schedule, 1)
    assert cancelled["occurrence_id"] == claimed["occurrence_id"]
    assert cancelled["status"] == "cancelled" and cancelled["run_id"] is None

    clock.advance()
    [next_job] = await _history(client, later, 1)
    assert next_job["status"] == "completed" and next_job["outcome"] == "known"
    active = (await client.call("runs.get", {**ref, "run_id": foreground}))["run"]
    assert active["status"] == "running" and not peer.hold_release.is_set()
    assert [call["message"] for call in peer.calls] == [_ORIGIN, "hold", later_prompt]
    peer.hold_release.set()
    assert (await settle(client, ref, foreground))["status"] == "completed"


async def test_other_signed_owner_cannot_view_or_consume_continuation(
    product_connection, monkeypatch,
):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    ref = await new_session(owner)
    clock = Clock(service)
    await start_scheduler(owner)
    schedule = await _create(owner, peer, ref)
    _, second = await _admit_owner(service, owner, clients)
    assert not (await second.call("schedules.list"))["schedules"]
    target = {"schedule_id": schedule["schedule_id"]}
    revision = {**target, "expected_revision": schedule["revision"]}
    for method, params in (
        ("schedules.history", target),
        ("schedules.update", {**revision, "enabled": False}),
        ("schedules.remove", revision),
        ("schedules.wake", {**revision, "event_id": "foreign-wake"}),
    ):
        with pytest.raises(RpcError) as error:
            await second.call(method, params)
        assert error.value.code == -32035 and str(error.value) == "scheduler_not_found"

    await owner.call("scheduler.stop")
    assert (await start_scheduler(second))["running"]
    raw_store = service.schedule_store._resource
    claim = raw_store.claim_due
    polled_due = asyncio.Event()

    def observe_poll(*args, **kwargs):
        rows = claim(*args, **kwargs)
        if clock.now > schedule["next_at"]:
            polled_due.set()
        return rows

    monkeypatch.setattr(raw_store, "claim_due", observe_poll)
    clock.advance()
    await asyncio.wait_for(polled_due.wait(), timeout=5)
    assert not (await owner.call("schedules.history", target))["occurrences"]
    [unconsumed] = (await owner.call("schedules.list"))["schedules"]
    assert {key: unconsumed[key] for key in ("schedule_id", "revision", "enabled", "next_at")} == {
        key: schedule[key] for key in ("schedule_id", "revision", "enabled", "next_at")
    }
    assert unconsumed["spec"]["continuation"]["session_id"] == ref["session_id"]
    assert [call["message"] for call in peer.calls] == [_ORIGIN]

    await second.call("scheduler.stop")
    assert (await start_scheduler(owner))["running"]
    [first] = await _history(owner, schedule, 1)
    assert first["session_id"] == ref["session_id"] and first["status"] == "completed"
    assert [call["message"] for call in peer.calls] == [_ORIGIN, _PROMPT]
    with pytest.raises(RpcError) as error:
        await second.call("schedules.history", target)
    assert error.value.code == -32035 and str(error.value) == "scheduler_not_found"


@pytest.mark.parametrize("mode", ["deny", "uncertain", "revoked"])
async def test_rearm_requires_approval_and_known_settlement(product_connection, mode):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    schedule = await _create(client, peer, ref)
    _next_check(peer, schedule)
    staged, release = asyncio.Event(), asyncio.Event()
    if mode != "deny":
        original = peer.chat

        async def intercept_proposal(message, **options):
            result = await original(message, **options)
            if message == _PROMPT:
                assert peer.scoped_outputs[message][0]["success"]
                if mode == "uncertain":
                    raise CodexError("codex_turn_failed")
                staged.set()
                await release.wait()
            return result

        peer.chat = intercept_proposal
    clock.advance()
    [first] = await _history(client, schedule, 1, final=False)
    decision = await _scheduled_approval(service, client, ref, first["occurrence_id"])
    assert (await synthetic_decision(client, ref, decision, allow=mode != "deny"))["accepted"]
    if mode == "revoked":
        try:
            await asyncio.wait_for(staged.wait(), timeout=5)
            assert (await client.call("approvals.revoke", ref))["revoked"]
        finally:
            release.set()
    [first] = await _history(client, schedule, 1)
    expected = {"deny": ("failed", "known"), "uncertain": ("failed", "unknown"),
                "revoked": ("completed", "known")}
    assert (first["status"], first["outcome"]) == expected[mode]
    row = service.schedule_store.get(schedule["schedule_id"])
    assert not row.enabled and row.next_at is None and row.revision == schedule["revision"]
    clock.advance()
    assert service.schedule_store.claim_due() == ()
    assert len(service.schedule_store.history(schedule["schedule_id"])) == 1


async def test_automation_tool_excludes_shared_and_temporary_turns(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    shared = await new_session(owner)
    temporary = await new_session(owner, temporary=True)
    await start_scheduler(owner)
    collaborator = await _share(service, owner, shared, clients)
    original = peer.chat
    offered = {}

    async def inspect(message, **options):
        offered[message] = {row["name"] for row in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = inspect
    for actor, ref, message in (
        (owner, shared, "Dueño en chat compartido"),
        (collaborator, shared, "Colaborador en chat compartido"),
        (owner, temporary, "Dueño en chat temporal"),
    ):
        peer.scoped_calls[message] = [(_TOOL, _CREATE)]
        run_id = (await actor.call("runs.start", {**ref, "message": message}))["run_id"]
        receipt = await settle(actor, ref, run_id)
        assert receipt["status"] == "failed" and receipt["error"] == "tool_not_offered"
        assert _TOOL not in offered[message] and message not in peer.scoped_outputs
        assert not receipt["action_receipts"]
    assert not (await owner.call("schedules.list"))["schedules"]


_PERIODIC = {"action": "add", "kind": "interval", "interval_seconds": 60,
             "title": "Comprobar agenda", "prompt": "Marca de agenda privada", "enabled": True}


async def _change(client, peer, ref, args, *, allow=True, expected_error=None):
    message = f"Comprobar {args['action']} {len(peer.calls)}"
    run, review = await _propose(client, peer, ref, message, args)
    assert (await synthetic_decision(client, ref, review, allow=allow))["accepted"]
    receipt = await settle(client, ref, run)
    if not allow:
        assert receipt["error"] == "approval_denied"
    elif expected_error:
        assert receipt["action_receipts"][0]["error"] == expected_error, receipt
    else:
        assert receipt["status"] == "completed", receipt
        return model_tool_output(peer.scoped_outputs[message][0])


async def _read(client, peer, ref, action, **arguments):
    message = f"Leer {action} {len(peer.calls)}"
    peer.scoped_calls[message] = [(_TOOL, {"action": action, **arguments})]
    run = await client.call("runs.start", {**ref, "message": message})
    receipt = await settle(client, ref, run["run_id"])
    assert receipt["status"] == "completed", receipt
    return peer.scoped_outputs[message][0]


def _control(schedule, action):
    return {"action": action, "expected_revision": schedule["revision"],
            "schedule_id": schedule["schedule_id"], "expected_title": schedule["title"]}


async def test_manage_private_jobs_revision_approval_and_scope(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref, other = await new_session(client), await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    await _change(client, peer, ref, _PERIODIC, allow=False)
    assert model_tool_output(await _read(client, peer, ref, "status"))["total"] == 0
    job = (await _change(client, peer, ref, _PERIODIC))["schedule"]
    assert job["next_at"] == clock.now + 60
    identity = {"schedule_id": job["schedule_id"]}
    listed = model_tool_output(await _read(client, peer, ref, "list"))
    assert listed == {"schedules": [job], "next_offset": None}
    assert _PERIODIC["prompt"] not in json.dumps(listed)
    assert model_tool_output(await _read(client, peer, ref, "get", **identity))["schedule"] == {
        **job, "prompt": _PERIODIC["prompt"]}
    assert model_tool_output(await _read(client, peer, other, "list"))["schedules"] == []
    for action in ("get", "runs"):
        answer = await _read(client, peer, other, action, **identity)
        assert not answer["success"] and job["title"] not in json.dumps(answer)
    pause = _control(job, "pause")
    await _change(client, peer, other, pause, expected_error="scheduler_not_found")
    await _change(client, peer, ref, pause, allow=False)
    paused = (await _change(client, peer, ref, pause))["schedule"]
    assert not paused["enabled"] and paused["revision"] == 2
    await _change(client, peer, ref, pause, expected_error="scheduler_revision_conflict")
    clock.now += 61
    assert service.schedule_store.claim_due() == ()
    updated = (await _change(client, peer, ref, {
        **_PERIODIC, **_control(paused, "update"), "interval_seconds": 120,
        "title": "Agenda actualizada", "prompt": "Acción revisada", "enabled": False,
    }))["schedule"]
    assert updated["next_at"] == clock.now + 120 and updated["revision"] == 3
    resume = _control(updated, "resume")
    await _change(client, peer, ref, {**resume, "expected_prompt": "Otra acción"},
                  expected_error="scheduler_revision_conflict")
    current = (await _change(client, peer, ref,
        {**resume, "expected_prompt": "Acción revisada"}))["schedule"]
    assert current["enabled"] and current["revision"] == 4
    run = await _change(client, peer, ref, {**_control(current, "run"),
                                            "expected_prompt": "Acción revisada"})
    [first] = await _history(client, job, 1)
    assert first["occurrence_id"] == run["occurrence_id"]
    assert first["status"] == "completed" and first["session_id"] == ref["session_id"]
    assert "Acción revisada" not in json.dumps(first, ensure_ascii=False)
    clock.now += 121
    service.scheduler.wake()
    second, previous = await _history(client, job, 2)
    assert previous == first and second["status"] == "completed"
    results = model_tool_output(await _read(client, peer, ref, "runs", **identity))
    assert [r["run_id"] for r in results["runs"]] == [second["run_id"], first["run_id"]]
    assert [r["message"] for r in peer.calls].count("Acción revisada") == 2
    await _change(client, peer, ref, _control(current, "remove"))
    assert not (await client.call("schedules.list"))["schedules"]
    assert not (await _read(client, peer, ref, "get", **identity))["success"]


async def test_run_early_consumes_original_once_slot(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    job = await _create(client, peer, ref)
    run = {**_control(job, "run"), "expected_prompt": _PROMPT}
    await _change(client, peer, ref, run)
    [first] = await _history(client, job, 1)
    assert first["status"] == "completed"
    clock.advance()
    assert not service.schedule_store.get(job["schedule_id"]).enabled
    await _change(client, peer, ref, run, expected_error="scheduler_schedule_paused")
    assert len(service.schedule_store.history(job["schedule_id"])) == 1
    assert [r["message"] for r in peer.calls].count(_PROMPT) == 1


async def test_stale_approval_cannot_remove_paused_job(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    job = (await _change(client, peer, ref, _PERIODIC))["schedule"]
    run, review = await _propose(client, peer, ref, "Eliminar", _control(job, "remove"))
    await client.call("schedules.update", {"schedule_id": job["schedule_id"],
        "expected_revision": job["revision"], "enabled": False})
    assert (await synthetic_decision(client, ref, review))["accepted"]
    result = await settle(client, ref, run)
    assert result["action_receipts"][0]["error"] == "scheduler_revision_conflict"
    assert service.schedule_store.get(job["schedule_id"]).revision == 2


async def test_recurring_job_pauses_on_unknown_outcome_and_cannot_rearm_itself(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    clock = Clock(service)
    await start_scheduler(client)
    job = (await _change(client, peer, ref, _PERIODIC))["schedule"]
    original = peer.chat
    offers = []

    async def fail(message, **options):
        if message == _PERIODIC["prompt"]:
            offers.append({s["name"] for s in options["tool_specs"]})
            raise CodexError("codex_turn_failed")
        return await original(message, **options)

    peer.chat = fail
    clock.now += 61
    service.scheduler.wake()
    [receipt] = await _history(client, job, 1)
    assert receipt["status"] == "failed" and _TOOL not in offers[0]
    row = service.schedule_store.get(job["schedule_id"])
    assert not row.enabled and row.revision == 2
    clock.now += 121
    assert service.schedule_store.claim_due() == ()
