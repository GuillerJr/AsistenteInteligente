"""Exercise the durable handoff protocol against synthetic session state."""

import hashlib
import json
import time
from uuid import uuid4

import pytest

from jarvis_core.session_yield_records import SESSION_YIELD_EVENTS
from jarvis_core.state import SessionRef, StateError, StateLimits, StateStore

OWNER = "1" * 64
WORKSPACE = "2" * 32
MESSAGE_HASH = "3" * 64


def _active(store, ref, *, user_text="Solicitud original sintética"):
    run = store.create_run(ref, user_text=user_text)
    return store.set_run_status(ref, run.run_id, "running").run_id


def _binding(store, ref):
    return {"session_id": ref.session_id, "expected_title": store.get_session(ref).title,
            "expected_revision": 1, "workspace_id": WORKSPACE, "security_generation": 2,
            "agent_revision": 3}


def _record(store, source, run, controller, **overrides):
    settings = {"yield_id": uuid4().hex, "owner": OWNER, "source_binding": _binding(store, source),
                "controller_binding": _binding(store, controller),
                "expires_at_ns": time.time_ns() + 30_000_000_000, "checkpoint": "Punto privado",
                "history": [{"type": "message", "role": "assistant",
                             "content": [{"type": "output_text", "text": "Antecedente"}]}],
                "context_revision": store.list_messages(source)[-1].sequence}
    return store.record_session_yield(source, run, **(settings | overrides))


def _finish(store, source, run, intent, **overrides):
    handoff = {"yield_id": intent["yield_id"],
               "controller_session_id": intent["controller_binding"]["session_id"],
               "expires_at_ns": intent["expires_at_ns"]}
    return store.finish_run(source, run, status="completed", receipt={
        "cleanup_confirmed": True, "answer": None, "turn_handoff": handoff,
    } | overrides)


def _claim(store, source, run, intent, controller, controller_run, **overrides):
    settings = {"controller": controller, "controller_run_id": controller_run, "owner": OWNER,
                "source_binding": _binding(store, source),
                "controller_binding": _binding(store, controller),
                "successor_run_id": uuid4().hex, "message_sha256": MESSAGE_HASH}
    return store.claim_session_yield(source, run, intent["yield_id"], **(settings | overrides))


@pytest.fixture
def state_path(tmp_path):
    return tmp_path.resolve() / "yield-profile" / "sessions.sqlite3"


def test_yield_preserves_text_and_sanitized_prior_effects_but_needs_terminal_proof(state_path):
    with StateStore(state_path) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        other = store.create_session("Otro chat").ref
        run = _active(store, source)
        effect = {"operation_id": uuid4().hex, "tool_name": "write_file", "succeeded": True,
                  "effect_status": "known"}
        store.append_event(source, run, "tool.completed", {
            "receipt": {**effect, "output": "salida no autorizada para la cápsula",
                        "verified": True},
        })
        intent = _record(store, source, run, controller)
        assert intent["user_message"] == "Solicitud original sintética"
        assert intent["checkpoint"] == "Punto privado"
        assert intent["history"][0]["content"][0]["text"] == "Antecedente"
        assert intent["prior_effects"] == [effect]
        assert "salida no autorizada" not in json.dumps(intent)
        assert store.session_yield_record(source, run, intent["yield_id"]) == {
            "intent": intent, "status": "closing", "claim": None,
        }
        with pytest.raises(StateError, match=r"^run_not_found$"):
            store.session_yield_record(other, run, intent["yield_id"])
        controller_run = _active(store, controller)
        with pytest.raises(StateError, match=r"^session_yield_closing$"):
            _claim(store, source, run, intent, controller, controller_run)
        _finish(store, source, run, intent)
        assert store.session_yield_record(source, run, intent["yield_id"])["status"] == "ready"


@pytest.mark.parametrize("missing_proof", ["restart", "missing", "bad_cleanup", "final_answer"])
def test_incomplete_or_forged_handoff_stays_unavailable_after_restart(state_path, missing_proof):
    with StateStore(state_path) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        run = _active(store, source)
        intent = _record(store, source, run, controller)
        if missing_proof == "missing":
            _finish(store, source, run, intent, turn_handoff=None)
        elif missing_proof == "bad_cleanup":
            _finish(store, source, run, intent, cleanup_confirmed=False)
        elif missing_proof == "final_answer":
            _finish(store, source, run, intent, answer="Resultado final")
    with StateStore(state_path) as reopened:
        assert reopened.session_yield_record(source, run, intent["yield_id"])["status"] == "unknown"
        controller_run = _active(reopened, controller)
        with pytest.raises(StateError, match=r"^session_yield_unknown$"):
            _claim(reopened, source, run, intent, controller, controller_run)


def test_claim_is_exact_once_and_survives_losing_the_controller_and_restart(state_path):
    with StateStore(state_path) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        run = _active(store, source)
        intent = _record(store, source, run, controller)
        terminal = _finish(store, source, run, intent)
        controller_run = _active(store, controller)
        with pytest.raises(StateError, match=r"^session_yield_scope_changed$"):
            _claim(store, source, run, intent, controller, controller_run, owner="4" * 64)
        with pytest.raises(StateError, match=r"^session_yield_scope_changed$"):
            _claim(store, source, run, intent, controller, controller_run,
                   source_binding={**intent["source_binding"], "security_generation": 3})
        claim = _claim(store, source, run, intent, controller, controller_run)
        assert store.get_run(source, run) == terminal
        assert store.session_yield_record(source, run, intent["yield_id"])["claim"] == claim
        with pytest.raises(StateError, match=r"^session_yield_claimed$"):
            _claim(store, source, run, intent, controller, controller_run)
        store.finish_run(controller, controller_run, status="failed", receipt={}, outcome="unknown")
        store.delete_session(controller)

    with StateStore(state_path) as reopened:
        record = reopened.session_yield_record(source, run, intent["yield_id"])
        assert record == {"intent": intent, "status": "claimed", "claim": claim}
        assert reopened.get_run(source, run) == terminal
        assert reopened.list_runs(source) == (terminal,)


@pytest.mark.parametrize("change", ["new_message", "new_run", "expiry"])
def test_expiry_and_later_source_edits_block_the_cut(state_path, monkeypatch, change):
    with StateStore(state_path) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        run = _active(store, source)
        intent = _record(store, source, run, controller)
        _finish(store, source, run, intent)
        if change == "new_message":
            store.append_message(source, "user", "Nuevo contexto")
        elif change == "new_run":
            # Even a later run without a new message supersedes the old cut.
            _active(store, source, user_text=None)
        else:
            monkeypatch.setattr("jarvis_core.session_yield_records.time.time_ns",
                                lambda: intent["expires_at_ns"])
        controller_run = _active(store, controller)
        expected = "expired" if change == "expiry" else "superseded"
        assert store.session_yield_record(source, run, intent["yield_id"])["status"] == expected
        with pytest.raises(StateError, match=rf"^session_yield_{expected}$"):
            _claim(store, source, run, intent, controller, controller_run)


def test_yield_refuses_unconfirmed_effects_and_missing_context_capacity(state_path):
    with StateStore(state_path, limits=StateLimits(max_events_per_run=7)) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        run = _active(store, source)
        store.append_event(source, run, "tool.completed", {"receipt": {
            "operation_id": uuid4().hex, "tool_name": "write_file", "succeeded": False,
            "effect_status": "unknown",
        }})
        with pytest.raises(StateError, match=r"^session_yield_prior_effect_unavailable$"):
            _record(store, source, run, controller)
        store.append_event(source, run, "fixture.capacity", {})
        with pytest.raises(StateError, match=r"^capacity_exceeded$"):
            _record(store, source, run, controller)
        assert not {event.kind for event in store.list_events(source, run)} & SESSION_YIELD_EVENTS


@pytest.mark.parametrize("accepted", [True, False])
def test_yield_retains_accepted_native_steering_and_rejects_uncertainty(state_path, accepted):
    with StateStore(state_path) as store:
        source = store.create_session("Origen").ref
        controller = store.create_session("Control").ref
        run = _active(store, source)
        message = "Corrección exacta del dueño"
        steering = {"request_id": uuid4().hex, "message": message,
                    "message_sha256": hashlib.sha256(message.encode()).hexdigest()}
        store.append_event(source, run, "steering.intent", {
            **steering, "thread_id": "hilo-exacto", "turn_id": "turno-exacto",
            "permits_replay": False,
        })
        if accepted:
            store.append_event(source, run, "steering.receipt", {
                "request_id": steering["request_id"], "status": "accepted", "permits_replay": False,
            })
            intent = _record(store, source, run, controller)
            assert intent["steering"] == [{**steering, "status": "accepted"}]
        else:
            with pytest.raises(StateError, match=r"^session_yield_steering_unconfirmed$"):
                _record(store, source, run, controller)


@pytest.mark.parametrize("kind", sorted(SESSION_YIELD_EVENTS))
def test_generic_events_cannot_forge_yield_and_temporary_lookup_cannot_open_disk(state_path, kind):
    with StateStore(state_path) as store:
        temporary = SessionRef(uuid4().hex, temporary=True)
        with pytest.raises(StateError, match=r"^session_yield_requires_durable$"):
            store.session_yield_record(temporary, uuid4().hex, uuid4().hex)
        assert not state_path.parent.exists()
        source = store.create_session("Origen").ref
        run = _active(store, source)
        with pytest.raises(StateError, match=r"^reserved_event_kind$"):
            store.append_event(source, run, kind, {})
