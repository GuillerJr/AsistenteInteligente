"""Owner-reviewed, ephemeral exchanges between two independent Jarvis services."""

import asyncio
import json
import time
from dataclasses import dataclass, field, replace
from uuid import uuid4

from .agent_link import AgentLink, AgentLinkError
from .agent_messages import (
    SECOND,
    Contact,
    Exchange,
    content,
    digest,
    identity,
    require,
    timeout,
    validate_message,
)
from .protocol import RpcError, authenticated_client
from .runtime import ApprovalRequest
from .state import SessionRef
from .tools import (
    canonical_arguments,
    check_tool_authority,
    operation_digest,
    revalidate_committed_tool_authority,
)

_TOOL = "agent_exchange"
_STALE = "El enlace, el turno o la revisión cambió o caducó. Actualiza el intercambio."
_UNAVAILABLE = "No se pudo abrir el enlace local entre servicios de Jarvis."
_FIELDS = {"pair": {"code"}, "ask": {"text", "run_id", "timeout_seconds"},
           "reply": {"text", "parent_id"}, "revoke": set()}


def _current(value):
    if not value:
        raise RpcError(-32030, _STALE)


@dataclass(frozen=True)
class _Review:
    operation: ApprovalRequest
    peer: Contact
    deadline: int


@dataclass
class _Route:
    owner: str
    ref: SessionRef
    scope: tuple
    local: Contact
    peer: Contact | None = None
    review: _Review | None = None
    items: dict[str, Exchange] = field(default_factory=dict)

    def reserve(self, now):
        # A valid envelope must never outlive its replay protection.
        if len(self.items) >= 32:
            for key, item in self.items.items():
                if item.deadline <= now and item.status != "sending":
                    del self.items[key]
                    return
            raise RpcError(-32030, "El buzón está lleno. Espera a que venza un intercambio.")

    def parent(self, parent_id, now):
        item = self.items.get(identity(parent_id))
        _current(item and item.incoming and item.status == "pending" and now < item.deadline)
        return item


class AgentExchanges:
    def __init__(self, service):
        self.service = service
        self.routes: dict[SessionRef, _Route] = {}
        self.link = AgentLink(service.directory, self.receive, self.allowed,
                              recover_stale=service.profile_lease.assert_current)
        self.clock = time.monotonic_ns

    def handlers(self):
        return {"a2a.status": self.status, "a2a.review": self.review, "a2a.decide": self.decide}

    def revoke(self, owner=None, *, ref=None):
        removed = [key for key, route in self.routes.items()
                   if (owner is None or route.owner == owner) and (ref is None or ref == key)]
        for key in removed:
            del self.routes[key]
        return len(removed)

    async def aclose(self):
        self.revoke()
        await self.link.aclose()

    def _scope(self, owner, ref, *, claim=False):
        service = self.service
        service.profile_lease.assert_current()
        service.client_authority.lookup(owner, scope="owner")
        _current(not service._closing and not service._maintenance
                 and ref not in service._retiring_sessions)
        session = service.store.get_session(ref)
        _current(not session.archived)
        product = service.product
        if claim:
            product.enable(owner)
        if not product.enabled or not product.coordination.owns_context(
                owner, ref, unbound_owner=product.primary_owner if claim else None):
            raise RpcError(-32003, "Solo el dueño del chat puede usar este enlace.")
        binding = product.binding(owner, ref, claim=claim)
        workspace = service.bind_product_workspace(owner, ref)
        _current(binding["owner_id"] == owner and workspace)
        return (service.profile_lease.scope.profile_id, owner, session.created_ns,
                workspace.registry_id, workspace.workspace_id, binding["security_generation"],
                service.authority.session_revocation_version(ref.session_id),
                service.agent_profiles.get(session.agent_id).fingerprint, session.agent_id)

    def _route(self, params, fields, *, create=False):
        require(set(params) == {"session_id", "temporary", *fields}
                and params["temporary"] is False)
        ref = SessionRef(identity(params["session_id"]))
        owner = authenticated_client.get()
        scope = self._scope(owner, ref, claim=create)
        route = self.routes.get(ref)
        if route and route.scope != scope:
            self.revoke(ref=ref)
            route = None
        if route is None and create:
            if len(self.routes) >= 64:
                vacant = next((r for r in self.routes.values() if not r.peer and
                               (not r.review or r.review.deadline <= self.clock())), None)
                if not vacant:
                    raise RpcError(-32030, "Revoca un enlace antes de crear otro.")
                self.revoke(ref=vacant.ref)
            try:
                local = Contact.create(self.link.endpoint, ref.session_id, scope[-1])
            except AgentLinkError:
                raise RpcError(-32030, _UNAVAILABLE) from None
            route = self.routes[ref] = _Route(owner, ref, scope, local)
        _current(route)
        return route

    def _latest(self, ref):
        if not self.service._busy(ref):
            return self.service.store.latest_completed_foreground(ref)

    async def status(self, params):
        route = self._route(params, set(), create=True)
        now = self.clock()
        return {"local": route.local.card, "peer": route.peer.card if route.peer else None,
                "run_id": self._latest(route.ref),
                "items": [item.view(now) for item in route.items.values()]}

    async def review(self, params):
        action = params.get("action")
        require(type(action) is str and action in _FIELDS)
        route = self._route(params, {"action", "local_fingerprint", "peer_fingerprint",
                                     *_FIELDS[action]})
        peer = route.peer
        _current(params["local_fingerprint"] == route.local.fingerprint
                 and params["peer_fingerprint"] == (peer.fingerprint if peer else None)
                 and (peer is None) == (action == "pair"))
        now = self.clock()
        run_id = parent_id = text = seconds = parent_digest = None
        if action == "pair":
            peer = Contact.parse(params["code"], route.local)
        elif action == "ask":
            text, seconds = content(params["text"]), timeout(params["timeout_seconds"])
            run_id = identity(params["run_id"])
            _current(run_id == self._latest(route.ref))
        elif action == "reply":
            text = content(params["text"])
            parent_id = params["parent_id"]
            parent = route.parent(parent_id, now)
            run_id = parent.question["run_id"]
            parent_digest = digest(parent.question)
        view = {"action": action, "local": route.local.card, "peer": peer.card,
                "text": text, "run_id": run_id, "timeout_seconds": seconds,
                "parent_id": parent_id, "expires_in_seconds": 120}
        args = {**view, "scope": list(route.scope), "parent_digest": parent_digest}
        op = ApprovalRequest(run_id or uuid4().hex, route.ref.session_id, uuid4().hex, _TOOL,
                             canonical_arguments(args), "")
        op = replace(op, digest=operation_digest(op))
        route.review = _Review(op, peer, now + 120 * SECOND)
        return {**view, "review_id": op.operation_id, "review_digest": op.digest}

    async def decide(self, params):
        route = self._route(params, {"review_id", "review_digest", "allow"})
        ticket = route.review
        _current(ticket and type(params["allow"]) is bool
                 and params["review_id"] == ticket.operation.operation_id
                 and params["review_digest"] == ticket.operation.digest)
        route.review = None
        op = ticket.operation
        args = json.loads(op.arguments_json)
        receipt = {"operation_id": op.operation_id, "message_id": None, "status": "denied"}
        _current(self.clock() < ticket.deadline)
        if not params["allow"]:
            return receipt

        authority = self.service.authority
        grant = await authority.request(
            op, asyncio.Event(), on_pending=lambda view: authority.decide(
                view.approval_id, params["allow"], review_digest=params["review_digest"]))
        _current(grant)

        def guard():
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            revalidate_committed_tool_authority(_TOOL, args)
            _current(self.routes.get(route.ref) is route
                     and route.scope == self._scope(route.owner, route.ref)
                     and (route.peer is None if args["action"] == "pair"
                          else route.peer == ticket.peer)
                     and self.clock() < ticket.deadline)
            if args["action"] == "ask":
                _current(args["run_id"] == self._latest(route.ref))

        with authority.execution_scope(op, grant):
            check_tool_authority(_TOOL, args, commit=True)
            guard()
            if args["action"] == "pair":
                try:
                    await self.link.start()
                except (AgentLinkError, OSError):
                    raise RpcError(-32030, _UNAVAILABLE) from None
                guard()
                route.peer = ticket.peer
                return {**receipt, "status": "paired"}
            if args["action"] == "revoke":
                self.revoke(ref=route.ref)
                return {**receipt, "status": "revoked"}
            return await self._send(route, args, receipt, guard)

    async def _send(self, route, args, receipt, guard):
        now = self.clock()
        frame = {"kind": args["action"], "source": route.local.fingerprint,
                 "target": route.peer.fingerprint, "id": receipt["operation_id"],
                 "run_id": args["run_id"], "text": args["text"], "sent_ns": now}
        if args["action"] == "ask":
            frame["timeout_seconds"] = args["timeout_seconds"]
            route.reserve(now)
            item = route.items[frame["id"]] = Exchange(frame, False, "sending")
        else:
            item = route.parent(args["parent_id"], now)
            _current(args["parent_digest"] == digest(item.question))
            frame.update(parent_id=args["parent_id"], parent_digest=args["parent_digest"])
            item.reply_id = frame["id"]
            item.status = "sending"

        def before_frame():
            guard()
            _current(self.clock() < item.deadline)

        # Reserve before yielding. A lost ACK never authorizes an automatic retry.
        try:
            ack = await self.link.exchange(route.peer.endpoint, frame, guard=before_frame,
                                           timeout=min(5, (item.deadline - now) / SECOND))
            before_frame()
            _current(ack == {"accepted": digest(frame)})
            if item.incoming:
                item.status, item.reply = "answered", frame["text"]
            elif item.status == "sending":
                item.status = "pending"
            receipt["status"] = "sent"
        except (AgentLinkError, RpcError):
            receipt["status"] = "uncertain"
        finally:
            if item.status == "sending":
                item.status = "uncertain"
        return {**receipt, "message_id": item.question["id"]}

    def allowed(self, public_key):
        return any(route.peer and route.peer.endpoint["public_key"] == public_key
                   for route in self.routes.values())

    async def receive(self, public_key, frame):
        # No generic RPC, tool dispatch, run creation or authority from the sender.
        with self.service.profile_gate.admit("a2a.receive"):
            route = next((r for r in self.routes.values()
                          if r.local.fingerprint == frame.get("target")), None)
            _current(route and route.peer and route.peer.endpoint["public_key"] == public_key
                     and route.peer.fingerprint == frame.get("source")
                     and route.scope == self._scope(route.owner, route.ref))
            now = self.clock()
            validate_message(frame, now)
            _current(frame["id"] not in route.items and not any(
                item.reply_id == frame["id"] for item in route.items.values()))
            if frame["kind"] == "ask":
                route.reserve(now)
                route.items[frame["id"]] = Exchange(frame, True, "pending")
            else:
                item = route.items.get(frame["parent_id"])
                _current(item and not item.incoming
                         and item.status in ("sending", "pending", "uncertain")
                         and item.question["run_id"] == frame["run_id"]
                         and digest(item.question) == frame["parent_digest"]
                         and item.question["sent_ns"] <= frame["sent_ns"]
                         and self.service.store.get_run(
                             route.ref, frame["run_id"]).status == "completed"
                         and self.clock() < item.deadline)
                item.reply, item.reply_id, item.status = frame["text"], frame["id"], "answered"
            return {"accepted": digest(frame)}
