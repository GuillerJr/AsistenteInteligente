"""Durable turn handoff records, using the existing run and event tables.

An intent alone never establishes a resumable turn. Only the source run's
known terminal handoff receipt can do that. A claim lives on the source run,
so deleting the controller or losing the dispatch response cannot reopen it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

_INTENT = "session_yield.intent"
_CLAIM = "session_yield.claim"
SESSION_YIELD_EVENTS = frozenset({_INTENT, _CLAIM})
_BINDING_FIELDS = frozenset({
    "session_id", "expected_title", "expected_revision", "workspace_id",
    "security_generation", "agent_revision",
})
_ONE_HOUR_NS = 3_600_000_000_000


def _claim_id(yield_id):
    return hashlib.sha256(f"jarvis.session_yield.claim:{yield_id}".encode()).hexdigest()[:32]


class SessionYieldRecords:
    """Use StateStore's private transaction and validation primitives."""

    def _yield_source(self, ref, run_id, yield_id):
        from jarvis_core.state import StateError, _identity

        self._ref(ref)
        if ref.temporary:
            raise StateError("session_yield_requires_durable")
        _identity(run_id)
        _identity(yield_id)

    def _validate_yield_binding(self, value):
        from jarvis_core.state import StateError, _identity

        if type(value) is not dict or value.keys() != _BINDING_FIELDS:
            raise StateError("session_yield_invalid_binding")
        _identity(value["session_id"])
        _identity(value["workspace_id"])
        title = self._text(value["expected_title"], nonempty=True)
        minimums = {"expected_revision": 1, "security_generation": 0, "agent_revision": 1}
        if len(title.encode()) > 512 or any(
            type(value[key]) is not int or not minimum <= value[key] <= 2**53 - 1
            for key, minimum in minimums.items()
        ):
            raise StateError("session_yield_invalid_binding")

    def _validate_yield_history(self, history):
        from jarvis_core.state import StateError

        if type(history) is not list or len(history) > 98:
            raise StateError("session_yield_invalid_history")
        for item in history:
            if (type(item) is not dict or item.keys() != {"type", "role", "content"}
                    or item["type"] != "message" or item["role"] not in ("user", "assistant")
                    or type(item["content"]) is not list or len(item["content"]) != 1):
                raise StateError("session_yield_invalid_history")
            content = item["content"][0]
            content_type = "input_text" if item["role"] == "user" else "output_text"
            if (type(content) is not dict or content.keys() != {"type", "text"}
                    or content["type"] != content_type):
                raise StateError("session_yield_invalid_history")
            self._text(content["text"])
        if len(self._json({"history": history}).encode()) > 16_020:
            raise StateError("session_yield_history_too_large")

    @staticmethod
    def _yield_context_revision(connection, source):
        return connection.execute(
            "SELECT coalesce(max(sequence),0) FROM messages WHERE session_id=?",
            (source.session_id,),
        ).fetchone()[0]

    @staticmethod
    def _yield_prior_effects(connection, run_id):
        from jarvis_core.state import StateError, _identity

        effects = []
        rows = connection.execute(
            "SELECT payload_json FROM events WHERE run_id=? AND kind='tool.completed' "
            "ORDER BY sequence LIMIT 33", (run_id,),
        )
        for row in rows:
            receipt = json.loads(row["payload_json"]).get("receipt")
            if (len(effects) >= 32 or type(receipt) is not dict
                    or receipt.get("effect_status") != "known"
                    or type(receipt.get("succeeded")) is not bool
                    or type(receipt.get("tool_name")) is not str
                    or re.fullmatch(r"[a-z][a-z0-9_]{2,63}", receipt["tool_name"]) is None):
                raise StateError("session_yield_prior_effect_unavailable")
            _identity(receipt.get("operation_id"))
            effects.append({key: receipt[key] for key in (
                "operation_id", "tool_name", "succeeded", "effect_status",
            )})
        return effects

    def _yield_current_steering(self, connection, source, run_id):
        from jarvis_core.state import StateError

        if connection.execute("SELECT 1 FROM events WHERE run_id=? AND kind='steering.intent'",
                              (run_id,)).fetchone() is None:
            return []
        records = self._steering_ledger(connection, source, self._context_rows(connection, source))
        current = [record for record in records if record["run_id"] == run_id]
        if not current or any(record["status"] != "accepted" for record in current):
            raise StateError("session_yield_steering_unconfirmed")
        return [{key: record[key] for key in ("request_id", "message", "message_sha256", "status")}
                for record in current]

    @staticmethod
    def _yield_session_matches(connection, ref, binding):
        session = connection.execute(
            "SELECT title,archived FROM sessions WHERE session_id=?", (ref.session_id,),
        ).fetchone()
        return bool(session is not None and not session["archived"]
                    and session["title"] == binding["expected_title"])

    def _yield_child_link(self, connection, source, run_id, controller, child):
        """Only the issuing foreground run may await its actual background delegation."""
        from jarvis_core.state import StateError, _identity

        if type(child) is not dict or child.keys() != {"goal_id", "child_run_id"}:
            raise StateError("session_yield_invalid_child")
        goal_id = _identity(child["goal_id"])
        child_id = _identity(child["child_run_id"])
        self._run(connection, source, goal_id)
        self._run(connection, controller, child_id)
        if (self._session(connection, controller)["parent_session_id"] != source.session_id
                or not connection.execute("SELECT 1 FROM events WHERE run_id=? "
                                          "AND kind='run_background_delegation'",
                                          (goal_id,)).fetchone()):
            raise StateError("session_yield_invalid_child")
        launched = connection.execute(
            "SELECT payload_json FROM events WHERE run_id=? "
            "AND kind='coordination.background_started'", (run_id,))
        linked = connection.execute(
            "SELECT payload_json FROM events WHERE run_id=? AND kind='coordination.child'",
            (goal_id,))
        if (not any(row.get("goal_id") == goal_id and row.get("parent_run_id") == goal_id
                    for row in (json.loads(event[0]) for event in launched))
                or not any(row.get("goal_id") == goal_id and row.get("run_id") == child_id
                           and row.get("session_id") == controller.session_id
                           for row in (json.loads(event[0]) for event in linked))
                or self._latest_session_run(connection, controller)["run_id"] != child_id):
            raise StateError("session_yield_invalid_child")

    def record_session_yield(self, source, run_id, *, yield_id, owner, source_binding,
                             controller_binding, expires_at_ns, checkpoint, history,
                             context_revision, child=None):
        """Freeze the reviewed textual context before ending the live turn."""
        from jarvis_core.state import SessionRef, StateError

        self._yield_source(source, run_id, yield_id)
        self._validate_yield_binding(source_binding)
        self._validate_yield_binding(controller_binding)
        self._validate_yield_history(history)
        checkpoint = self._text(checkpoint, nonempty=True)
        controller = SessionRef(controller_binding["session_id"])
        if (type(owner) is not str or re.fullmatch(r"[a-f0-9]{64}", owner) is None
                or len(checkpoint.encode()) > 4_000
                or type(expires_at_ns) is not int or not 0 < expires_at_ns <= 2**63 - 1
                or type(context_revision) is not int or not 1 <= context_revision <= 2**53 - 1
                or source_binding["session_id"] != source.session_id or controller == source
                or source_binding["workspace_id"] != controller_binding["workspace_id"]):
            raise StateError("session_yield_invalid_intent")
        with self._transaction(False) as connection:
            now = time.time_ns()
            if not now < expires_at_ns <= now + _ONE_HOUR_NS:
                raise StateError("session_yield_invalid_expiry")
            run = self._run(connection, source, run_id)
            latest = self._latest_session_run(connection, source)
            if child is not None:
                self._yield_child_link(connection, source, run_id, controller, child)
            predecessor = child["goal_id"] if child is not None else run_id
            if (run["status"] != "running" or latest["run_id"] != predecessor
                    or not self._yield_session_matches(connection, source, source_binding)
                    or not self._yield_session_matches(connection, controller, controller_binding)
                    or self._yield_context_revision(connection, source) != context_revision):
                raise StateError("session_yield_context_changed")
            if connection.execute(
                "SELECT 1 FROM events WHERE event_id=? OR (run_id=? AND kind=?) LIMIT 1",
                (yield_id, run_id, _INTENT),
            ).fetchone() is not None:
                raise StateError("session_yield_already_recorded")
            messages = connection.execute(
                "SELECT text FROM messages WHERE session_id=? AND run_id=? AND role='user' LIMIT 2",
                (source.session_id, run_id),
            ).fetchall()
            if len(messages) != 1 or len(messages[0]["text"].encode()) > 32_000:
                raise StateError("session_yield_source_message_unavailable")
            # Keep capacity for the handoff tool receipt, terminal settlement
            # and a future claim on this exact source run.
            self._capacity(connection, "SELECT count(*) FROM events WHERE run_id=?",
                           (run_id,), self.limits.max_events_per_run - 3)
            intent = {"yield_id": yield_id, "source_session_id": source.session_id,
                      "source_run_id": run_id, "owner": owner, "source_binding": source_binding,
                      "controller_binding": controller_binding, "expires_at_ns": expires_at_ns,
                      "context_revision": context_revision, "checkpoint": checkpoint,
                      "history": history, "user_message": messages[0]["text"],
                      "prior_effects": self._yield_prior_effects(connection, run_id),
                      "steering": self._yield_current_steering(connection, source, run_id)}
            if child is not None:
                intent["child"] = child
            self._insert_event(connection, run_id, _INTENT, self._json(intent), event_id=yield_id)
        return intent

    def _yield_record(self, connection, source, source_run_id, yield_id, now):
        from jarvis_core.state import _ACTIVE, SessionRef, StateError

        run = self._run(connection, source, source_run_id)
        row = connection.execute(
            "SELECT payload_json FROM events WHERE event_id=? AND run_id=? AND kind=?",
            (yield_id, source_run_id, _INTENT),
        ).fetchone()
        if row is None:
            raise StateError("session_yield_not_found")
        intent = json.loads(row["payload_json"])
        row = connection.execute(
            "SELECT payload_json FROM events WHERE event_id=? AND run_id=? AND kind=?",
            (_claim_id(yield_id), source_run_id, _CLAIM),
        ).fetchone()
        claim = json.loads(row["payload_json"]) if row else None
        proof = json.loads(run["receipt_json"]) if run["receipt_json"] is not None else {}
        controller = SessionRef(intent["controller_binding"]["session_id"])
        child = intent.get("child", {})
        handoff = {"yield_id": yield_id, "controller_session_id": controller.session_id,
                   "expires_at_ns": intent["expires_at_ns"], **child}
        if run["status"] in _ACTIVE:
            status = "closing"
        elif (run["status"] != "completed" or run["outcome"] != "known"
                or proof.get("cleanup_confirmed") is not True
                or proof.get("turn_handoff") != handoff or proof.get("answer") is not None):
            status = "unknown"
        elif claim is not None:
            status = "claimed"
        elif now >= intent["expires_at_ns"]:
            status = "expired"
        elif (self._latest_session_run(connection, source)["run_id"]
                != child.get("goal_id", source_run_id)
                or self._yield_context_revision(connection, source) != intent["context_revision"]
                or not self._yield_session_matches(connection, source, intent["source_binding"])
                or not self._yield_session_matches(
                    connection, controller, intent["controller_binding"])):
            status = "superseded"
        else:
            status = "ready"
        return {"intent": intent, "status": status, "claim": claim}

    def session_yield_record(self, source, source_run_id, yield_id):
        """Read the private exact source record without advancing its state."""
        self._yield_source(source, source_run_id, yield_id)
        with self._transaction(False) as connection:
            return self._yield_record(connection, source, source_run_id, yield_id, time.time_ns())

    def claim_session_yield(self, source, source_run_id, yield_id, *, controller,
                            controller_run_id, owner, source_binding, controller_binding,
                            successor_run_id, message_sha256, child=None):
        """Consume the exact confirmed handoff before starting its successor."""
        from jarvis_core.state import StateError, _identity

        self._yield_source(source, source_run_id, yield_id)
        self._yield_source(controller, controller_run_id, yield_id)
        self._validate_yield_binding(source_binding)
        self._validate_yield_binding(controller_binding)
        _identity(successor_run_id)
        if (controller == source or controller_binding["session_id"] != controller.session_id
                or type(owner) is not str or re.fullmatch(r"[a-f0-9]{64}", owner) is None
                or type(message_sha256) is not str
                or re.fullmatch(r"[a-f0-9]{64}", message_sha256) is None):
            raise StateError("session_yield_invalid_claim")
        with self._transaction(False) as connection:
            now = time.time_ns()
            record = self._yield_record(connection, source, source_run_id, yield_id, now)
            intent = record["intent"]
            if (intent.get("child") != child
                    or intent["owner"] != owner or intent["source_binding"] != source_binding
                    or intent["controller_binding"] != controller_binding):
                raise StateError("session_yield_scope_changed")
            if record["status"] != "ready":
                raise StateError("session_yield_" + record["status"])
            run = self._run(connection, controller, controller_run_id)
            latest = self._latest_session_run(connection, controller)
            if child is not None:
                self._yield_child_link(connection, source, source_run_id, controller, child)
                goal = self._run(connection, source, child["goal_id"])
                if (controller_run_id != child["child_run_id"]
                        or any(row["status"] != "completed" or row["outcome"] != "known"
                               or json.loads(row["receipt_json"] or "{}").get("cleanup_confirmed")
                               is not True for row in (run, goal))):
                    raise StateError("session_yield_child_unconfirmed")
            elif run["status"] != "running" or latest["run_id"] != controller_run_id:
                raise StateError("session_yield_controller_unavailable")
            if connection.execute("SELECT 1 FROM runs WHERE run_id=?", (successor_run_id,)
                                  ).fetchone() is not None:
                raise StateError("session_yield_successor_conflict")
            claim = {"yield_id": yield_id, "controller_session_id": controller.session_id,
                     "controller_run_id": controller_run_id, "successor_run_id": successor_run_id,
                     "message_sha256": message_sha256, "claimed_at_ns": now}
            if child is not None:
                claim["goal_id"] = child["goal_id"]
            # The terminal source owns this one-use record. Its previously
            # settled run row and handoff receipt remain untouched.
            self._insert_event(connection, source_run_id, _CLAIM, self._json(claim),
                               terminal=True, event_id=_claim_id(yield_id))
        return claim
