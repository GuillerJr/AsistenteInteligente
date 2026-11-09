"""Real TLS sockets; device effects and owner approvals stay synthetic."""

import asyncio
import contextlib
import json
import socket
import ssl
import sys
import tempfile
from pathlib import Path

import pytest
from zeroconf import ServiceInfo

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.device_node_contract import CANVAS_COMMANDS
from jarvis_core.node_client import DeviceClient
from jarvis_core.node_gateway import (
    PROTOCOL,
    SERVICE_TYPE,
    NodeGateway,
    NodeGatewayClient,
    NodeGatewayError,
    _candidate,
    discover,
    listener_spec,
)
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService

SPEC = {"address": "127.0.0.1", "port": 0, "peers": "127.0.0.1/32", "advertise": False}


def client(endpoint, *, pin=None):
    return NodeGatewayClient(endpoint["address"], endpoint["port"],
                             pin or endpoint["certificate_sha256"])


@pytest.mark.parametrize("patch", [
    {"address": "0.0.0.0"}, {"address": "example.com"}, {"address": "8.8.8.8"},
    {"peers": "0.0.0.0/0"}, {"peers": "192.168.1.0/24"}, {"peers": "127.0.0.1"},
    {"peers": "127.0.0.1/24"}, {"port": True}, {"advertise": "true"},
])
def test_no_wildcard_dns_public_ip_or_implicit_peer_range(patch):
    with pytest.raises(NodeGatewayError):
        listener_spec(SPEC | patch)


async def raw_exchange(endpoint, value, *, alpn=PROTOCOL):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_alpn_protocols([alpn])
    reader, writer = await asyncio.open_connection(endpoint["address"], endpoint["port"],
                                                  ssl=context, server_hostname="")
    try:
        try:
            writer.write(json.dumps(value).encode() + b"\n")
            await writer.drain()
            return await asyncio.wait_for(reader.read(), 4)
        except OSError:
            return b""
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def test_gateway_does_not_dispatch_wrong_pin_origin_or_web_protocol(tmp_path):
    calls = []
    gateway = NodeGateway(tmp_path / "id", lambda method, params: calls.append((method, params)))
    endpoint = (await gateway.start(SPEC))["endpoint"]
    try:
        with pytest.raises(NodeGatewayError, match="gateway_identity_mismatch"):
            await client(endpoint, pin="f" * 64).call("node.challenge", {})
        basic = {"jsonrpc": "2.0", "id": 1, "method": "node.challenge", "params": {}}
        assert not await raw_exchange(endpoint, basic | {"origin": "https://untrusted.invalid"})
        assert not await raw_exchange(endpoint, basic, alpn="http/1.1")
        error = json.loads(await raw_exchange(endpoint, basic | {"method": "sessions.list"}))
        assert error["error"]["code"] == -32601
        assert calls == []
        assert await client(endpoint).call("node.challenge", {"fixture": True}) is None
        assert calls == [("node.challenge", {"fixture": True})]
    finally:
        await gateway.aclose()
    assert gateway.status() == {"running": False, "endpoint": None}
    assert not gateway.blocks_maintenance
    with pytest.raises(NodeGatewayError, match="gateway_exchange_unconfirmed"):
        await client(endpoint).call("node.challenge", {})


async def test_peer_cidr_is_checked_before_tls_and_pin_persists(tmp_path):
    directory = tmp_path / "id"
    gateway = NodeGateway(directory, lambda *_: pytest.fail("foreign source reached dispatch"))
    first = (await gateway.start(SPEC | {"peers": "127.0.0.2/32"}))["endpoint"]
    try:
        with pytest.raises(NodeGatewayError, match="gateway_exchange_unconfirmed"):
            await client(first).call("node.challenge", {})
    finally:
        await gateway.aclose()
    replacement = NodeGateway(directory, lambda *_: {"marker": True})
    second = (await replacement.start(SPEC))["endpoint"]
    try:
        assert second["certificate_sha256"] == first["certificate_sha256"]
        assert await client(second).call("node.challenge", {}) == {"marker": True}
    finally:
        await replacement.aclose()


async def test_pending_handshakes_are_bounded_and_cancelled_on_shutdown(tmp_path):
    gateway = NodeGateway(tmp_path / "id", lambda *_: pytest.fail("cleartext reached dispatch"),
                          max_connections=1)
    endpoint = (await gateway.start(SPEC))["endpoint"]
    r1, w1 = await asyncio.open_connection(endpoint["address"], endpoint["port"])
    r2, w2 = await asyncio.open_connection(endpoint["address"], endpoint["port"])
    try:
        assert await asyncio.wait_for(r2.read(), 2) == b""
        await gateway.aclose()
        assert await asyncio.wait_for(r1.read(), 2) == b""
        assert not gateway.blocks_maintenance
    finally:
        w1.close()
        w2.close()
        await asyncio.gather(w1.wait_closed(), w2.wait_closed(), return_exceptions=True)
        await gateway.aclose()


def test_discovery_candidates_never_supply_a_trusted_pin():
    info = ServiceInfo(SERVICE_TYPE, f"prueba.{SERVICE_TYPE}", port=1256,
                       addresses=[socket.inet_aton("192.168.0.7"), socket.inet_aton("8.8.8.8")],
                       properties={b"v": b"1", b"sha256": b"a" * 64})
    assert _candidate(info) == [{"address": "192.168.0.7", "port": 1256,
                                "unverified_sha256": "a" * 64}]
    spoof = ServiceInfo(SERVICE_TYPE, f"prueba.{SERVICE_TYPE}", port=1256,
                        properties={b"v": b"1", b"sha256": b"not-a-pin"})
    assert _candidate(spoof) == []


async def test_advertisement_failure_closes_listener_and_no_alternate_endpoint(tmp_path):
    events = []

    class FailingAdvertisement:
        def __init__(self, address, port, pin):
            events.append((address, port, pin))

        async def start(self):
            raise OSError

        async def aclose(self):
            events.append("closed")

    gateway = NodeGateway(tmp_path / "id", lambda *_: None, advertise_with=FailingAdvertisement)
    with pytest.raises(NodeGatewayError, match="gateway_listener_unavailable"):
        await gateway.start(SPEC | {"advertise": True})
    assert events[-1] == "closed"
    assert not gateway.blocks_maintenance and not gateway.status()["running"]
    address, port, pin = events[0]
    with pytest.raises(NodeGatewayError, match="gateway_exchange_unconfirmed"):
        await NodeGatewayClient(address, port, pin).call("node.challenge", {})


@pytest.mark.skipif(sys.platform != "linux", reason="loopback multicast exercised on Ubuntu CI")
async def test_bonjour_on_loopback_discovers_the_exact_tls_endpoint(tmp_path):
    gateway = NodeGateway(tmp_path / "id", lambda *_: {"marker": "TLS exacto"})
    endpoint = (await gateway.start(SPEC | {"advertise": True}))["endpoint"]
    try:
        rows = await discover("127.0.0.1")
        expected = {"address": endpoint["address"], "port": endpoint["port"],
                    "unverified_sha256": endpoint["certificate_sha256"]}
        assert expected in rows
        # The pin comes from the owner-approved endpoint, not the DNS response.
        assert await client(endpoint).call("node.challenge", {}) == {"marker": "TLS exacto"}
    finally:
        await gateway.aclose()


class Peer:
    async def aclose(self):
        pass


async def _gateway_review(rpc, action, arguments=None):
    return await rpc.call("gateway.review", {"action": action, "arguments": arguments or {}})


async def _gateway_decision(rpc, review, approve=True):
    return await rpc.call("gateway.decide", {
        "review_id": review["review_id"], "review_digest": review["review_digest"],
        "approve": approve,
    })


async def test_signed_owner_start_pair_and_revoke_over_tls_while_local_chat_stays_available():
    async def decision(rpc, prefix, action, arguments, *, approve=True):
        review = await rpc.call(prefix + ".review", {"action": action, "arguments": arguments})
        response = await rpc.call(prefix + ".decide", {
            "review_id": review["review_id"], "review_digest": review["review_digest"],
            "approve": approve,
        })
        return response, review

    with tempfile.TemporaryDirectory(prefix="jng-") as root:
        profile = Path(root).resolve() / "p"
        profile.mkdir(mode=0o700)
        owner, node = ClientIdentity.generate(), ClientIdentity.generate()
        service = JarvisService(profile, Peer(), bootstrap_public_key=owner.public_key)
        await service.start()
        try:
            async with LocalRpcClient(profile, identity=owner) as rpc:
                assert not (await rpc.call("gateway.status"))["running"]
                rejected, _ = await decision(rpc, "gateway", "start", SPEC, approve=False)
                assert not rejected["running"]
                active, review = await decision(rpc, "gateway", "start", SPEC)
                with pytest.raises(RpcError, match="gateway_review_stale"):
                    await rpc.call("gateway.decide", {
                        "review_id": review["review_id"], "review_digest": review["review_digest"],
                        "approve": True,
                    })
                remote = client(active["endpoint"])
                device = DeviceClient(remote, node)
                with pytest.raises(RpcError):
                    await device.request("presence", {"capabilities": [], "status": "ready"})
                commands = sorted({"notification.show"} | CANVAS_COMMANDS)
                paired = await device.request("pair", {
                    "label": "Nodo sintético", "platform": "macos",
                    "capabilities": commands,
                })
                assert paired["node_id"] == node.client_id
                assert paired["status"] == "pending"
                await decision(rpc, "nodes", "pair", {"node_id": node.client_id})
                assert (await device.request("presence", {
                    "capabilities": commands, "status": "ready",
                }))["presence"] == "online"
                await device.request("sessions", {
                    "sessions": [{"id": "desk", "label": "Prueba TLS"}],
                })
                url = "https://example.com/canvas"
                canvas_id = "a" * 32
                request = {
                    "node_id": node.client_id, "session_id": "desk", "command": "canvas.present",
                    "arguments": {"canvas_id": canvas_id, "url": url},
                    "request_id": "canvas-tls", "ttl_seconds": 75,
                }
                work, _ = await decision(rpc, "nodes", "invoke", request)
                [claim] = (await device.request("poll", {"limit": 1}))["work"]
                assert claim["work_id"] == work["work_id"]
                assert claim["arguments"] == request["arguments"]
                claim_args = {key: claim[key] for key in ("work_id", "claim")}
                assert (await device.request("authorize", claim_args))["authorized"]
                assert (await device.request("check", claim_args))["checked"]
                receipt = {"canvas_id": canvas_id, "revision": 1, "visible": True, "url": url}
                assert (await device.request("finish", {
                    **claim_args, "status": "reported", "result": receipt,
                }))["accepted"]
                stored = await rpc.call("nodes.work.get", {"work_id": work["work_id"]})
                assert stored["result"] == receipt and stored["effect"] == "reported_unverified"

                stale = await _gateway_review(rpc, "restart")
                denied = await _gateway_decision(rpc, await _gateway_review(rpc, "restart"), False)
                assert not denied["approved"] and denied["endpoint"] == active["endpoint"]
                challenge = await remote.call("node.challenge", {"public_key": node.public_key})
                restarted = await _gateway_decision(rpc, await _gateway_review(rpc, "restart"))
                assert restarted["approved"] and restarted["endpoint"] == active["endpoint"]
                assert challenge["nonce"] not in service.device_management.store._challenges
                with pytest.raises(RpcError, match="gateway_review_stale"):
                    await _gateway_decision(rpc, stale)
                assert (await rpc.call("nodes.describe", {
                    "node_id": node.client_id,
                }))["presence"] == "offline"
                assert (await device.request("presence", {
                    "capabilities": commands, "status": "ready",
                }))["presence"] == "online"

                stopped, _ = await decision(rpc, "gateway", "stop", {})
                assert not stopped["running"]
                assert (await rpc.call("nodes.describe", {
                    "node_id": node.client_id,
                }))["presence"] == "offline"
                active, _ = await decision(rpc, "gateway", "start", SPEC)
                assert active["endpoint"]["certificate_sha256"] == remote.pin
                device = DeviceClient(client(active["endpoint"]), node)
                assert (await device.request("presence", {
                    "capabilities": ["notification.show"], "status": "ready",
                }))["presence"] == "online"
                await decision(rpc, "nodes", "revoke", {"node_id": node.client_id})
                with pytest.raises(RpcError):
                    await device.request("presence", {"capabilities": [], "status": "ready"})
                stopped, _ = await decision(rpc, "gateway", "stop", {})
                assert not stopped["running"]
                assert (await rpc.call("service.local_status"))["profile_id"]
        finally:
            await service.aclose()


async def test_signed_gateway_cleanup_can_release_only_retained_transport_custody():
    class FailingAdvertisement:
        close_calls = 0

        def __init__(self, *_):
            pass

        async def start(self):
            pass

        async def aclose(self):
            self.close_calls += 1
            if self.close_calls < 3:
                raise OSError("synthetic close failure")

    with tempfile.TemporaryDirectory(prefix="jgc-") as root:
        profile = Path(root).resolve() / "p"
        profile.mkdir(mode=0o700)
        owner = ClientIdentity.generate()
        service = JarvisService(profile, Peer(), bootstrap_public_key=owner.public_key)
        device = service.device_management
        device.gateway._advertise_with = FailingAdvertisement
        await service.start()
        try:
            async with LocalRpcClient(profile, identity=owner) as rpc:
                maintenance_status = "gateway.maintenance.status"
                assert (await rpc.call(maintenance_status))["cleanup_available"] is False
                active = await _gateway_decision(rpc, await _gateway_review(
                    rpc, "start", SPEC | {"advertise": True}))
                assert active["running"]
                with pytest.raises(RpcError, match="gateway_cleanup_unavailable"):
                    await _gateway_review(rpc, "cleanup")
                token = device.restart_generation(owner.client_id)
                assert token is not None

                with pytest.raises(NodeGatewayError, match="gateway_cleanup_incomplete") as error:
                    await device.restart_for_model(owner.client_id, token, lambda: None)
                assert error.value.effect_status == "unknown"
                assert await rpc.call(maintenance_status) == {
                    "running": False, "endpoint": None, "cleanup_available": True,
                }
                with pytest.raises(RpcError, match="gateway_cleanup_review_required"):
                    await _gateway_review(rpc, "stop")
                assert device.restart_generation(owner.client_id) is None
                stale = await _gateway_review(rpc, "cleanup")
                denied = await _gateway_decision(rpc, await _gateway_review(rpc, "cleanup"), False)
                assert not denied["approved"] and device.gateway._advertiser.close_calls == 1

                token = device.cleanup_generation(owner.client_id)
                assert token is not None
                with pytest.raises(NodeGatewayError, match="gateway_cleanup_incomplete") as error:
                    await device.cleanup_for_model(owner.client_id, token, lambda: None)
                assert error.value.effect_status == "unknown"
                with pytest.raises(RpcError, match="gateway_review_stale"):
                    await _gateway_decision(rpc, stale)
                approved = await _gateway_decision(rpc, await _gateway_review(rpc, "cleanup"))
                assert approved == {"approved": True, "running": False, "endpoint": None}
                assert not device.gateway.blocks_maintenance
                assert (await rpc.call(maintenance_status))["cleanup_available"] is False
        finally:
            await service.aclose()


async def test_gateway_restart_revalidates_authority_after_confirmed_close_before_reopen():
    events = []

    class RevokingAdvertisement:
        def __init__(self, *_):
            pass

        async def start(self):
            events.append("opened")

        async def aclose(self):
            events.append("closed")

    def authority():
        if events[-1] == "closed":
            raise NodeGatewayError("synthetic_authority_revoked")

    with tempfile.TemporaryDirectory(prefix="jgr-") as root:
        profile = Path(root).resolve() / "p"
        profile.mkdir(mode=0o700)
        owner = ClientIdentity.generate()
        service = JarvisService(profile, Peer(), bootstrap_public_key=owner.public_key)
        device = service.device_management
        device.gateway._advertise_with = RevokingAdvertisement
        await service.start()
        try:
            async with LocalRpcClient(profile, identity=owner) as rpc:
                await _gateway_decision(rpc, await _gateway_review(
                    rpc, "start", SPEC | {"advertise": True}))
                token = device.restart_generation(owner.client_id)
                with pytest.raises(NodeGatewayError, match="synthetic_authority_revoked") as error:
                    await device.restart_for_model(owner.client_id, token, authority)
                assert error.value.effect_status == "known"
                assert events == ["opened", "closed"]
                assert await rpc.call("gateway.status") == {"running": False, "endpoint": None}
                assert not device.gateway.blocks_maintenance
        finally:
            await service.aclose()
