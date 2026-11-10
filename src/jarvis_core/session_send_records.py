"""Durable cross-session send intent and receipt records owned by the source run.

The existing event table supplies atomic custody and one-use continuation
claims without a new schema. These records contain reviewed target metadata and
hashes. Reading a record supplies correlation, never permission or execution.
"""

from __future__ import annotations

import hashlib
import json
import re

_INTENT = "session_send.intent"
_RECEIPT = "session_send.receipt"
_RESUME_CLAIM = "session_send.resume_claim"
SESSION_SEND_EVENTS = frozenset({_INTENT, _RECEIPT, _RESUME_CLAIM})
_MODES = frozenset({"followup", "steer", "resume"})
_RESULTS = frozenset({"accepted", "completed", "failed", "unknown"})
_BINDING_FIELDS = frozenset({"workspace_id", "security_generation"})
_TARGET_FIELDS = _BINDING_FIELDS | {
    "session_id", "expected_title", "expected_revision", "agent_revision",
}


def _validate_binding(value, *, target=False):
    from jarvis_core.state import StateError, _identity

    if type(value) is not dict or value.keys() != (_TARGET_FIELDS if target else _BINDING_FIELDS):
        raise StateError("session_send_invalid_binding")
    _identity(value["workspace_id"])
    revisions = {"security_generation": 0}
    if target:
        _identity(value["session_id"])
        revisions.update(expected_revision=1, agent_revision=1)
    if any(type(value[key]) is not int or not minimum <= value[key] <= 2**53 - 1
           for key, minimum in revisions.items()):
        raise StateError("session_send_invalid_binding")


class SessionSendRecords:
    """Uses the private transaction and validation primitives of StateStore."""

    def _send_origin(self, ref, run_id, send_id):
        from jarvis_core.state import StateError, _identity

        self._ref(ref)
        if ref.temporary:
            raise StateError("session_send_requires_durable")
        _identity(run_id)
        _identity(send_id)

    @staticmethod
    def _latest_session_run(connection, ref):
        # Existing ordinary table rows are inserted in run admission order.
        # Use that order for a live predecessor cut even if the clock moved.
        return connection.execute(
            "SELECT * FROM runs WHERE session_id=? ORDER BY rowid DESC LIMIT 1",
            (ref.session_id,),
        ).fetchone()

    def latest_session_run(self, ref):
        from jarvis_core.state import RunRecord

        self._ref(ref)
        with self._transaction(ref.temporary) as connection:
            self._session(connection, ref)
            row = self._latest_session_run(connection, ref)
            return RunRecord(**dict(row)) if row is not None else None

    @staticmethod
    def _send_record(connection, source_run_id, send_id):
        from jarvis_core.state import StateError

        row = connection.execute(
            "SELECT payload_json FROM events WHERE event_id=? AND run_id=? AND kind=?",
            (send_id, source_run_id, _INTENT),
        ).fetchone()
        if row is None:
            raise StateError("session_send_not_found")
        receipt = connection.execute(
            "SELECT payload_json FROM events WHERE run_id=? AND kind=? "
            "AND json_extract(payload_json,'$.send_id')=?",
            (source_run_id, _RECEIPT, send_id),
        ).fetchone()
        return {"intent": json.loads(row["payload_json"]),
                "receipt": json.loads(receipt["payload_json"]) if receipt else None}

    def session_send_record(self, origin, source_run_id, send_id):
        """Read exactly one operation in the supplied source conversation."""
        self._send_origin(origin, source_run_id, send_id)
        with self._transaction(False) as connection:
            self._run(connection, origin, source_run_id)
            return self._send_record(connection, source_run_id, send_id)

    @staticmethod
    def _known_completed(run):
        return (run is not None and run["status"] == "completed" and run["outcome"] == "known"
                and json.loads(run["receipt_json"]).get("cleanup_confirmed") is True)

    def _claim_send_predecessor(self, connection, source_run_id, intent, target_ref):
        from jarvis_core.state import StateError

        previous = intent["predecessor"]
        record = self._send_record(connection, previous["source_run_id"], previous["send_id"])
        earlier = record["intent"]
        latest = self._latest_session_run(connection, target_ref)
        if (earlier["mode"] not in {"followup", "resume"}
                or any(earlier[key] != intent[key] for key in (
                    "owner", "source_session_id", "origin_binding", "target"))
                or record["receipt"] is None or record["receipt"]["status"] != "completed"
                or not self._known_completed(latest)
                or latest["run_id"] != earlier["target_run_id"]):
            raise StateError("session_send_predecessor_unavailable")
        # The claim lives on the new run. It never edits a terminal predecessor.
        claim_id = hashlib.sha256(
            f"jarvis.session_send.resume_claim:{previous['send_id']}".encode(),
        ).hexdigest()[:32]
        if connection.execute("SELECT 1 FROM events WHERE event_id=?", (claim_id,)).fetchone():
            raise StateError("session_send_predecessor_consumed")
        self._insert_event(connection, source_run_id, _RESUME_CLAIM,
                           self._json({"send_id": intent["send_id"], "predecessor": previous}),
                           event_id=claim_id)

    def record_session_send(self, origin, source_run_id, *, send_id, owner, origin_binding,
                            target, target_run_id, mode, message_sha256, predecessor=None):
        """Bind the exact destination before any provider or runtime effect."""
        from jarvis_core.state import SessionRef, StateError, _identity

        self._send_origin(origin, source_run_id, send_id)
        _identity(target_run_id)
        if (type(mode) is not str or mode not in _MODES
                or any(type(item) is not str or re.fullmatch(r"[a-f0-9]{64}", item) is None
                       for item in (owner, message_sha256))):
            raise StateError("session_send_invalid_intent")
        _validate_binding(origin_binding)
        _validate_binding(target, target=True)
        title = self._text(target["expected_title"], nonempty=True)
        if (len(title.encode()) > 512 or target["session_id"] == origin.session_id
                or origin_binding["workspace_id"] != target["workspace_id"]):
            raise StateError("session_send_invalid_target")
        if mode == "resume":
            if type(predecessor) is not dict or predecessor.keys() != {"source_run_id", "send_id"}:
                raise StateError("session_send_invalid_predecessor")
            _identity(predecessor["source_run_id"])
            _identity(predecessor["send_id"])
        elif predecessor is not None:
            raise StateError("session_send_invalid_predecessor")
        intent = {"send_id": send_id, "source_session_id": origin.session_id,
                  "source_run_id": source_run_id, "owner": owner, "origin_binding": origin_binding,
                  "target": target, "target_run_id": target_run_id, "mode": mode,
                  "message_sha256": message_sha256, "predecessor": predecessor}
        payload_json = self._json(intent)
        target_ref = SessionRef(target["session_id"])
        with self._transaction(False) as connection:
            if (self._run(connection, origin, source_run_id)["status"] != "running"
                    or self._session(connection, origin)["archived"]):
                raise StateError("session_send_source_unavailable")
            if connection.execute("SELECT 1 FROM events WHERE event_id=?", (send_id,)).fetchone():
                raise StateError("session_send_already_recorded")
            session = self._session(connection, target_ref)
            if session["archived"] or session["title"] != title:
                raise StateError("session_send_target_changed")
            if mode == "steer":
                if self._run(connection, target_ref, target_run_id)["status"] != "running":
                    raise StateError("session_send_target_unavailable")
            else:
                target_active = connection.execute(
                    "SELECT 1 FROM runs WHERE session_id=? AND receipt_json IS NULL LIMIT 1",
                    (target_ref.session_id,),
                ).fetchone()
                if target_active is not None:
                    raise StateError("session_send_target_unavailable")
                if connection.execute("SELECT 1 FROM runs WHERE run_id=?", (target_run_id,)
                                      ).fetchone():
                    raise StateError("session_send_target_run_conflict")
            if predecessor is not None:
                self._run(connection, origin, predecessor["source_run_id"])
                self._claim_send_predecessor(connection, source_run_id, intent, target_ref)
            self._insert_event(connection, source_run_id, _INTENT, payload_json, event_id=send_id)
        return intent

    def settle_session_send(self, origin, source_run_id, send_id, *, status, steering_status=None):
        """Publish one outcome. Missing receipts stay uncertain on restart."""
        from jarvis_core.state import _ACTIVE, SessionRef, StateError

        self._send_origin(origin, source_run_id, send_id)
        if (type(status) is not str or status not in _RESULTS
                or (steering_status is not None and (
                    type(steering_status) is not str
                    or steering_status not in {"accepted", "unknown"}))
                or (status == "accepted" and steering_status != "accepted")):
            raise StateError("session_send_invalid_receipt")
        receipt = {"send_id": send_id, "status": status, "steering_status": steering_status}
        with self._transaction(False) as connection:
            if self._run(connection, origin, source_run_id)["status"] not in _ACTIVE:
                raise StateError("run_already_settled")
            record = self._send_record(connection, source_run_id, send_id)
            if record["receipt"] is not None:
                raise StateError("session_send_already_settled")
            intent = record["intent"]
            if steering_status is not None and intent["mode"] != "steer":
                raise StateError("session_send_invalid_receipt")
            if status == "completed":
                ref = SessionRef(intent["target"]["session_id"])
                if not self._known_completed(self._run(connection, ref, intent["target_run_id"])):
                    raise StateError("session_send_target_unconfirmed")
            self._insert_event(connection, source_run_id, _RECEIPT, self._json(receipt))
        return receipt
