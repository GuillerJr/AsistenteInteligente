"""Two real children, one signed client, one disposable profile. No account access."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest
from test_product_service import decide, initialize, interact, new_session, pending_approval, settle
from test_service_crash_recovery import ready

from jarvis_core.protocol import RpcError

_PREDECESSOR = r"""
import asyncio, json, signal, sys
from pathlib import Path
from jarvis_core.service import JarvisService

class Peer:
    async def account_status(self):
        return {"connected": True, "mode": "chatgpt"}

    async def chat(self, message, *, on_tool_call, on_thread, **unused):
        on_thread("synthetic-restart")
        value = await on_tool_call("gateway_config", {
            "action": "config.get", "path": "maintenance.service_restart_generation"})
        generation = json.loads(value["contentItems"][1]["text"].split(":\n", 1)[1])["value"]
        await on_tool_call("gateway", {
            "action": "restart_service", "expected_generation": generation})
        return {"thread_id": "synthetic-restart", "answer": "Solicitud de prueba"}

    async def aclose(self):
        pass

async def main():
    done = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, done.set)
    service = JarvisService(Path(sys.argv[1]), Peer())
    try:
        await service.start()
        await done.wait()
    finally:
        await service.aclose()
asyncio.run(main())
"""


async def test_approved_handoff_to_exact_profile_changes_child_without_replaying():
    with tempfile.TemporaryDirectory(prefix="jrs-") as root:
        path = Path(root).resolve() / "p"
        environment = {
            "PATH": "/usr/bin:/bin",
            "HOME": root,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY": os.environ["JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY"],
        }
        children, clients = [], []

        async def start(*arguments):
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-B", *arguments, env=environment,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            children.append(child)
            client = await ready(path, child)
            clients.append(client)
            return child, client

        try:
            first, client = await start("-c", _PREDECESSOR, str(path))
            root_id = path.stat()
            await initialize(client)
            ref = await new_session(client)
            await interact(client, ref, "notifications.configure", {
                "revision": 0, "enabled": True, "silenced": False,
            })
            run = (await client.call("runs.start", {**ref, "message": "Reinicio de prueba"}))[
                "run_id"
            ]
            card = await pending_approval(client, ref, run)
            assert card["tool_name"] == "gateway"
            assert card["arguments"]["action"] == "restart_service"
            assert await decide(client, ref, card) == {"accepted": True}
            result = await settle(client, ref, run)
            assert result["status"] == "completed"
            method = "gateway.service_restart."
            params = {"session_id": ref["session_id"]}
            async with asyncio.timeout(3):
                while not (ticket := (await client.call(method + "status", params))["request"]):
                    await asyncio.sleep(0.01)
            assert ticket["pid"] == first.pid and ticket["run_id"] == run
            snapshot = await client.call("product.snapshot", {**ref, "run_id": run})
            assert not any(r["kind"] == "notification" for r in snapshot["interactions"])
            assert await client.call(method + "claim", ticket) == {
                "request": ticket, "draining": True,
            }
            # Only the test supervisor can stop its own subprocess.
            first.terminate()
            await client.aclose()
            assert await asyncio.wait_for(first.wait(), 8) == 0
            assert not (path / "service.sock").exists()
            second, restored = await start(
                "-m", "jarvis_core.service", "--state", str(path), "--codex", "/bin/false",
                "--expected-profile-device", str(root_id.st_dev),
                "--expected-profile-inode", str(root_id.st_ino),
            )
            identity = await restored.call(method + "identity")
            assert identity["pid"] == second.pid != first.pid
            assert identity["profile_id"] != ticket["profile_id"]
            assert os.path.samestat(root_id, path.stat())
            assert await restored.call(method + "status", params) == {"request": None}
            with pytest.raises(RpcError):
                await restored.call(method + "claim", ticket)
            assert (await restored.call("runs.list", ref))["next_offset"] == 1
            after = (await restored.call("runs.get", {**ref, "run_id": run}))["run"]
            assert result["action_receipts"] == after["action_receipts"]
            ack = json.loads(after["action_receipts"][-1]["output"])
            assert ack["request_id"] == ticket["request_id"] and not ack["restarted"]
            await restored.aclose()
            second.terminate()
            assert await asyncio.wait_for(second.wait(), 8) == 0
        finally:
            for client in clients:
                await client.aclose()
            for child in children:
                if child.returncode is None:
                    child.terminate()
                    await asyncio.wait_for(child.wait(), 8)
