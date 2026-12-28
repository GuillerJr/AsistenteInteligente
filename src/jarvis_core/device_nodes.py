"""Device-node pairing and work backed by one private, bounded registry.

The signed node role can only announce its own sessions and consume exact work
the owner reviewed. An uncertain dispatch is never delivered again.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from jarvis_core.client_identity import ClientIdentityError, key_id, profile_binding
from jarvis_core.device_node_contract import (
    BINARY_COMMANDS,
    CANVAS_COMMANDS,
    COMMANDS,
    MAX_ATTACHMENT_BYTES,
    MAX_BODY_BYTES,
    NODE_EFFECT_COMMANDS,
    DeviceNodeError,
    attachment,
    canvas_result_digest,
    capabilities,
    command_arguments,
    command_result,
    decode_base64,
    digest_json,
    exact,
    hex_value,
    identifier,
    integer,
    label,
    request_body,
    session_list,
    signing_bytes,
)
from jarvis_core.private_json import PrivateJsonDocument, PrivateJsonError
from jarvis_core.state import ensure_private_directory

_NODE_LIMIT = 16
_WORK_LIMIT = 128
_BINARY_LIMIT = 16
_PENDING_LIMIT = 32
_CHALLENGE_LIMIT = 128
_REVIEW_LIMIT = 16
_PAIR_SECONDS = 120
_CHALLENGE_SECONDS = 15
_REVIEW_SECONDS = 90
_PRESENCE_SECONDS = 45
_HISTORY_SECONDS = 7 * 86400
_RESULT_SECONDS = 3600
_ACTIVE = frozenset({"queued", "claimed", "dispatching"})
_TERMINAL = frozenset({"reported", "denied", "failed", "unknown", "expired",
                       "cancelled", "revoked"})
_DISPATCH = frozenset({"invoke", "queue"})
_PAIR = frozenset({"pair", "reject"})
_NOTIFICATION_COMMANDS = frozenset({"notification.show"})
_MODEL_COMMANDS = CANVAS_COMMANDS | _NOTIFICATION_COMMANDS | NODE_EFFECT_COMMANDS
_MODEL_WORK_SECONDS = 75


class DeviceNodeStore:
    def __init__(self, directory: Path, *, assert_owner, clock=time.time,
                 monotonic_clock=time.monotonic):
        self.directory = ensure_private_directory(Path(directory))
        self.binding = profile_binding(self.directory)
        self.assert_owner = assert_owner
        self.clock = clock
        self.monotonic_clock = monotonic_clock
        self.server_id = secrets.token_hex(32)
        self._lock = threading.RLock()
        self._challenges = {}
        self._pairings = {}
        self._reviews = {}
        self._presence = {}
        self._model_work_guards = {}
        self._pending_cleanup = None
        self.document = PrivateJsonDocument(
            self.directory, "device_nodes.json",
            initial=lambda: {"version": 1, "binding": self.binding, "nodes": {}, "work": {}},
            validate=self._validate, max_bytes=4 * 1024 * 1024,
        )

    @property
    def blocks_maintenance(self):
        with self._lock:
            if self._pending_cleanup is not None:
                return True
            state, now = self._snapshot()
            return any(
                row["status"] in {"claimed", "dispatching"} or (
                    row["status"] == "unknown" and now < row["expires_at"])
                for row in state["work"].values()
            )

    def invalidate_challenges(self, *, ingress=None):
        with self._lock:
            self._challenges = {
                nonce: entry for nonce, entry in self._challenges.items()
                if ingress is not None and entry["ingress"] != ingress
            }
            # A stopped gateway immediately loses remote presence. Already
            # authorized work keeps its uncertain receipt until reconciliation.
            if ingress is None or ingress == "remote":
                self._presence = {
                    key: row for key, row in self._presence.items() if row["ingress"] != "remote"
                }

    def retry_cleanup(self):
        """Close retained registry descriptors without publishing another change."""
        with self._lock:
            if self._pending_cleanup is not None:
                try:
                    self._pending_cleanup.cleanup()
                except (OSError, PrivateJsonError):
                    raise DeviceNodeError("node_registry_cleanup_pending") from None
                self._pending_cleanup = None

    def revoke_owner(self, owner_id):
        """Drop queued authority and preserve uncertainty after dispatch."""
        hex_value(owner_id, 64)
        with self._lock:
            self._reviews = {key: row for key, row in self._reviews.items()
                             if row["owner_id"] != owner_id}

            def change(state, now):
                for row in state["work"].values():
                    if row["owner_id"] == owner_id and row["status"] in _ACTIVE:
                        status = "unknown" if row["status"] == "dispatching" else "revoked"
                        self._settle(row, status, now)
            self._transaction(change)

    def _validate(self, value):
        exact(value, "version", "binding", "nodes", "work")
        if (type(value["version"]) is not int or value["version"] != 1
                or value["binding"] != self.binding or type(value["nodes"]) is not dict
                or len(value["nodes"]) > _NODE_LIMIT or type(value["work"]) is not dict
                or len(value["work"]) > _WORK_LIMIT):
            raise DeviceNodeError("node_registry_invalid")
        for node_id, row in value["nodes"].items():
            exact(row, "public_key", "label", "platform", "capabilities", "sessions", "revoked")
            if (key_id(hex_value(row["public_key"], 64)) != node_id
                    or row["platform"] != "macos" or type(row["revoked"]) is not bool):
                raise DeviceNodeError("node_registry_invalid")
            label(row["label"])
            capabilities(row["capabilities"])
            session_list(row["sessions"])
        for work_id, row in value["work"].items():
            hex_value(work_id, 32)
            model_work = (("model_guard_required",) if isinstance(row, dict)
                          and "model_guard_required" in row else ())
            canvas = (("canvas_meta",) if isinstance(row, dict)
                      and isinstance(row.get("command"), str)
                      and row["command"] in CANVAS_COMMANDS else ())
            exact(row, "node_id", "owner_id", "request_id", "request_digest", "session_id",
                  "session_digest", "command", "arguments", "write_meta", "created_at",
                  "expires_at", "status", "percent", "result", "claim_hash", "server_id",
                  "settled_at", "authorized", "receipt_digest", "invoke_presence",
                  "claim_presence", "claim_ingress", *model_work, *canvas)
            if (hex_value(row["node_id"], 64) not in value["nodes"]
                    or not isinstance(row["command"], str) or row["command"] not in COMMANDS
                    or not isinstance(row["status"], str)
                    or row["status"] not in _ACTIVE | _TERMINAL
                    or type(row["authorized"]) is not bool
                    or (model_work and (row["model_guard_required"] is not True
                                        or row["command"] not in _MODEL_COMMANDS
                                        or row["invoke_presence"] is None))):
                raise DeviceNodeError("node_registry_invalid")
            hex_value(row["owner_id"], 64)
            hex_value(row["request_digest"], 64)
            hex_value(row["session_digest"], 64)
            if row["receipt_digest"] is not None:
                hex_value(row["receipt_digest"], 64)
            if row["invoke_presence"] is not None:
                hex_value(row["invoke_presence"], 32)
            identifier(row["request_id"])
            identifier(row["session_id"])
            integer(row["created_at"], 0, 2**53 - 1)
            integer(row["expires_at"], row["created_at"] + 1, row["created_at"] + 600)
            integer(row["percent"], 0, 100)
            if row["command"] == "file.write":
                exact(row["write_meta"], "sha256", "bytes")
                hex_value(row["write_meta"]["sha256"], 64)
                integer(row["write_meta"]["bytes"], 1, MAX_ATTACHMENT_BYTES)
            elif row["write_meta"] is not None:
                raise DeviceNodeError("node_registry_invalid")
            if canvas:
                hex_value(row["canvas_meta"], 64)
            if row["status"] == "queued":
                if model_work and row["command"] == "file.write":
                    args = exact(row["arguments"], "selection_id", "sha256", "bytes")
                    identifier(args["selection_id"])
                    if (hex_value(args["sha256"], 64) != row["write_meta"]["sha256"]
                            or integer(args["bytes"], 1, MAX_ATTACHMENT_BYTES)
                            != row["write_meta"]["bytes"]):
                        raise DeviceNodeError("node_registry_invalid")
                else:
                    args = command_arguments(row["command"], row["arguments"])
                    if row["command"] == "file.write" and (
                        args["sha256"] != row["write_meta"]["sha256"]
                        or attachment(args) != row["write_meta"]["bytes"]
                    ):
                        raise DeviceNodeError("node_registry_invalid")
                if canvas and row["canvas_meta"] != canvas_result_digest(args):
                    raise DeviceNodeError("node_registry_invalid")
            elif row["arguments"] is not None:
                raise DeviceNodeError("node_registry_invalid")
            if row["claim_hash"] is not None:
                hex_value(row["claim_hash"], 64)
                hex_value(row["server_id"], 64)
                hex_value(row["claim_presence"], 32)
                if row["claim_ingress"] not in ("local", "remote"):
                    raise DeviceNodeError("node_registry_invalid")
            elif (row["server_id"] is not None or row["claim_presence"] is not None
                  or row["claim_ingress"] is not None
                  or row["status"] in {"claimed", "dispatching"}):
                raise DeviceNodeError("node_registry_invalid")
            if row["status"] == "reported" and row["result"] is not None:
                command_result(row["command"], row["result"], row["write_meta"],
                               canvas_meta=row.get("canvas_meta"))
            elif row["result"] is not None:
                raise DeviceNodeError("node_registry_invalid")
            if row["status"] in _TERMINAL:
                integer(row["settled_at"], 0, 2**53 - 1)
            elif row["settled_at"] is not None:
                raise DeviceNodeError("node_registry_invalid")

    def _now(self):
        return int(self.clock())

    def _owner(self, owner_id):
        hex_value(owner_id, 64)
        self.assert_owner(owner_id)

    def _snapshot(self):
        try:
            state = self.document.read()
        except PrivateJsonError as error:
            raise DeviceNodeError(error.code) from None
        now = self._now()
        self._age_work(state, now)
        return state, now

    def _transaction(self, change, *, before_publish=None):
        if self._pending_cleanup is not None:
            raise DeviceNodeError("node_registry_cleanup_pending")
        result = None

        def update(state):
            nonlocal result
            now = self._now()
            self._age_work(state, now)
            result = change(state, now)
            return state

        try:
            self.document.update(update, before_publish=before_publish)
        except PrivateJsonError as error:
            if getattr(error, "owner", None) is not None:
                self._pending_cleanup = error.owner
            raise DeviceNodeError(error.code) from None
        return result

    def _age_work(self, state, now):
        for work_id, row in tuple(state["work"].items()):
            if row["status"] in _TERMINAL:
                if row["settled_at"] + _HISTORY_SECONDS <= now:
                    del state["work"][work_id]
                elif row["settled_at"] + _RESULT_SECONDS <= now:
                    row["result"] = None
                continue
            old_dispatch = (row["server_id"] is not None and row["server_id"] != self.server_id)
            out_of_time = not row["created_at"] <= now < row["expires_at"]
            generation = (row["invoke_presence"] if row["status"] == "queued"
                          else row["claim_presence"])
            if row["status"] == "dispatching" and not _checks_dispatch(row):
                generation = None
            online = self._online(row["node_id"]) if generation is not None else None
            connection_lost = generation is not None and (
                online is None or _presence_version(online, row["command"]) != generation)
            if old_dispatch or out_of_time or connection_lost:
                status = "unknown" if row["status"] == "dispatching" else "expired"
                self._settle(row, status, now)

    @staticmethod
    def _settle(row, status, now, result=None):
        row.update(status=status, arguments=None, settled_at=now, result=result)
        if status == "reported":
            row["percent"] = 100

    def _trim_ephemeral(self):
        now = self.monotonic_clock()
        for entries in (self._challenges, self._pairings, self._reviews, self._presence):
            for identity, row in tuple(entries.items()):
                if row["deadline"] <= now:
                    del entries[identity]

    @staticmethod
    def _node(state, node_id):
        row = state["nodes"].get(node_id)
        if row is None or row["revoked"]:
            raise DeviceNodeError("node_not_paired")
        return row

    def _online(self, node_id):
        row = self._presence.get(node_id)
        if row is None or row["deadline"] <= self.monotonic_clock():
            return None
        return row

    def _node_view(self, node_id, row):
        presence = None if row["revoked"] else self._online(node_id)
        return {
            "node_id": node_id, "label": row["label"], "platform": row["platform"],
            "capabilities": list(row["capabilities"]),
            "available_capabilities": list(presence["capabilities"]) if presence else [],
            "presence": "revoked" if row["revoked"] else "online" if presence else "offline",
            "last_seen_at": presence["seen_at"] if presence else None,
        }

    @staticmethod
    def _work_view(work_id, row):
        status = row["status"]
        if status == "dispatching" or status == "unknown":
            effect = "unknown"
        elif status in {"reported", "failed", "denied"} and row["authorized"]:
            effect = "reported_unverified"
        else:
            effect = "none"
        return {"work_id": work_id, "node_id": row["node_id"],
                "session_id": row["session_id"], "command": row["command"], "status": status,
                "percent": row["percent"],
                "result": dict(row["result"]) if row["result"] is not None else None,
                "effect": effect,
                "created_at": row["created_at"], "expires_at": row["expires_at"],
                "settled_at": row["settled_at"]}

    @staticmethod
    def _pair_view(node_id, row):
        return {"node_id": node_id, "label": row["label"], "platform": row["platform"],
                "capabilities": list(row["capabilities"]), "expires_at": row["expires_at"]}

    def owner_rpc(self, owner_id, method, params):
        self._owner(owner_id)
        with self._lock:
            self._trim_ephemeral()
            if method == "nodes.pairings":
                exact(params)
                return {"pairings": [self._pair_view(key, row)
                                     for key, row in self._pairings.items()]}
            if method == "nodes.decide":
                return self._decide(owner_id, params)
            state, now = self._snapshot()
            return self._owner_query(state, now, owner_id, method, params)

    def _model_destination(self, owner_id, scope, node_id, presence, hosted, commands):
        if commands == _NOTIFICATION_COMMANDS:
            return self._effect_target(
                owner_id, scope, node_id, presence, hosted, "notification.show")
        return digest_json([self.binding, self.server_id, node_id,
                            presence["connection_id"], hosted, "canvas"])

    def model_targets(self, owner_id, node_id, commands, *, scope=None):
        """Return opaque live destination references, without node session labels."""
        self._owner(owner_id)
        hex_value(node_id, 64)
        commands = frozenset(commands)
        if commands not in (CANVAS_COMMANDS, _NOTIFICATION_COMMANDS):
            raise DeviceNodeError("node_command_unsupported")
        if commands == _NOTIFICATION_COMMANDS:
            identifier(scope)
        with self._lock:
            state, _ = self._snapshot()
            node = self._node(state, node_id)
            presence = self._online(node_id)
            if (presence is None or not commands <= set(node["capabilities"])
                    or not commands <= set(presence["capabilities"])):
                return []
            return [
                {"node_session_id": row["id"],
                 "target": self._model_destination(
                     owner_id, scope, node_id, presence, row, commands)}
                for row in presence["sessions"]
                if row == self._session(node["sessions"], row["id"])
            ]

    def model_notification_targets(self, owner_id, node_id, scope):
        return self.model_targets(owner_id, node_id, _NOTIFICATION_COMMANDS, scope=scope)

    def _effect_target(self, owner_id, scope, node_id, presence, hosted, command):
        return digest_json(["node-effect/1", self.binding, self.server_id, owner_id, scope,
                            node_id, presence["effect_generation"], hosted, command])

    def model_effect_targets(self, owner_id, node_id, scope):
        self._owner(owner_id)
        hex_value(node_id, 64)
        hex_value(scope, 32)
        with self._lock:
            state, _ = self._snapshot()
            node = self._node(state, node_id)
            presence = self._online(node_id)
            if presence is None or not presence["model_effect_checks"]:
                return []
            commands = sorted(NODE_EFFECT_COMMANDS.intersection(
                node["capabilities"], presence["capabilities"]))
            return [
                {"node_session_id": hosted["id"], "command": command,
                 "target": self._effect_target(owner_id, scope, node_id, presence, hosted, command)}
                for hosted in presence["sessions"]
                if hosted == self._session(node["sessions"], hosted["id"])
                for command in commands
            ]

    def _effect_hosted(self, owner_id, scope, node_id, session_id, command, target):
        presence = self._require_available(node_id, command=command)
        hosted = self._session(presence["sessions"], session_id)
        if (not presence["model_effect_checks"] or hosted is None or not hmac.compare_digest(
                self._effect_target(owner_id, scope, node_id, presence, hosted, command), target
        )):
            raise DeviceNodeError("node_model_target_changed")
        return hosted

    def model_effect_review(self, owner_id, *, scope, node_id, node_session_id, command, target):
        self._owner(owner_id)
        hex_value(scope, 32)
        hex_value(node_id, 64)
        identifier(node_session_id)
        hex_value(target, 64)
        if command not in NODE_EFFECT_COMMANDS:
            raise DeviceNodeError("node_command_unsupported")
        with self._lock:
            state, _ = self._snapshot()
            node = self._node(state, node_id)
            hosted = self._effect_hosted(owner_id, scope, node_id, node_session_id, command, target)
            if (command not in node["capabilities"]
                    or hosted != self._session(node["sessions"], node_session_id)):
                raise DeviceNodeError("node_model_target_changed")
            return {"node_label": node["label"], "session_label": hosted["label"]}

    def submit_model_work(self, owner_id, *, node_id, node_session_id, target,
                          operation_id, command, arguments, assert_current, model_scope=None):
        """Publish only work backed by a live one-shot tool approval."""
        if not isinstance(command, str) or command not in _MODEL_COMMANDS:
            raise DeviceNodeError("node_command_unsupported")
        if command in NODE_EFFECT_COMMANDS:
            hex_value(model_scope, 32)
        elif command in _NOTIFICATION_COMMANDS:
            identifier(model_scope)
        elif model_scope is not None:
            raise DeviceNodeError("node_model_target_changed")
        commands = CANVAS_COMMANDS if command in CANVAS_COMMANDS else _NOTIFICATION_COMMANDS
        args = self._action_args("invoke", {
            "node_id": node_id, "session_id": node_session_id, "command": command,
            "arguments": arguments, "request_id": hex_value(operation_id, 32),
            "ttl_seconds": _MODEL_WORK_SECONDS,
        })
        hex_value(target, 64)

        def check_destination():
            assert_current()
            self._owner(owner_id)
            if command in NODE_EFFECT_COMMANDS:
                self._effect_hosted(
                    owner_id, model_scope, node_id, node_session_id, command, target)
                if command == "file.write":
                    return {key: args["arguments"][key] for key in ("data_base64", "sha256")}
                return None
            presence = self._require_available(node_id, command=command)
            if not commands <= set(presence["capabilities"]):
                raise DeviceNodeError("node_capability_unavailable")
            hosted = self._session(presence["sessions"], node_session_id)
            if hosted is None or not hmac.compare_digest(
                self._model_destination(owner_id, model_scope, node_id, presence, hosted, commands),
                target,
            ):
                raise DeviceNodeError("node_model_target_changed")

        def publish(state, now):
            check_destination()
            self._review_details(state, owner_id, "invoke", args)
            if any(row["owner_id"] == owner_id and row["request_id"] == operation_id
                   for row in state["work"].values()):
                raise DeviceNodeError("node_request_conflict")
            receipt = self._apply(state, now, owner_id, "invoke", args)
            row = state["work"][receipt["work_id"]]
            row["model_guard_required"] = True
            if command == "file.write":
                row["arguments"] = {"selection_id": args["arguments"]["selection_id"],
                                    **row["write_meta"]}
            # File writes expose only the reviewed selection and metadata at claim time.
            return receipt, _model_work_identity(row), digest_json(row["arguments"])

        def check_work(row):
            if (_model_work_identity(row) != identity or
                    (row["status"] == "queued" and digest_json(row["arguments"]) != payload)):
                raise DeviceNodeError("node_model_authority_stale")
            return check_destination()

        with self._lock:
            receipt, identity, payload = self._transaction(
                publish, before_publish=lambda _: check_destination())
            self._model_work_guards[receipt["work_id"]] = check_work
            return receipt

    def submit_model_notification(self, owner_id, *, node_id, node_session_id, target,
                                  operation_id, title, body, assert_current, model_scope):
        return self.submit_model_work(
            owner_id, node_id=node_id, node_session_id=node_session_id, target=target,
            operation_id=operation_id, command="notification.show", model_scope=model_scope,
            arguments={"title": title, "body": body}, assert_current=assert_current,
        )

    def close_model_work(self, work_id):
        """Withdraw the live tool guard, settling only its own pending work."""
        with self._lock:
            if self._model_work_guards.pop(work_id, None) is None:
                raise DeviceNodeError("node_model_work_missing")

            def settle(state, now):
                row = state["work"].get(work_id)
                if row is None or not row.get("model_guard_required"):
                    raise DeviceNodeError("node_model_work_missing")
                if row["status"] in _ACTIVE:
                    status = "unknown" if row["status"] == "dispatching" else "cancelled"
                    self._settle(row, status, now)
                return self._work_view(work_id, row)

            return self._transaction(settle)

    def close_model_notification(self, work_id):
        return self.close_model_work(work_id)

    def _work_guard(self, work_id, row):
        guard = self._model_work_guards.get(work_id)
        if guard is not None:
            return guard(row)
        if row.get("model_guard_required"):
            raise DeviceNodeError("node_model_authority_stale")
        if row["status"] == "queued":
            # Direct owner work may survive restart. Verify it before consuming its arguments.
            action = "invoke" if row["invoke_presence"] is not None else "queue"
            args = {key: row[key] for key in (
                "node_id", "session_id", "command", "arguments", "request_id",
            )}
            args["ttl_seconds"] = row["expires_at"] - row["created_at"]
            if digest_json([action, args]) != row["request_digest"]:
                raise DeviceNodeError("node_request_conflict")

    def _owner_query(self, state, now, owner_id, method, params):
        self._owner(owner_id)
        if method == "nodes.list":
            exact(params)
            return {"nodes": [self._node_view(key, row)
                              for key, row in state["nodes"].items()]}
        if method in {"nodes.describe", "nodes.sessions"}:
            exact(params, "node_id")
            node_id = hex_value(params["node_id"], 64)
            row = state["nodes"].get(node_id)
            if row is None:
                raise DeviceNodeError("node_not_paired")
            if method == "nodes.sessions":
                return {"sessions": row["sessions"] if not row["revoked"] else []}
            return self._node_view(node_id, row)
        if method == "nodes.work.get":
            exact(params, "work_id")
            work_id = hex_value(params["work_id"], 32)
            row = state["work"].get(work_id)
            if row is None or row["owner_id"] != owner_id:
                raise DeviceNodeError("node_work_not_found")
            return self._work_view(work_id, row)
        if method == "nodes.review":
            return self._review(state, now, owner_id, params)
        raise DeviceNodeError("node_method_unsupported")

    @staticmethod
    def _action_args(action, args):
        if action in _PAIR | {"revoke"}:
            exact(args, "node_id")
            return {"node_id": hex_value(args["node_id"], 64)}
        if action == "cancel":
            exact(args, "work_id")
            return {"work_id": hex_value(args["work_id"], 32)}
        if action in _DISPATCH:
            exact(args, "node_id", "session_id", "command", "arguments", "request_id",
                  "ttl_seconds")
            arguments = command_arguments(args["command"], args["arguments"])
            if action == "queue" and args["command"] in CANVAS_COMMANDS:
                raise DeviceNodeError("node_canvas_requires_online_invoke")
            return {
                "node_id": hex_value(args["node_id"], 64),
                "session_id": identifier(args["session_id"]),
                "command": args["command"],
                "arguments": arguments,
                "request_id": identifier(args["request_id"]),
                "ttl_seconds": integer(args["ttl_seconds"], 1, 600),
            }
        raise DeviceNodeError("node_action_unsupported")

    def _review(self, state, now, owner_id, params):
        exact(params, "action", "arguments")
        action = params["action"]
        if not isinstance(action, str):
            raise DeviceNodeError("node_action_unsupported")
        args = self._action_args(action, params["arguments"])
        details = self._review_details(state, owner_id, action, args)
        if len(self._reviews) >= _REVIEW_LIMIT:
            raise DeviceNodeError("node_review_limit")
        review_id = secrets.token_hex(16)
        generation = None
        if action == "invoke" and args["command"] in _NOTIFICATION_COMMANDS:
            generation = self._require_available(args["node_id"])["effect_generation"]
        identity = [self.server_id, owner_id, review_id, action, args, details]
        if generation is not None:
            identity.append(generation)
        digest = digest_json(identity)
        self._reviews[review_id] = {
            "owner_id": owner_id, "action": action, "arguments": args, "details": details,
            "digest": digest, "deadline": self.monotonic_clock() + _REVIEW_SECONDS,
            "notification_generation": generation,
        }
        # Return a detached value so local callers cannot mutate the pending approval.
        public_args = {key: value for key, value in args.items() if key != "arguments"}
        if action in _DISPATCH:
            public_args["arguments"] = dict(args["arguments"])
        return {"review_id": review_id, "review_digest": digest, "action": action,
                "arguments": public_args, "expires_at": now + _REVIEW_SECONDS,
                "details": self._copy_details(details)}

    @staticmethod
    def _copy_details(details):
        return {key: list(value) if type(value) is list else value
                for key, value in details.items()}

    def _review_details(self, state, owner_id, action, args):
        if action in _PAIR:
            node_id = args["node_id"]
            pending = self._pairings.get(node_id)
            if pending is None:
                raise DeviceNodeError("node_pairing_unavailable")
            current = state["nodes"].get(node_id)
            previous = pending.get("previous_capabilities")
            if previous is None:
                if current is not None:
                    raise DeviceNodeError("node_pairing_unavailable")
            elif current is None or current["revoked"] or current["capabilities"] != previous:
                raise DeviceNodeError("node_pairing_unavailable")
            details = self._pair_view(node_id, pending) | {"pairing_id": pending["pairing_id"]}
            if previous is not None:
                details["previous_capabilities"] = list(previous)
            return details
        if action == "cancel":
            row = state["work"].get(args["work_id"])
            if row is None or row["owner_id"] != owner_id or row["status"] not in _ACTIVE:
                raise DeviceNodeError("node_work_not_found")
            return {key: row[key] for key in ("node_id", "session_id", "command", "status")}

        node_id = args["node_id"]
        node = self._node(state, node_id)
        details = {"node_id": node_id, "label": node["label"], "platform": node["platform"],
                   "capabilities": list(node["capabilities"])}
        if action == "revoke":
            return details
        command = args["command"]
        if command not in node["capabilities"]:
            raise DeviceNodeError("node_capability_not_approved")
        hosted = self._session(node["sessions"], args["session_id"])
        if hosted is None:
            raise DeviceNodeError("node_session_not_found")
        if action == "invoke":
            self._require_available(node_id, args["session_id"], command, digest_json(hosted))
        return {**details, "session_id": hosted["id"], "session_label": hosted["label"]}

    def _decide(self, owner_id, params):
        exact(params, "review_id", "review_digest", "approve")
        review_id = hex_value(params["review_id"], 32)
        digest = hex_value(params["review_digest"], 64)
        if type(params["approve"]) is not bool:
            raise DeviceNodeError("node_params_invalid")
        row = self._reviews.get(review_id)
        if (row is None or row["owner_id"] != owner_id
                or not hmac.compare_digest(row["digest"], digest)):
            raise DeviceNodeError("node_review_expired_or_changed")
        del self._reviews[review_id]
        if not params["approve"]:
            return {"approved": False}
        action, args = row["action"], row["arguments"]

        def guard(_=None):
            self._owner(owner_id)
            if row["deadline"] <= self.monotonic_clock():
                raise DeviceNodeError("node_review_expired_or_changed")
            if row["notification_generation"] is not None:
                presence = self._online(args["node_id"])
                if (presence is None
                        or presence["effect_generation"] != row["notification_generation"]):
                    raise DeviceNodeError("node_review_expired_or_changed")
            if action in _PAIR:
                pending = self._pairings.get(args["node_id"])
                if pending is None or pending["deadline"] <= self.monotonic_clock():
                    raise DeviceNodeError("node_pairing_unavailable")

        def apply(state, now):
            guard()
            if self._review_details(state, owner_id, action, args) != row["details"]:
                raise DeviceNodeError("node_review_expired_or_changed")
            return self._apply(state, now, owner_id, action, args)

        result = self._transaction(apply, before_publish=guard)
        if action in _PAIR:
            self._pairings.pop(args["node_id"], None)
        if action == "revoke":
            self._presence.pop(args["node_id"], None)
            self._pairings.pop(args["node_id"], None)
        return {"approved": True, **result}

    def _apply(self, state, now, owner_id, action, args):
        if action == "cancel":
            work_id = args["work_id"]
            row = state["work"][work_id]
            self._settle(row, "unknown" if row["status"] == "dispatching" else "cancelled", now)
            return self._work_view(work_id, row)

        node_id = args["node_id"]
        if action == "pair":
            pending = self._pairings[node_id]
            if "previous_capabilities" in pending:
                state["nodes"][node_id]["capabilities"] = list(pending["capabilities"])
            else:
                if len(state["nodes"]) >= _NODE_LIMIT:
                    raise DeviceNodeError("node_registry_full")
                state["nodes"][node_id] = {
                    key: pending[key] for key in ("public_key", "label", "platform", "capabilities")
                } | {"sessions": [], "revoked": False}
            return {"node_id": node_id, "status": "paired"}
        if action == "reject":
            return {"node_id": node_id, "status": "rejected"}
        if action == "revoke":
            state["nodes"][node_id].update(revoked=True, sessions=[])
            for row in state["work"].values():
                if row["node_id"] == node_id and row["status"] in _ACTIVE:
                    status = "unknown" if row["status"] == "dispatching" else "revoked"
                    self._settle(row, status, now)
            return {"node_id": node_id, "status": "revoked"}

        digest = digest_json([action, args])
        for work_id, row in state["work"].items():
            if row["owner_id"] == owner_id and row["request_id"] == args["request_id"]:
                if row["request_digest"] != digest:
                    raise DeviceNodeError("node_request_conflict")
                return self._work_view(work_id, row)
        if len(state["work"]) >= _WORK_LIMIT or (
            args["command"] in BINARY_COMMANDS
            and sum(row["command"] in BINARY_COMMANDS
                    and (row["status"] in _ACTIVE or row["result"] is not None)
                    for row in state["work"].values())
            >= _BINARY_LIMIT
        ):
            raise DeviceNodeError("node_work_limit")
        work_id = secrets.token_hex(16)
        if work_id in state["work"]:
            raise DeviceNodeError("node_work_id_conflict")
        write_meta = None
        if args["command"] == "file.write":
            write_meta = {"sha256": args["arguments"]["sha256"],
                          "bytes": attachment(args["arguments"])}
        row = {
            key: args[key] for key in ("node_id", "session_id", "command", "arguments",
                                       "request_id")
        } | {
            "owner_id": owner_id, "request_digest": digest, "write_meta": write_meta,
            "session_digest": digest_json(
                self._session(state["nodes"][node_id]["sessions"], args["session_id"])),
            "created_at": now, "expires_at": now + args["ttl_seconds"],
            "status": "queued", "percent": 0, "result": None, "claim_hash": None,
            "server_id": None, "settled_at": None, "authorized": False,
            "receipt_digest": None,
            "invoke_presence": (_presence_version(self._require_available(node_id), args["command"])
                                if action == "invoke" else None),
            "claim_presence": None, "claim_ingress": None,
        }
        if row["command"] in CANVAS_COMMANDS:
            row["canvas_meta"] = canvas_result_digest(row["arguments"])
        state["work"][work_id] = row
        return self._work_view(work_id, row)

    @staticmethod
    def _session(rows, session_id):
        return next((row for row in rows if row["id"] == session_id), None)

    def _require_available(self, node_id, session_id=None, command=None, session_digest=None,
                           *, ingress=None):
        presence = self._online(node_id)
        if presence is None:
            raise DeviceNodeError("node_offline")
        if ingress is not None and presence["ingress"] != ingress:
            raise DeviceNodeError("node_ingress_changed")
        if session_id is not None:
            hosted = self._session(presence["sessions"], session_id)
            if hosted is None or digest_json(hosted) != session_digest:
                raise DeviceNodeError("node_session_offline")
        if command is not None and command not in presence["capabilities"]:
            raise DeviceNodeError("node_capability_unavailable")
        return presence

    def node_rpc(self, method, params, *, ingress="local"):
        if ingress not in ("local", "remote"):
            raise DeviceNodeError("node_transport_invalid")
        with self._lock:
            self._trim_ephemeral()
            if method == "node.challenge":
                return self._challenge(params, ingress)
            if method != "node.request":
                raise DeviceNodeError("node_method_unsupported")
            public_key, node_id, body = self._verified_request(params, ingress)
            publication = {}

            def recheck(_):
                if not publication:
                    return
                row = publication["row"]
                if body["method"] == "authorize" or (row["authorized"] and _checks_dispatch(row)):
                    self._authorize_dispatch(publication["work_id"], row, node_id, ingress)
                else:
                    self._owner(row["owner_id"])
                    if self._now() >= row["expires_at"]:
                        raise DeviceNodeError("node_claim_expired")

            result = self._transaction(
                lambda state, now: self._node_request(
                    state, now, node_id, public_key, body, publication, ingress),
                before_publish=recheck if body["method"] in ("authorize", "finish") else None,
            )
            if body["method"] == "sessions":
                presence = self._require_available(node_id, ingress=ingress)
                if presence["sessions"] != result["sessions"]:
                    presence["effect_generation"] = secrets.token_hex(16)
                presence["sessions"] = result["sessions"]
                return {"sessions": [dict(row) for row in result["sessions"]]}
            if body["method"] == "check":
                payload = self._authorize_dispatch(
                    publication["work_id"], publication["row"], node_id, ingress)
                if payload is not None:
                    result["payload"] = payload
            return result

    def _challenge(self, params, ingress):
        exact(params, "public_key")
        public_key = hex_value(params["public_key"], 64)
        node_id = key_id(public_key)
        if len(self._challenges) >= _CHALLENGE_LIMIT or sum(
            entry["value"]["node_id"] == node_id for entry in self._challenges.values()
        ) >= 4:
            raise DeviceNodeError("node_challenge_limit")
        challenge = {"node_id": node_id, "nonce": secrets.token_hex(32),
                     "binding": self.binding, "server_id": self.server_id,
                     "expires_in_seconds": _CHALLENGE_SECONDS}
        self._challenges[challenge["nonce"]] = {
            "value": challenge, "deadline": self.monotonic_clock() + _CHALLENGE_SECONDS,
            "ingress": ingress,
        }
        return dict(challenge)

    def _verified_request(self, params, ingress):
        exact(params, "public_key", "nonce", "body", "signature")
        public_key = hex_value(params["public_key"], 64)
        node_id = key_id(public_key)
        nonce = hex_value(params["nonce"], 64)
        signature = hex_value(params["signature"], 128)
        raw = decode_base64(params["body"], MAX_BODY_BYTES)
        entry = self._challenges.get(nonce)
        if (entry is None or entry["ingress"] != ingress
                or entry["value"]["node_id"] != node_id
                or entry["deadline"] <= self.monotonic_clock()):
            raise DeviceNodeError("node_challenge_expired_or_changed")
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(
                bytes.fromhex(signature), signing_bytes(entry["value"], raw))
        except (InvalidSignature, ValueError):
            raise DeviceNodeError("node_signature_invalid") from None
        del self._challenges[nonce]
        return public_key, node_id, request_body(raw)

    def _node_request(self, state, now, node_id, public_key, body, publication, ingress):
        method, params = body["method"], body["params"]
        if method == "pair":
            return self._pair_request(state, now, node_id, public_key, params)
        node = self._node(state, node_id)
        if method == "presence":
            return self._announce_presence(node_id, node, now, params, ingress)
        if method == "sessions":
            exact(params, "sessions")
            self._require_available(node_id, ingress=ingress)
            node["sessions"] = session_list(params["sessions"])
            return {"sessions": node["sessions"]}
        if method == "poll":
            return self._poll(state, now, node_id, params, ingress)
        if method in ("authorize", "check", "progress", "finish"):
            return self._work_response(state, now, node_id, method, params, publication, ingress)
        raise DeviceNodeError("node_method_unsupported")

    def _pair_request(self, state, now, node_id, public_key, params):
        exact(params, "label", "platform", "capabilities")
        proposal = {"public_key": public_key, "label": label(params["label"]),
                    "platform": params["platform"],
                    "capabilities": capabilities(params["capabilities"])}
        if proposal["platform"] != "macos":
            raise DeviceNodeError("node_platform_unsupported")
        if node_id in state["nodes"]:
            current = self._node(state, node_id)
            approved = set(current["capabilities"])
            additions = (set(proposal["capabilities"]) & CANVAS_COMMANDS) - approved
            if additions:
                self._pending_pair(node_id, now, {
                    "public_key": current["public_key"], "label": current["label"],
                    "platform": current["platform"], "capabilities": sorted(approved | additions),
                    "previous_capabilities": current["capabilities"],
                })
            return {"node_id": node_id, "status": "paired", "expires_at": None,
                    "capabilities": sorted(approved), "upgrade_pending": node_id in self._pairings}
        pending = self._pending_pair(node_id, now, proposal)
        return {"node_id": node_id, "status": "pending", "expires_at": pending["expires_at"],
                "capabilities": list(pending["capabilities"]), "upgrade_pending": False}

    def _pending_pair(self, node_id, now, proposal):
        pending = self._pairings.get(node_id)
        if pending:
            if any(pending.get(key) != value for key, value in proposal.items()):
                raise DeviceNodeError("node_pairing_changed")
        else:
            if len(self._pairings) >= _PENDING_LIMIT:
                raise DeviceNodeError("node_pairing_limit")
            pending = proposal | {"pairing_id": secrets.token_hex(16),
                                  "expires_at": now + _PAIR_SECONDS,
                                  "deadline": self.monotonic_clock() + _PAIR_SECONDS}
            self._pairings[node_id] = pending
        return pending

    def _announce_presence(self, node_id, node, now, params, ingress):
        opt_in = "model_effect_checks" in params
        exact(params, "capabilities", "status", *(("model_effect_checks",) if opt_in else ()))
        if opt_in and (params["model_effect_checks"] is not True or params["status"] != "ready"):
            raise DeviceNodeError("node_presence_invalid")
        available = capabilities(params["capabilities"])
        if not set(available).issubset(node["capabilities"]):
            raise DeviceNodeError("node_capability_not_approved")
        old = self._online(node_id)
        if params["status"] == "offline":
            if old is not None and old["ingress"] != ingress:
                raise DeviceNodeError("node_ingress_changed")
            self._presence.pop(node_id, None)
            return {"presence": "offline"}
        if params["status"] != "ready":
            raise DeviceNodeError("node_presence_invalid")
        if old is not None and old["ingress"] != ingress:
            old = None
        same_effects = (old is not None and old["model_effect_checks"] == opt_in
                        and old["capabilities"] == available)
        self._presence[node_id] = {
            "capabilities": available, "seen_at": now,
            "deadline": self.monotonic_clock() + _PRESENCE_SECONDS,
            "sessions": old["sessions"] if old else [],
            "connection_id": old["connection_id"] if old else secrets.token_hex(16),
            "effect_generation": (old["effect_generation"] if same_effects
                                  else secrets.token_hex(16)),
            "model_effect_checks": opt_in,
            "ingress": ingress,
        }
        return {"presence": "online", "expires_in_seconds": _PRESENCE_SECONDS}

    def _poll(self, state, now, node_id, params, ingress):
        exact(params, "limit")
        integer(params["limit"], 1, 1)
        live = self._require_available(node_id, ingress=ingress)
        work = []
        if any(row["node_id"] == node_id and row["status"] in {"claimed", "dispatching"}
               for row in state["work"].values()):
            return {"work": work}
        for work_id, row in sorted(state["work"].items(),
                                   key=lambda item: (item[1]["created_at"], item[0])):
            if (row["node_id"] != node_id or row["status"] != "queued"
                    or row["command"] not in live["capabilities"]):
                continue
            hosted = self._session(live["sessions"], row["session_id"])
            if hosted is None or digest_json(hosted) != row["session_digest"]:
                continue
            try:
                self._owner(row["owner_id"])
            except ClientIdentityError as error:
                if error.code != "client_not_admitted":
                    raise
                self._settle(row, "revoked", now)
                continue
            try:
                self._work_guard(work_id, row)
            except DeviceNodeError:
                self._settle(row, "cancelled", now)
                continue
            claim = secrets.token_hex(32)
            work.append({
                key: row[key] for key in ("node_id", "session_id", "command", "arguments",
                                          "expires_at")
            } | {"work_id": work_id, "claim": claim})
            if _is_model_effect(row):
                work[-1]["recheck_before_effect"] = True
            row.update(status="claimed", claim_hash=digest_json(claim),
                       server_id=self.server_id, arguments=None,
                       claim_presence=_presence_version(live, row["command"]),
                       claim_ingress=ingress)
            break
        return {"work": work}

    def _authorize_dispatch(self, work_id, row, node_id, ingress):
        self._owner(row["owner_id"])
        if not row["created_at"] <= self._now() < row["expires_at"]:
            raise DeviceNodeError("node_claim_expired")
        presence = self._require_available(node_id, row["session_id"], row["command"],
                                           row["session_digest"], ingress=ingress)
        if row["claim_presence"] != _presence_version(presence, row["command"]):
            raise DeviceNodeError("node_claim_invalid")
        return self._work_guard(work_id, row)

    def _work_response(self, state, now, node_id, method, params, publication, ingress):
        extra = {"authorize": (), "check": (), "progress": ("percent",),
                 "finish": ("status", "result")}[method]
        exact(params, "work_id", "claim", *extra)
        work_id = hex_value(params["work_id"], 32)
        claim = hex_value(params["claim"], 64)
        row = state["work"].get(work_id)
        if (row is None or row["node_id"] != node_id or row["server_id"] != self.server_id
                or row["claim_hash"] is None or row["claim_ingress"] != ingress
                or not hmac.compare_digest(row["claim_hash"], digest_json(claim))):
            raise DeviceNodeError("node_claim_invalid")
        self._owner(row["owner_id"])
        if method == "authorize":
            if row["status"] != "claimed":
                raise DeviceNodeError("node_claim_invalid")
            self._authorize_dispatch(work_id, row, node_id, ingress)
            publication["row"] = row
            publication["work_id"] = work_id
            row.update(status="dispatching", authorized=True)
            return {"authorized": True, "expires_at": row["expires_at"]}
        if method == "check":
            may_check = row["command"] in CANVAS_COMMANDS or _checks_dispatch(row)
            if row["status"] != "dispatching" or not may_check:
                raise DeviceNodeError("node_claim_invalid")
            publication["row"] = row
            publication["work_id"] = work_id
            return {"checked": True, "expires_at": row["expires_at"]}
        if method == "progress":
            percent = integer(params["percent"], 1, 99)
            if row["status"] != "dispatching" or percent < row["percent"]:
                raise DeviceNodeError("node_progress_invalid")
            row["percent"] = percent
            return {"accepted": True, "percent": percent}
        result = self._finish(row, now, params)
        if not result["duplicate"]:
            publication["row"] = row
            publication["work_id"] = work_id
        return result

    @staticmethod
    def _finish(row, now, params):
        status = params["status"]
        if status not in ("reported", "denied", "failed", "unknown"):
            raise DeviceNodeError("node_result_invalid")
        result = None
        if status == "reported":
            result = command_result(row["command"], params["result"], row["write_meta"],
                                    canvas_meta=row.get("canvas_meta"))
        else:
            exact(params["result"])
        receipt_digest = digest_json([status, result])
        if row["receipt_digest"] == receipt_digest:
            return {"accepted": True, "duplicate": True, "status": status}
        if row["status"] != "dispatching" and not (
                row["status"] == "claimed" and status == "denied"):
            raise DeviceNodeError("node_claim_invalid")
        DeviceNodeStore._settle(row, status, now, result)
        row["receipt_digest"] = receipt_digest
        return {"accepted": True, "duplicate": False, "status": status}


def _model_work_identity(row):
    """Pin the immutable part of an approved job through claim and final effect check."""
    return digest_json({key: row.get(key) for key in (
        "owner_id", "node_id", "session_id", "session_digest", "request_id", "request_digest",
        "command", "write_meta", "canvas_meta", "created_at", "expires_at",
        "invoke_presence", "model_guard_required",
    )})


def _is_model_effect(row):
    return row.get("model_guard_required") is True and row["command"] in NODE_EFFECT_COMMANDS


def _checks_dispatch(row):
    return row["command"] in _NOTIFICATION_COMMANDS or _is_model_effect(row)


def _presence_version(presence, command):
    # A re-announced session or restored capability cannot revive an old
    # notice. Offline queues bind to this generation only when claimed.
    return presence["effect_generation" if command in _NOTIFICATION_COMMANDS else "connection_id"]
