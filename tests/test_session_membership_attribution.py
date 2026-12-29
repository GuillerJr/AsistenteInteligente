"""A-17: signed clients, durable approval evidence and session-only revocation."""

from uuid import uuid4

import pytest
from test_product_service import (
    ProductPeer,
    coordinate,
    decide,
    initialize,
    new_session,
    pending_approval,
    product_connection,
    settle,
)

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService
from jarvis_core.state import SessionRef, StateError, StateStore

__all__ = ["product_connection"]


async def _require_removed(client, ref, run):
    params = {**ref, "run_id": run}
    for method, arguments in (
        ("runs.get", params), ("sessions.messages", ref), ("events.poll", params),
        ("approvals.list", params), ("product.snapshot", ref),
        ("runs.start", {**ref, "message": "No debe salir del servicio"}),
    ):
        with pytest.raises(RpcError) as denied:
            await client.call(method, arguments)
        assert denied.value.code == -32041
        assert denied.value.message == "coordination_access_denied"
    assert (await client.call("sessions.list", {}))["sessions"] == []


async def test_signed_roles_follow_exact_operation_and_removal_precedes_cold_read(
        product_connection):
    service, owner, peer, _, owner_key, _ = product_connection
    await initialize(owner)
    ref = await new_session(owner)
    member = ClientIdentity.generate()
    review = await owner.call("clients.review", {
        "public_key": member.public_key, "scope": "owner", "expected_revision": 1,
    })
    await owner.call("clients.admit", {key: review[key] for key in ("review_id", "review_digest")})
    bound = await coordinate(owner, ref, "session.member", {
        "member_id": member.client_id, "role": "collaborate", "expected_revision": 1,
    })
    peer.scoped_calls["Dos escrituras"] = [
        ("workspace_write", {"path": path, "text": "Solo datos de prueba"})
        for path in ("una.txt", "otra.txt")
    ]
    profile = service.directory
    async with LocalRpcClient(profile, identity=member) as collaborator:
        run = (await collaborator.call("runs.start", {
            **ref, "message": "Dos escrituras",
        }))["run_id"]
        expected = []
        for client, identity in ((owner, owner_key), (collaborator, member)):
            approval = await pending_approval(client, ref, run)
            assert approval["requester_client_id"] == member.client_id
            assert await decide(client, ref, approval) == {"accepted": True}
            expected.append({
                "operation_id": approval["operation_id"], "approval_id": approval["approval_id"],
                "allow": True, "requester_client_id": member.client_id,
                "approver_client_id": identity.client_id,
            })
        assert expected[0]["operation_id"] != expected[1]["operation_id"]
        receipt = await settle(owner, ref, run)
        assert receipt == await settle(collaborator, ref, run)
        assert receipt["status"] == "completed"
        actions = receipt["action_receipts"]
        assert receipt["approval_attributions"] == expected
        assert all(item["verified"] and item["operation_id"] == decision["operation_id"]
                   for item, decision in zip(actions, expected, strict=True))
        # The IPC view must not rewrite raw tool outputs or internal reports.
        raw = service._run_value(SessionRef(ref["session_id"]), run)
        assert "approval_attributions" not in raw
        assert actions == raw["action_receipts"]
        assert member.client_id not in str(actions)
        assert member.client_id not in str(peer.scoped_outputs["Dos escrituras"])

        await coordinate(owner, ref, "session.member", {
            "member_id": member.client_id, "role": "remove", "expected_revision": bound["revision"],
        })
        await _require_removed(collaborator, ref, run)
        assert receipt == await settle(owner, ref, run)
    await owner.aclose()
    await service.aclose()
    replacement = ProductPeer()
    reopened = JarvisService(profile, replacement, bootstrap_public_key=owner_key.public_key)
    replacement.service = reopened
    try:
        await reopened.start()
        # This is still a valid client key. No owner has called product.initialize.
        async with LocalRpcClient(profile, identity=member) as collaborator:
            await _require_removed(collaborator, ref, run)
        async with LocalRpcClient(profile, identity=owner_key) as signed:
            assert receipt == await settle(signed, ref, run)
        assert replacement.calls == []
    finally:
        await reopened.aclose()


def test_decision_projection_excludes_partial_wrong_actor_or_ambiguous_evidence(tmp_path):
    with StateStore(tmp_path.resolve() / "private" / "jarvis.sqlite3") as store:
        ref = store.create_session("Prueba").ref
        run = store.create_run(ref).run_id
        requester, approver = "a" * 64, "b" * 64

        def pair(**changes):
            ask = {
                "approval_id": uuid4().hex, "operation_id": uuid4().hex,
                "digest": "c" * 64, "allow": True, "grants_model_identity": False,
                "requester_client_id": requester, "approver_client_id": approver,
            }
            ack = {"approval_id": ask["approval_id"], "approver_client_id": approver,
                   "accepted": True, **changes}
            return ask, ack

        def record(ask, ack):
            store.append_event(ref, run, "approval.decision_requested", ask)
            store.append_event(ref, run, "approval.decision_recorded", ack)

        store.append_event(ref, run, "approval.decision_requested", pair()[0])
        record(*pair(accepted=False))
        record(*pair(approver_client_id=requester))
        record(*pair(approval_id=uuid4().hex))
        ask, ack = pair()
        record({**ask, "requester_client_id": None}, ack)
        record({**ask, "allow": False}, ack)
        assert store.approval_attributions(ref, run) == {}
        valid, confirmed = pair()
        record(valid, confirmed)
        assert list(store.approval_attributions(ref, run)) == [valid["operation_id"]]
        unrelated = store.create_session("Otra").ref
        with pytest.raises(StateError, match="run_not_found"):
            store.approval_attributions(unrelated, run)
        duplicate, another = pair()
        record({**duplicate, "operation_id": valid["operation_id"]}, another)
        assert store.approval_attributions(ref, run) == {}
