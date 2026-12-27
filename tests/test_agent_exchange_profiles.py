"""A-50 between independent services with synthetic inference and signed desktop clients."""

import asyncio
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from test_service_management import ManagementPeer, run, session

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.service import JarvisService


async def _serve(directory, public_key):
    service = JarvisService(directory, ManagementPeer(), bootstrap_public_key=public_key)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    try:
        await service.start()
        # The only writer belongs to the supervisor. EOF also covers its unexpected exit.
        loop.add_reader(sys.stdin.fileno(), stop.set)
        print(os.getpid(), flush=True)
        await asyncio.wait_for(stop.wait(), 60)
    finally:
        loop.remove_reader(sys.stdin.fileno())
        await service.aclose()


if __name__ == "__main__":
    asyncio.run(_serve(Path(sys.argv[1]), sys.argv[2]))


@asynccontextmanager
async def _profile(directory):
    identity = ClientIdentity.generate()
    script = Path(__file__).resolve()
    home = directory.with_name(directory.name + "-home")
    home.mkdir(mode=0o700)
    # Pass only a public pin. Never inherit the default synthetic desktop key.
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(script), str(directory), identity.public_key,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        env={
            "PATH": "/usr/bin:/bin", "HOME": str(home),
            "TMPDIR": str(home), "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": str(script.parents[1] / "src"),
        },
    )
    try:
        ready = await asyncio.wait_for(process.stdout.readline(), 15)
        assert ready == f"{process.pid}\n".encode() and process.pid != os.getpid()
        async with LocalRpcClient(
            directory, identity=identity, max_frame_bytes=1024 * 1024, timeout=10,
        ) as client:
            await client.call("product.initialize", {"temporary": False})
            yield client, await session(client), process.pid
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 8)
        except TimeoutError:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 2)
            except TimeoutError:
                process.kill()
                await asyncio.wait_for(process.wait(), 2)
        assert process.returncode == 0
        assert not (directory / "service.sock").exists()
        assert not (directory / "agents.sock").exists()


async def _decide(client, ref, status, action, *, allow=True, **arguments):
    card = await client.call("a2a.review", {
        **ref, "action": action, **arguments,
        "local_fingerprint": status["local"]["fingerprint"],
        "peer_fingerprint": status["peer"]["fingerprint"] if status["peer"] else None,
    })
    assert card["action"] == action and card["local"] == status["local"]
    if action == "pair":
        assert card["peer"]["code"] == arguments["code"]
    else:
        assert card["peer"] == status["peer"]
    for field in ("text", "parent_id", "run_id", "timeout_seconds"):
        if field in arguments:
            assert card[field] == arguments[field]
    result = await client.call("a2a.decide", {
        **ref, "review_id": card["review_id"], "review_digest": card["review_digest"],
        "allow": allow,
    })
    assert result["operation_id"] == card["review_id"]
    return result


async def _snapshot(client, ref):
    return await client.call("sessions.messages", ref), await client.call("tools.list")


async def test_two_signed_profiles_link_reply_once_and_enforce_receiver_revocation():
    with tempfile.TemporaryDirectory(prefix="j50-") as name:
        root = Path(name).resolve()
        async with _profile(root / "a") as (a, src, pid_a), _profile(root / "b") as (b, dst, pid_b):
            assert pid_a != pid_b and a.identity.client_id != b.identity.client_id
            turn = await run(a, src, "Turno de origen sintético")
            assert turn["status"] == "completed" and not turn["action_receipts"]
            before_a, before_b = await _snapshot(a, src), await _snapshot(b, dst)
            assert not before_b[0]["runs"] and not before_b[0]["messages"]
            origin, remote = await a.call("a2a.status", src), await b.call("a2a.status", dst)
            assert origin["run_id"] == turn["run_id"] and remote["run_id"] is None
            assert origin["local"]["agent_id"] == remote["local"]["agent_id"] == "jarvis"
            assert origin["local"]["fingerprint"] != remote["local"]["fingerprint"]
            assert origin["peer"] is remote["peer"] is None
            for client, ref, local, other in ((a, src, origin, remote), (b, dst, remote, origin)):
                link = await _decide(client, ref, local, "pair", code=other["local"]["code"])
                assert link["status"] == "paired"
                assert (await client.call("a2a.status", ref))["peer"] == other["local"]

            linked = await a.call("a2a.status", src)
            ask = {"text": "Pregunta A50", "run_id": turn["run_id"], "timeout_seconds": 60}
            denied = await _decide(a, src, linked, "ask", allow=False, **ask)
            assert denied["status"] == "denied" and denied["message_id"] is None
            assert not (await b.call("a2a.status", dst))["items"]
            sent = await _decide(a, src, linked, "ask", **ask)
            assert sent["status"] == "sent" and sent["message_id"] == sent["operation_id"]
            incoming = await b.call("a2a.status", dst)
            (item,) = incoming["items"]
            assert item["direction"] == "incoming" and item["status"] == "pending"
            assert item["id"] == sent["message_id"] and item["run_id"] == turn["run_id"]
            assert item["text"] == ask["text"] and item["reply"] is None
            assert 0 < item["remaining_seconds"] <= 60
            reply = await _decide(
                b, dst, incoming, "reply", parent_id=item["id"], text="Respuesta A50",
            )
            assert reply["status"] == "sent" and reply["message_id"] == item["id"]
            with pytest.raises(RpcError) as duplicate:
                await b.call("a2a.review", {
                    **dst, "action": "reply", "parent_id": item["id"], "text": "Otra respuesta",
                    "local_fingerprint": incoming["local"]["fingerprint"],
                    "peer_fingerprint": incoming["peer"]["fingerprint"],
                })
            assert duplicate.value.code == -32030
            for client, ref, direction in ((a, src, "outgoing"), (b, dst, "incoming")):
                (row,) = (await client.call("a2a.status", ref))["items"]
                assert row["direction"] == direction and row["status"] == "answered"
                assert row["id"] == sent["message_id"] and row["run_id"] == turn["run_id"]
                assert row["text"] == ask["text"] and row["reply"] == "Respuesta A50"

            revoked = await _decide(b, dst, await b.call("a2a.status", dst), "revoke")
            assert revoked["status"] == "revoked"
            ask["text"] = "Tras la revocación"
            failed = await _decide(a, src, await a.call("a2a.status", src), "ask", **ask)
            assert failed["status"] == "uncertain" and failed["message_id"] != sent["message_id"]
            closed = await b.call("a2a.status", dst)
            assert closed["peer"] is None and not closed["items"]
            assert closed["local"]["fingerprint"] != incoming["local"]["fingerprint"]
            assert await _snapshot(a, src) == before_a
            assert await _snapshot(b, dst) == before_b
    assert not root.exists()
