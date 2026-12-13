"""One-use gateway handoffs to the native owner.

The durable tool result attests only to scheduling. The volatile ticket is
published after that turn settles, and expires with the process or profile.
Only the supervisor may claim a restart. Release proposals can only enter
the existing local review flow, never the apply path.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from uuid import uuid4

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.host_profile import HostProfileError
from jarvis_core.node_gateway import NodeGatewayError
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.state import SessionRef, StateError
from jarvis_core.tools import HostScope

_ID = re.compile(r"[a-f0-9]{32}\Z")
_TTL = 300
LOCAL_ACTIONS = {
    "restart_service": "service_restart_generation",
    "update_local": "local_update_generation",
    "rollback_local": "local_rollback_generation",
}


@dataclass
class _Request:
    owner: str
    ref: SessionRef
    run_id: str
    request_id: str
    deadline: float
    authority: bytes
    action: str
    scope: HostScope | None = None

    def ack(self):
        if self.action != "restart_service":
            return {
                "proposed": True,
                "action": self.action,
                "request_id": self.request_id,
                "applied": False,
                "owner_review_required": True,
                "expires_in_seconds": _TTL,
            }
        return {
            "scheduled": True,
            "restarted": False,
            "request_id": self.request_id,
            "confirmation_required": True,
            "expires_in_seconds": _TTL,
        }


class ServiceRestart:
    def __init__(self, service):
        self.service = service
        self.clock = time.monotonic
        self._key = secrets.token_bytes(32)
        self.pending: _Request | None = None

    def revoke(self, owner):
        if self.pending and self.pending.owner == owner:
            self.pending = None

    def run_started(self, ref):
        if self.pending and self.pending.ref == ref:
            self.pending = None

    def scheduled_by(self, ref, run_id):
        self._expire()
        item = self.pending
        return item is not None and item.ref == ref and item.run_id == run_id

    def _expire(self):
        item = self.pending
        if item and (
            self.clock() >= item.deadline
            or self.service._closing
            or (item.scope and item.scope != self.service.profile_lease.scope)
        ):
            self.pending = None

    def _authority(self, owner, ref):
        service = self.service
        service.profile_lease.assert_current()
        service.client_authority.lookup(owner, scope="owner")
        if (
            service._closing
            or ref.temporary
            or service.store.get_session(ref).archived
            or service.telegram_uses_session(ref)
            or service._provider_transition is not None
        ):
            raise StateError("service_restart_unavailable")
        values = [
            owner,
            ref.session_id,
            service.profile_lease.scope.profile_id,
            service._provider_account_generation,
        ]
        if service.product.enabled:
            row = service.product.binding(owner, ref)
            if row["owner_id"] != owner or row["members"]:
                raise StateError("service_restart_private_chat_required")
            values.extend([row["workspace_id"], row["revision"], row["security_generation"]])
        return json.dumps(values, separators=(",", ":")).encode()

    def generations(self, owner, ref):
        self._expire()
        if self.pending:
            return {}
        try:
            authority = self._authority(owner, ref)
        except (ValueError, StateError, RpcError):
            return {}
        return {
            field: hmac.digest(self._key, action.encode() + b"\0" + authority, "sha256")[:16].hex()
            for action, field in LOCAL_ACTIONS.items()
        }

    def schedule(self, operation, owner, action, expected_generation, guard):
        ref = self.service._refs.get(operation.run_id)
        if (
            not ref
            or ref.session_id != operation.session_id
            or operation.run_id in self.service.session_sends.linked_runs
            or operation.run_id in self.service._background_delegations
            or not expected_generation
            or self.generations(owner, ref).get(LOCAL_ACTIONS[action]) != expected_generation
        ):
            raise NodeGatewayError("gateway_review_stale")
        authority = self._authority(owner, ref)
        guard()
        item = _Request(owner, ref, operation.run_id, uuid4().hex, self.clock() + _TTL,
                        authority, action)
        self._key = secrets.token_bytes(32)
        self.pending = item
        return item.ack()

    def settled(self, run_id, task):
        """Called after the settlement admission has advanced its generation."""
        item = self.pending
        if not item or item.run_id != run_id:
            return
        self.pending = None
        if task.cancelled() or task.exception() is not None or self.clock() >= item.deadline:
            return
        try:
            with self.service.profile_gate.admit("service.restart.settled"):
                if self._authority(item.owner, item.ref) != item.authority:
                    return
                run = self.service._run_value(item.ref, run_id)
            if (
                run["status"] != "completed"
                or run["outcome"] != "known"
                or not run["cleanup_confirmed"]
                or run["error"]
            ):
                return
            if not any(
                row.get("tool_name") == "gateway"
                and row.get("succeeded") is True
                and row.get("verified") is True
                and row.get("output_truncated") is False
                and row.get("output") == json.dumps(item.ack())
                for row in run["action_receipts"]
            ):
                return
        except (StateError, ValueError, RpcError, OSError):
            return
        item.scope = self.service.profile_lease.scope
        self.pending = item

    def _identity(self):
        scope = self.service.profile_lease.scope
        return {"profile_id": scope.profile_id, "generation": scope.generation, "pid": os.getpid()}

    def _ticket(self, owner, session_id, *, release=False):
        self._expire()
        item = self.pending
        if not item or not item.scope or owner != item.owner or item.ref.session_id != session_id:
            return None
        if release != (item.action in {"update_local", "rollback_local"}):
            return None
        try:
            if self._authority(owner, item.ref) != item.authority:
                self.pending = None
                return None
        except (ValueError, StateError, RpcError):
            self.pending = None
            return None
        identity = self._identity()
        if release:
            del identity["pid"]
            identity["action"] = item.action
        return {
            **identity,
            "request_id": item.request_id,
            "session_id": session_id,
            "run_id": item.run_id,
        }

    def _release(self, method, params, owner):
        supplied = params.get("proposal") if method == "review" else params
        if not isinstance(supplied, dict):
            raise RpcError(-32602, "Falta la propuesta de versión local.")
        session_id = supplied.get("session_id")
        if not isinstance(session_id, str) or not _ID.fullmatch(session_id):
            raise RpcError(-32602, "Falta la conversación exacta.")
        ticket = self._ticket(owner, session_id, release=True)
        if method == "status" and set(params) == {"session_id"}:
            return {"proposal": ticket}
        if not ticket or supplied != ticket or type(supplied["generation"]) is not int:
            raise RpcError(-32042, "release_proposal_stale")
        if method == "dismiss":
            self.pending = None
            return {"dismissed": True}
        if method != "review" or self.service.maintenance_coordinator is None:
            raise RpcError(-32602, "La revisión local no está disponible.")
        # No await between revalidation and handing off the exact owner inputs.
        # Failed admission is retryable. Once a worker owns the review, even a
        # failed inspection cannot reuse this proposal or fall back to manual.
        result = self.service.maintenance_coordinator.proposed_release_review(
            {k: v for k, v in params.items() if k != "proposal"}, ticket, owner
        )
        self.pending = None
        return result

    def _prepare(self, method, params, *, release=False):
        owner = authenticated_client.get()
        if not owner:
            raise RpcError(-32003, "Se requiere la conexión firmada del dueño.")
        self.service.client_authority.lookup(owner, scope="owner")
        if release:
            return self._release(method, params, owner)
        if method == "identity":
            if params:
                raise RpcError(-32602, "La consulta de identidad no admite parámetros.")
            return self._identity()
        key = params.get("session_id")
        if not isinstance(key, str) or not _ID.fullmatch(key):
            raise RpcError(-32602, "Falta la conversación exacta.")
        ticket = self._ticket(owner, key)
        if method == "status" and set(params) == {"session_id"}:
            return {"request": ticket}
        if (
            not ticket
            or params != ticket
            or type(params["generation"]) is not int
            or type(params["pid"]) is not int
        ):
            raise RpcError(-32041, "La solicitud de reinicio ya no coincide.")
        if method == "dismiss":
            self.pending = None
            return {"dismissed": True}
        if method != "claim":
            raise RpcError(-32602, "La consulta de reinicio no es válida.")
        if self.service.store.list_sessions(temporary=True, include_archived=True, limit=1):
            raise RpcError(-32037, "profile_not_quiescent")
        return ticket

    def handlers(self):
        def control(method, *, release=False):
            async def invoke(params):
                gate = self.service.profile_gate
                try:
                    # Validate inside admission, then atomically check quiescence
                    # without counting our own reader. No await between the two.
                    prefix = "gateway.update.proposal." if release else "gateway.service_restart."
                    with gate.admit(prefix + method):
                        result = self._prepare(method, params, release=release)
                    if method != "claim":
                        return result
                    self._expire()
                    item = self.pending
                    if not item or not item.scope:
                        raise RpcError(-32041, "La solicitud de reinicio caducó.")
                    maintenance = self.service.maintenance_coordinator
                    if maintenance is not None and maintenance.blocks_restart():
                        raise RpcError(-32037, "profile_not_quiescent")
                    gate.reserve_restart(item.scope)
                    self.pending = None
                    return {"request": result, "draining": True}
                except ClientIdentityError:
                    raise RpcError(
                        -32003, "Esta operación requiere la conexión del dueño."
                    ) from None
                except HostProfileError as error:
                    raise RpcError(-32037, error.code) from None

            return invoke

        return {
            "gateway.service_restart." + method: control(method)
            for method in ("identity", "status", "claim", "dismiss")
        } | {
            "gateway.update.proposal." + method: control(method, release=True)
            for method in ("status", "dismiss", "review")
        }
