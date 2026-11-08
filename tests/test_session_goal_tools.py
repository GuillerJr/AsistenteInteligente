"""Durable current-chat goals over the signed model/runtime boundary."""

import json

import pytest
from test_product_service import (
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
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.session_goal_tools import SESSION_GOAL_TOOL_NAMES
from jarvis_core.state import SessionRef, StateError, StateStore


async def _start(client, peer, ref, message, name, arguments):
    peer.scoped_calls[message] = [(name, arguments)]
    return (await client.call("runs.start", {**ref, "message": message}))["run_id"]


async def test_goal_is_current_chat_only_and_requires_new_owner_approval(product_connection):
    service, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    other = await new_session(client)
    target = SessionRef(ref["session_id"])
    run = await _start(client, peer, ref, "crear objetivo", "create_goal", {
        "objective": "Completar sólo la prueba del chat", "token_budget": 1000,
    })
    approval = await pending_approval(client, ref, run)
    assert approval["tool_name"] == "create_goal"
    assert service.store.get_session_goal(target) is None
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
            "digest": approval["digest"], "allow": True, "remember": "session"})
    assert (await decide(client, ref, approval))["accepted"]
    assert (await settle(client, ref, run))["status"] == "completed"
    created = model_tool_output(peer.scoped_outputs["crear objetivo"][0])["goal"]
    assert created["status"] == "active" and created["revision"] == 1
    assert created["token_budget"] == 1000
    assert created["tokens_used"] is None and created["budget_enforced"] is False

    for scope, message, goal in ((other, "consultar ajeno", None),
                                 (ref, "consultar propio", created)):
        run = await _start(client, peer, scope, message, "get_goal", {})
        assert (await settle(client, scope, run))["status"] == "completed"
        assert model_tool_output(peer.scoped_outputs[message][0])["goal"] == goal

    run = await _start(client, peer, ref, "bloquear objetivo", "update_goal", {
        "expected_revision": 1, "status": "blocked", "note": "Entrada de prueba pendiente",
    })
    approval = await pending_approval(client, ref, run)
    assert approval["tool_name"] == "update_goal"
    assert (await decide(client, ref, approval))["accepted"]
    assert (await settle(client, ref, run))["status"] == "completed"
    blocked = model_tool_output(peer.scoped_outputs["bloquear objetivo"][0])["goal"]
    assert blocked["goal_id"] == created["goal_id"]
    assert blocked["status"] == "blocked" and blocked["revision"] == 2

    run = await _start(client, peer, ref, "revisión antigua", "update_goal", {
        "expected_revision": 1, "status": "complete",
    })
    assert (await decide(client, ref, await pending_approval(client, ref, run)))["accepted"]
    assert (await settle(client, ref, run))["status"] == "completed"
    rejected = peer.scoped_outputs["revisión antigua"][0]
    assert rejected["success"] is False
    assert json.loads(rejected["contentItems"][0]["text"])["error"] == (
        "session_goal_revision_changed"
    )
    assert service.store.get_session_goal(target)["revision"] == 2


async def test_goal_tools_hidden_in_temporary_chats_and_for_collaborators(product_connection):
    service, owner, peer, _, _, clients = product_connection
    await initialize(owner)
    ref = await new_session(owner)
    key = ClientIdentity.generate()
    review = await owner.call("clients.review", {"public_key": key.public_key,
                                               "scope": "owner", "expected_revision": 1})
    await owner.call("clients.admit", {field: review[field]
                                      for field in ("review_id", "review_digest")})
    other = LocalRpcClient(service.directory, identity=key, max_frame_bytes=1024 * 1024)
    clients.append(other)
    await other.connect()
    await coordinate(owner, ref, "session.member", {
        "member_id": key.client_id, "role": "collaborate", "expected_revision": 1,
    })
    original = peer.chat
    offers = {}

    async def capture(message, **options):
        offers[message] = {row["name"] for row in options["tool_specs"]}
        return await original(message, **options)

    peer.chat = capture
    temporary = await new_session(owner, temporary=True)
    for actor, scope, message in ((owner, ref, "dueño"), (other, ref, "colaborador"),
                                  (owner, temporary, "temporal")):
        run = (await actor.call("runs.start", {**scope, "message": message}))["run_id"]
        assert (await settle(actor, scope, run))["status"] == "completed"
    assert SESSION_GOAL_TOOL_NAMES <= offers["dueño"]
    assert SESSION_GOAL_TOOL_NAMES.isdisjoint(offers["colaborador"])
    assert SESSION_GOAL_TOOL_NAMES.isdisjoint(offers["temporal"])


def test_goal_events_cannot_be_forged_and_survive_reopen(tmp_path):
    directory = tmp_path.resolve()
    directory.chmod(0o700)
    path = directory / "jarvis.sqlite3"
    with StateStore(path) as store:
        ref = store.create_session("Prueba").ref
        run = store.create_run(ref)
        store.set_run_status(ref, run.run_id, "running")
        with pytest.raises(StateError, match="reserved_event_kind"):
            store.append_event(ref, run.run_id, "session_goal.complete", {"revision": 99})
        goal = store.create_session_goal(ref, run.run_id, objective="Prueba persistente")
        with pytest.raises(StateError, match="session_goal_already_exists"):
            store.create_session_goal(ref, run.run_id, objective="Duplicado")
        store.finish_run(ref, run.run_id, status="completed", receipt={})

    with StateStore(path) as reopened:
        assert reopened.get_session_goal(ref) == goal
        run = reopened.create_run(ref)
        reopened.set_run_status(ref, run.run_id, "running")
        completed = reopened.update_session_goal(ref, run.run_id, expected_revision=1,
                                                 status="complete")
        with pytest.raises(StateError, match="session_goal_transition_invalid"):
            reopened.update_session_goal(ref, run.run_id, expected_revision=2,
                                         status="blocked", note="Posterior")
        assert reopened.get_session_goal(ref) == completed
