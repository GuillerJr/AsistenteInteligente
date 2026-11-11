"""Loopback TLS between two QA profiles, with a synthetic device worker."""

import base64
import hashlib
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.device_node_contract import CANVAS_COMMANDS
from jarvis_core.node_client import DeviceClient
from jarvis_core.node_gateway import NodeGatewayClient, NodeGatewayError
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService

LOOPBACK = {"address": "127.0.0.1", "port": 0, "peers": "127.0.0.1/32", "advertise": False}
SESSION = {"id": "device-qa", "label": "Mesa sintética"}
CAPABILITIES = sorted(CANVAS_COMMANDS | {"file.read", "file.write", "notification.show"})
NOTICE = {"title": "Jarvis QA", "body": "Sólo recorrido de cola"}


class DisconnectedProvider:
    async def aclose(self):
        pass


async def _start_profile(stack, path):
    path.mkdir(mode=0o700)
    owner = ClientIdentity.generate()
    service = JarvisService(path, DisconnectedProvider(), bootstrap_public_key=owner.public_key)
    stack.push_async_callback(service.aclose)
    await service.start()
    rpc = await stack.enter_async_context(LocalRpcClient(path, identity=owner))
    return rpc, owner


async def _decide(rpc, family, action, arguments):
    review = await rpc.call(f"{family}.review", {"action": action, "arguments": arguments})
    result = await rpc.call(f"{family}.decide", {
        "review_id": review["review_id"], "review_digest": review["review_digest"], "approve": True,
    })
    assert result["approved"] is True
    return result


def _transport(endpoint, *, pin=None):
    return NodeGatewayClient(endpoint["address"], endpoint["port"],
                             pin if pin is not None else endpoint["certificate_sha256"])


async def _announce(device):
    assert (await device.request("presence", {
        "capabilities": CAPABILITIES, "status": "ready",
    }))["presence"] == "online"
    assert await device.request("sessions", {"sessions": [SESSION]}) == {"sessions": [SESSION]}


async def _submit(owner, node_id, request_id, command, arguments, *, action="invoke"):
    return (await _decide(owner, "nodes", action, {
        "node_id": node_id, "session_id": SESSION["id"], "command": command,
        "arguments": arguments, "request_id": request_id, "ttl_seconds": 120,
    }))["work_id"]


async def _claim(device, work_id, command, arguments):
    [work] = (await device.request("poll", {"limit": 1}))["work"]
    assert (work["work_id"], work["session_id"], work["command"], work["arguments"]) == (
        work_id, SESSION["id"], command, arguments,
    )
    claim = {"work_id": work_id, "claim": work["claim"]}
    assert (await device.request("authorize", claim))["authorized"]
    return claim, work["arguments"]


async def _finish(owner, device, claim, result):
    assert await device.request("finish", claim | {"status": "reported", "result": result}) == {
        "accepted": True, "duplicate": False, "status": "reported",
    }
    stored = await owner.call("nodes.work.get", {"work_id": claim["work_id"]})
    assert (stored["status"], stored["effect"], stored["result"]) == (
        "reported", "reported_unverified", result,
    )
    assert await device.request("poll", {"limit": 1}) == {"work": []}
    return stored["result"]


async def _canvas_roundtrip(owner, device, node_id):
    canvas_id = "a" * 32
    for revision, command, url in (
        (1, "canvas.present", "https://example.com/"),
        (2, "canvas.navigate", "https://example.org/"),
        (3, "canvas.hide", None),
    ):
        arguments = {"canvas_id": canvas_id}
        if revision > 1:
            arguments["expected_revision"] = revision - 1
        if url is not None:
            arguments["url"] = url
        work = await _submit(owner, node_id, f"canvas-{revision}", command, arguments)
        claim, _ = await _claim(device, work, command, arguments)
        assert (await device.request("check", claim))["checked"] is True
        # These receipts exercise the real wire and validation without opening WebKit.
        report = {
            "canvas_id": canvas_id, "revision": revision, "visible": url is not None, "url": url,
        }
        with pytest.raises(RpcError, match="node_result_invalid"):
            await device.request("finish", claim | {
                "status": "reported", "result": report | {"revision": revision + 1},
            })
        await _finish(owner, device, claim, report)


def _payload(data):
    return {"data_base64": base64.b64encode(data).decode("ascii"),
            "sha256": hashlib.sha256(data).hexdigest()}


async def _file_roundtrip(owner, device, node_id, profile_a, profile_b):
    outgoing = profile_a / "send-a.bin"
    outgoing.write_bytes(b"JARVIS QA A to B\x00\xff")
    sent = _payload(outgoing.read_bytes())
    arguments = {"selection_id": "qa-write", **sent}
    work = await _submit(owner, node_id, "file-to-b", "file.write", arguments)
    claim, delivered = await _claim(device, work, "file.write", arguments)
    received = base64.b64decode(delivered["data_base64"], validate=True)
    assert _payload(received)["sha256"] == delivered["sha256"]
    destination = profile_b / "received-b.bin"
    with destination.open("xb") as stream:
        stream.write(received)
    await _finish(owner, device, claim, {"sha256": delivered["sha256"], "bytes": len(received)})
    assert destination.read_bytes() == outgoing.read_bytes()

    outgoing = profile_b / "send-b.bin"
    outgoing.write_bytes(b"JARVIS QA B to A\x00\xfe")
    arguments = {"selection_id": "qa-read"}
    work = await _submit(owner, node_id, "file-to-a", "file.read", arguments)
    claim, _ = await _claim(device, work, "file.read", arguments)
    received = await _finish(owner, device, claim, _payload(outgoing.read_bytes()))
    destination = profile_a / "received-a.bin"
    destination.write_bytes(base64.b64decode(received["data_base64"], validate=True))
    assert _payload(destination.read_bytes())["sha256"] == received["sha256"]
    assert destination.read_bytes() == outgoing.read_bytes()
    return work


async def test_two_profiles_pair_restart_exchange_and_revoke_over_loopback_tls():
    # Keep the Unix socket paths below the macOS limit, including guarded TMPDIR.
    with tempfile.TemporaryDirectory(prefix="jnp-") as root:
        profile_a, profile_b = (Path(root).resolve() / name for name in ("a", "b"))
        async with AsyncExitStack() as stack:
            owner_a, identity_a = await _start_profile(stack, profile_a)
            owner_b, identity_b = await _start_profile(stack, profile_b)
            assert (await owner_a.call("service.local_status"))["profile_id"] != (
                await owner_b.call("service.local_status"))["profile_id"]
            with pytest.raises(RpcError):
                async with LocalRpcClient(profile_a, identity=identity_b) as foreign:
                    await foreign.call("nodes.list")
            assert identity_a.client_id != identity_b.client_id
            endpoint = (await _decide(owner_a, "gateway", "start", LOOPBACK))["endpoint"]
            other = (await _decide(owner_b, "gateway", "start", LOOPBACK))["endpoint"]
            assert endpoint["port"] != other["port"]
            assert endpoint["certificate_sha256"] != other["certificate_sha256"]

            node_key = profile_b / "synthetic-node.key"
            node_key.write_bytes(ClientIdentity.generate().private_key.private_bytes_raw())
            node_key.chmod(0o600)
            identity = ClientIdentity.load(node_key)
            assert identity.client_id not in {identity_a.client_id, identity_b.client_id}
            proposal = {"label": "Perfil B", "platform": "macos", "capabilities": CAPABILITIES}
            wrong = DeviceClient(_transport(endpoint, pin=other["certificate_sha256"]), identity)
            with pytest.raises(NodeGatewayError, match="gateway_identity_mismatch"):
                await wrong.request("pair", proposal)
            assert await owner_a.call("nodes.pairings") == {"pairings": []}

            device = DeviceClient(_transport(endpoint), identity)
            pending = await device.request("pair", proposal)
            assert (pending["status"], pending["node_id"]) == ("pending", identity.client_id)
            with pytest.raises(RpcError, match="node_not_paired"):
                await _announce(device)
            node = {"node_id": identity.client_id}
            assert (await _decide(owner_a, "nodes", "pair", node))["status"] == "paired"
            await _announce(device)
            assert await owner_a.call("nodes.sessions", node) == {"sessions": [SESSION]}
            assert await owner_b.call("nodes.list") == {"nodes": []}

            await _canvas_roundtrip(owner_a, device, identity.client_id)
            receipt = await _file_roundtrip(
                owner_a, device, identity.client_id, profile_a, profile_b,
            )
            with pytest.raises(RpcError, match="node_work_not_found"):
                await owner_b.call("nodes.work.get", {"work_id": receipt})

            assert await device.request("presence", {"capabilities": [], "status": "offline"}) == {
                "presence": "offline",
            }
            work = await _submit(
                owner_a, identity.client_id, "offline", "notification.show", NOTICE, action="queue",
            )
            assert (await _decide(owner_a, "gateway", "restart", {}))["endpoint"] == endpoint
            assert (await owner_a.call("nodes.describe", node))["presence"] == "offline"
            assert (await owner_a.call("nodes.work.get", {"work_id": work}))["status"] == "queued"
            device = DeviceClient(_transport(endpoint), ClientIdentity.load(node_key))
            assert (await device.request("pair", proposal))["status"] == "paired"
            await _announce(device)
            claim, _ = await _claim(device, work, "notification.show", NOTICE)
            await _finish(owner_a, device, claim, {"delivered": True})

            revoked = await _submit(owner_a, identity.client_id, "to-revoke", "notification.show",
                                    NOTICE, action="queue")
            assert (await _decide(owner_a, "nodes", "revoke", node))["status"] == "revoked"
            assert (await owner_a.call("nodes.describe", node))["presence"] == "revoked"
            stored = await owner_a.call("nodes.work.get", {"work_id": revoked})
            assert (stored["status"], stored["effect"], stored["result"]) == (
                "revoked", "none", None,
            )
            with pytest.raises(RpcError, match="node_not_paired"):
                await device.request("poll", {"limit": 1})
            assert not (await _decide(owner_a, "gateway", "stop", {}))["running"]
            assert (await owner_b.call("gateway.status"))["endpoint"] == other
