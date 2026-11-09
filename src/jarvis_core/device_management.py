"""Owner-only device and gateway controls over the existing signed local IPC."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import time

from jarvis_core.client_identity import ClientIdentityError, client_directory
from jarvis_core.device_nodes import DeviceNodeError, DeviceNodeStore
from jarvis_core.host_profile import HostProfileError
from jarvis_core.node_gateway import METHODS, NodeGateway, NodeGatewayError, listener_spec
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.protocol import RpcError, _encode, authenticated_client

OWNER_READS = frozenset({
    "nodes.list", "nodes.describe", "nodes.pairings", "nodes.work.get", "nodes.sessions",
    "gateway.status",
})
_OWNER_NODE_METHODS = (OWNER_READS - {"gateway.status"}) | {"nodes.review", "nodes.decide"}


class DeviceManagement:
    def __init__(self, service):
        self.service = service
        self.directory = client_directory(service.directory)
        self._store = None
        self._canvas_key = secrets.token_bytes(32)
        self._gateway_owner = None
        self._reviews = {}
        self._revocation_task = None
        self._unsettled_revocations = set()
        self._lock = asyncio.Lock()
        self.gateway = NodeGateway(self.directory / "gateway", self._remote)

    def _assert_owner(self, owner):
        self.service.profile_lease.assert_current()
        if self.service._closing or self.service._maintenance:
            raise HostProfileError("device_profile_unavailable")
        return self.service.client_authority.lookup(owner, scope="owner")

    @property
    def store(self):
        if self._store is None:
            self._store = DeviceNodeStore(
                self.directory / "device-nodes", assert_owner=self._assert_owner)
        return self._store

    @property
    def blockers(self):
        values = []
        if self.gateway.blocks_maintenance:
            values.append("device_gateway_active_or_cleanup")
        if self._unsettled_revocations or (
                self._store is not None and self._store.blocks_maintenance):
            values.append("device_work_active_or_cleanup")
        return tuple(values)

    def _remote(self, method, params):
        try:
            with self.service.profile_gate.admit(method, mutating=True):
                self._assert_owner(self._gateway_owner)
                return self.store.node_rpc(method, params, ingress="remote")
        except (HostProfileError, ClientIdentityError):
            raise RpcError(-32003, "La autoridad del gateway ya no está vigente.") from None
        except (DeviceNodeError, PrivateJsonError) as error:
            raise RpcError(-32045, error.code) from None

    def handlers(self):
        methods = _OWNER_NODE_METHODS | METHODS | {
            "gateway.status", "gateway.review", "gateway.decide",
        }

        def handler(method):
            async def handle(params):
                owner = authenticated_client.get()
                self._assert_owner(owner)
                try:
                    if method == "gateway.status":
                        if params:
                            raise NodeGatewayError("gateway_parameters_invalid")
                        return self.gateway.status()
                    if method == "gateway.review":
                        return self._review(owner, params)
                    if method == "gateway.decide":
                        return await self._decide(owner, params)
                    if method not in OWNER_READS:
                        self._settle_revocations()
                    if method in METHODS:
                        return self.store.node_rpc(method, params)
                    return self.store.owner_rpc(owner, method, params)
                except (NodeGatewayError, DeviceNodeError) as error:
                    raise RpcError(-32045, error.code) from None
            return handle

        return {method: handler(method) for method in methods}

    def _review(self, owner, params):
        if (type(params) is not dict or set(params) != {"action", "arguments"}
                or params["action"] not in ("start", "stop")
                or type(params["arguments"]) is not dict):
            raise NodeGatewayError("gateway_parameters_invalid")
        action, args = params["action"], params["arguments"]
        if action == "start":
            listener_spec(args)
        elif args:
            raise NodeGatewayError("gateway_parameters_invalid")
        now = time.monotonic()
        self._reviews = {key: value for key, value in self._reviews.items() if value[0] > now}
        if len(self._reviews) >= 16:
            raise NodeGatewayError("gateway_review_capacity")
        review = {
            "review_id": secrets.token_hex(16), "action": action, "arguments": args,
            "expected_status": self.gateway.status(), "expires_in_seconds": 120,
        }
        review["review_digest"] = hashlib.sha256(_encode(review, 4096)).hexdigest()
        self._reviews[review["review_id"]] = (now + 120, owner, review)
        return review

    async def _decide(self, owner, params):
        async with self._lock:
            self._assert_owner(owner)
            return await self._decide_locked(owner, params)

    async def _decide_locked(self, owner, params):
        if (type(params) is not dict or set(params) != {"review_id", "review_digest", "approve"}
                or type(params["review_id"]) is not str or type(params["approve"]) is not bool):
            raise NodeGatewayError("gateway_parameters_invalid")
        stored = self._reviews.get(params["review_id"])
        if (stored is None or stored[0] <= time.monotonic() or stored[1] != owner
                or stored[2]["review_digest"] != params["review_digest"]):
            raise NodeGatewayError("gateway_review_stale")
        del self._reviews[params["review_id"]]
        review = stored[2]
        if not params["approve"]:
            return {"approved": False, **self.gateway.status()}
        if self.gateway.status() != review["expected_status"]:
            raise NodeGatewayError("gateway_review_stale")
        if review["action"] == "start":
            if self._gateway_owner is not None:
                raise NodeGatewayError("gateway_already_running_or_closing")
            self._gateway_owner = owner
            try:
                return {"approved": True, **await self.gateway.start(
                    review["arguments"], assert_current=lambda: self._assert_owner(owner))}
            except BaseException:
                self._gateway_owner = None
                raise
        await self._close_gateway()
        return {"approved": True, **self.gateway.status()}

    async def _close_gateway(self):
        # Stop authority before any network close awaits. A subsequent start
        # uses a fresh challenge epoch, even if the TLS identity is unchanged.
        self._gateway_owner = None
        if self._store is not None:
            self._store.invalidate_challenges(ingress="remote")
        await self.gateway.aclose()

    async def _close_revoked(self, client_id):
        async with self._lock:
            if self._gateway_owner == client_id:
                await self._close_gateway()

    def client_revoked(self, client_id):
        self._reviews = {key: row for key, row in self._reviews.items() if row[1] != client_id}
        if self._store is not None:
            self._unsettled_revocations.add(client_id)
            try:
                self._settle_revocations()
            except (DeviceNodeError, PrivateJsonError):
                # Client admission is already revoked. Work revalidates it
                # before any release, even while the durable receipt is pending.
                pass
        if self._gateway_owner == client_id and (
                self._revocation_task is None or self._revocation_task.done()):
            if self._revocation_task is not None:
                self._revocation_task.exception()
            self._revocation_task = asyncio.create_task(self._close_revoked(client_id))

    def _settle_revocations(self):
        if self._store is not None:
            self._store.retry_cleanup()
        for client_id in tuple(self._unsettled_revocations):
            self._store.revoke_owner(client_id)
            self._unsettled_revocations.remove(client_id)

    async def aclose(self):
        if self._revocation_task is not None:
            await asyncio.gather(self._revocation_task, return_exceptions=True)
            self._revocation_task = None
        async with self._lock:
            await self._close_gateway()
            self._settle_revocations()
