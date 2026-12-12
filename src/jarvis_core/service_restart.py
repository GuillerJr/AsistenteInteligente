"""One-use handoff to the native owner. No self-termination or process signals.

The durable tool result attests only to scheduling. The volatile ticket is
published after that turn settles, and expires with the process or profile.
The supervisor must confirm the exact claim before it may stop its own child.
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


@dataclass
class _Request:
    owner: str
    ref: SessionRef
    run_id: str
    request_id: str
    deadline: float
    authority: bytes
    scope: HostScope | None = None

    def ack(self):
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

    def generation(self, owner, ref):
        self._expire()
        if self.pending:
            return None
        try:
            authority = self._authority(owner, ref)
        except (ValueError, StateError, RpcError):
            return None
        return hmac.digest(self._key, authority, "sha256")[:16].hex()

    def schedule(self, operation, owner, expected_generation, guard):
        ref = self.service._refs.get(operation.run_id)
        if (
            not ref
            or ref.session_id != operation.session_id
            or operation.run_id in self.service.session_sends.linked_runs
            or operation.run_id in self.service._background_delegations
            or self.generation(owner, ref) != expected_generation
        ):
            raise NodeGatewayError("gateway_review_stale")
        authority = self._authority(owner, ref)
        guard()
        item = _Request(owner, ref, operation.run_id, uuid4().hex, self.clock() + _TTL, authority)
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

    def _ticket(self, owner, session_id):
        self._expire()
        item = self.pending
        if not item or not item.scope or owner != item.owner or item.ref.session_id != session_id:
            return None
        try:
            if self._authority(owner, item.ref) != item.authority:
                self.pending = None
                return None
        except (ValueError, StateError, RpcError):
            self.pending = None
            return None
        return {
            **self._identity(),
            "request_id": item.request_id,
            "session_id": session_id,
            "run_id": item.run_id,
        }

    def _prepare(self, method, params):
        owner = authenticated_client.get()
        if not owner:
            raise RpcError(-32003, "Se requiere la conexión firmada del dueño.")
        self.service.client_authority.lookup(owner, scope="owner")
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
        def control(method):
            async def invoke(params):
                gate = self.service.profile_gate
                try:
                    # Validate inside admission, then atomically check quiescence
                    # without counting our own reader. No await between the two.
                    with gate.admit("service.restart." + method):
                        result = self._prepare(method, params)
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
                        -32003, "Esta conexión no puede reiniciar el servicio."
                    ) from None
                except HostProfileError as error:
                    raise RpcError(-32037, error.code) from None

            return invoke

        return {
            "gateway.service_restart." + method: control(method)
            for method in ("identity", "status", "claim", "dismiss")
        }
