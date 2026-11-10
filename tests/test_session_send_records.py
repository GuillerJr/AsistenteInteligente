"""Exercise the durable send ledger with explicit synthetic sessions and runs."""

import json
from uuid import uuid4

import pytest

from jarvis_core.session_send_records import SESSION_SEND_EVENTS
from jarvis_core.state import SessionRef, StateError, StateLimits, StateStore

OWNER = "1" * 64
MESSAGE_HASH = "2" * 64
ORIGIN_BINDING = {"workspace_id": "3" * 32, "security_generation": 4}


def _active(store, ref, *, run_id=None):
    run = store.create_run(ref, run_id=run_id, user_text="Turno sintético")
    return store.set_run_status(ref, run.run_id, "running")


def _finished(store, ref, run_id, *, cleanup=True):
    return store.finish_run(ref, run_id, status="completed", receipt={"cleanup_confirmed": cleanup})


def _target(store, ref):
    return {"session_id": ref.session_id, "expected_title": store.get_session(ref).title,
            "expected_revision": 1, "agent_revision": 1, **ORIGIN_BINDING}


def _record(store, origin, source_run_id, target, *, mode="followup", send_id=None,
            target_run_id=None, predecessor=None, owner=OWNER):
    send_id = send_id or uuid4().hex
    return store.record_session_send(
        origin, source_run_id, send_id=send_id, owner=owner, origin_binding=ORIGIN_BINDING,
        target=target, target_run_id=target_run_id or send_id, mode=mode,
        message_sha256=MESSAGE_HASH, predecessor=predecessor,
    )


def _prior_send(store, origin, target):
    source = _active(store, origin).run_id
    intent = _record(store, origin, source, _target(store, target))
    target_run = _active(store, target, run_id=intent["target_run_id"]).run_id
    _finished(store, target, target_run)
    store.settle_session_send(origin, source, intent["send_id"], status="completed")
    _finished(store, origin, source)
    return {"source_run_id": source, "send_id": intent["send_id"]}


@pytest.fixture
def state_path(tmp_path):
    return tmp_path.resolve() / "send-profile" / "sessions.sqlite3"


def test_send_records_keep_exact_source_and_unconfirmed_restart(state_path):
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        other = store.create_session("Otro origen").ref
        source = _active(store, origin).run_id
        intent = _record(store, origin, source, _target(store, target))
        assert store.session_send_record(origin, source, intent["send_id"]) == {
            "intent": intent, "receipt": None,
        }
        assert intent["owner"] == OWNER and intent["message_sha256"] == MESSAGE_HASH
        assert "Turno sintético" not in json.dumps(intent, ensure_ascii=False)
        assert not store.list_runs(target)
        with pytest.raises(StateError, match=r"^run_not_found$"):
            store.session_send_record(other, source, intent["send_id"])
        with pytest.raises(StateError, match=r"^session_send_not_found$"):
            store.session_send_record(origin, _active(store, origin).run_id, intent["send_id"])

    with StateStore(state_path) as reopened:
        assert reopened.get_run(origin, source).outcome == "unknown"
        assert reopened.session_send_record(origin, source, intent["send_id"]) == {
            "intent": intent, "receipt": None,
        }
        assert not reopened.list_runs(target)
        with pytest.raises(StateError, match=r"^run_already_settled$"):
            reopened.settle_session_send(origin, source, intent["send_id"], status="unknown")


def test_send_receipt_is_one_use_and_checks_durable_target_cleanup(state_path):
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        source = _active(store, origin).run_id
        snapshot = _target(store, target)
        intent = _record(store, origin, source, snapshot)
        with pytest.raises(StateError, match=r"^session_send_already_recorded$"):
            _record(store, origin, _active(store, origin).run_id, snapshot,
                    send_id=intent["send_id"])
        target_run = _active(store, target, run_id=intent["target_run_id"]).run_id
        _finished(store, target, target_run, cleanup=False)
        with pytest.raises(StateError, match=r"^session_send_target_unconfirmed$"):
            store.settle_session_send(origin, source, intent["send_id"], status="completed")
        receipt = store.settle_session_send(origin, source, intent["send_id"], status="unknown")
        with pytest.raises(StateError, match=r"^session_send_already_settled$"):
            store.settle_session_send(origin, source, intent["send_id"], status="unknown")

    with StateStore(state_path) as reopened:
        assert reopened.session_send_record(origin, source, intent["send_id"])["receipt"] == receipt


def test_resume_consumes_the_exact_completed_predecessor_once(state_path):
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        prior = _prior_send(store, origin, target)
        snapshot = _target(store, target)
        source = _active(store, origin).run_id
        with pytest.raises(StateError, match=r"^session_send_predecessor_unavailable$"):
            _record(store, origin, source, snapshot, mode="resume", predecessor=prior,
                    owner="4" * 64)
        assert not {event.kind for event in store.list_events(origin, source)} & SESSION_SEND_EVENTS
        intent = _record(store, origin, source, snapshot, mode="resume", predecessor=prior)
        assert intent["predecessor"] == prior
        store.settle_session_send(origin, source, intent["send_id"], status="unknown")

    with StateStore(state_path) as reopened:
        new_source = _active(reopened, origin).run_id
        with pytest.raises(StateError, match=r"^session_send_predecessor_consumed$"):
            _record(reopened, origin, new_source, snapshot, mode="resume", predecessor=prior)
        assert len(reopened.list_runs(target)) == 1


def test_resume_rejects_superseded_run_even_if_clock_moves_backward(state_path, monkeypatch):
    monkeypatch.setattr("jarvis_core.state.time.time_ns", lambda: 100)
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        prior = _prior_send(store, origin, target)
        monkeypatch.setattr("jarvis_core.state.time.time_ns", lambda: 1)
        newer = _active(store, target).run_id
        _finished(store, target, newer)
        assert store.latest_session_run(target).run_id == newer
        source = _active(store, origin).run_id
        with pytest.raises(StateError, match=r"^session_send_predecessor_unavailable$"):
            _record(store, origin, source, _target(store, target), mode="resume", predecessor=prior)


def test_resume_claim_rolls_back_when_source_event_budget_rejects_intent(state_path):
    with StateStore(state_path, limits=StateLimits(max_events_per_run=5)) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        prior = _prior_send(store, origin, target)
        source = _active(store, origin).run_id
        store.append_event(origin, source, "fixture.capacity", {})
        with pytest.raises(StateError, match=r"^capacity_exceeded$"):
            _record(store, origin, source, _target(store, target), mode="resume", predecessor=prior)
        assert not {event.kind for event in store.list_events(origin, source)} & SESSION_SEND_EVENTS
        new_source = _active(store, origin).run_id
        _record(store, origin, new_source, _target(store, target), mode="resume", predecessor=prior)
        assert len(store.list_runs(target)) == 1


def test_steering_receipt_keeps_acceptance_separate_from_target_completion(state_path):
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        target = store.create_session("Destino").ref
        other = store.create_session("Otro destino").ref
        source = _active(store, origin).run_id
        target_run = _active(store, target).run_id
        with pytest.raises(StateError, match=r"^run_not_found$"):
            _record(store, origin, source, _target(store, other), mode="steer",
                    target_run_id=target_run)
        intent = _record(store, origin, source, _target(store, target), mode="steer",
                         target_run_id=target_run)
        with pytest.raises(StateError, match=r"^session_send_invalid_receipt$"):
            store.settle_session_send(origin, source, intent["send_id"], status="accepted")
        with pytest.raises(StateError, match=r"^session_send_target_unconfirmed$"):
            store.settle_session_send(origin, source, intent["send_id"], status="completed",
                                      steering_status="accepted")
        receipt = store.settle_session_send(origin, source, intent["send_id"], status="accepted",
                                            steering_status="accepted")
        assert receipt["status"] == "accepted"
        assert store.get_run(target, target_run).outcome == "pending"


@pytest.mark.parametrize("kind", sorted(SESSION_SEND_EVENTS))
def test_generic_event_api_cannot_forge_send_records(state_path, kind):
    with StateStore(state_path) as store:
        origin = store.create_session("Origen").ref
        source = _active(store, origin).run_id
        with pytest.raises(StateError, match=r"^reserved_event_kind$"):
            store.append_event(origin, source, kind, {})


def test_temporary_origins_are_rejected_before_any_disk_access(state_path):
    origin = SessionRef(uuid4().hex, temporary=True)
    source, send_id = uuid4().hex, uuid4().hex
    with StateStore(state_path) as store:
        with pytest.raises(StateError, match=r"^session_send_requires_durable$"):
            store.session_send_record(origin, source, send_id)
        with pytest.raises(StateError, match=r"^session_send_requires_durable$"):
            store.settle_session_send(origin, source, send_id, status="unknown")
        with pytest.raises(StateError, match=r"^session_send_requires_durable$"):
            _record(store, origin, source, {}, send_id=send_id)
    assert not state_path.parent.exists()
