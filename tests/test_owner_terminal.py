"""Signed host admission and exact controls for a disposable, confined Mac PTY."""

import asyncio
import json
import sys
from uuid import uuid4

import pytest
from test_product_service import decide, new_session, pending_approval, settle
from test_product_service import product_connection as product_connection

from jarvis_core.processes import TERMINAL_FRESH_APPROVALS, TERMINAL_MODEL_TOOLS
from jarvis_core.protocol import RpcError
from jarvis_core.state import SessionRef


async def control(client, ref, tool, arguments):
    request_id = uuid4().hex
    started = await client.call("processes.terminal.control", {
        **ref, "tool": tool, "arguments": arguments, "request_id": request_id,
    })
    assert started["run_id"] == request_id
    item = await pending_approval(client, ref, request_id)
    assert item["tool_name"] == tool and item["arguments"] == arguments
    assert await decide(client, ref, item) == {"accepted": True}
    return await settle(client, ref, request_id)


async def test_terminal_open_never_exposes_a_host_execution_tool_to_the_model(product_connection):
    _, client, peer, *_ = product_connection
    names = set()
    original_chat = peer.chat

    async def capture(message, **options):
        names.update(spec["name"] for spec in options["tool_specs"])
        return await original_chat(message, **options)

    peer.chat = capture
    ref = await new_session(client)
    run_id = (await client.call("runs.start", {**ref, "message": "Catálogo sintético"}))["run_id"]
    assert (await settle(client, ref, run_id))["status"] == "completed"
    assert "terminal_open" not in names
    if sys.platform == "darwin":
        assert TERMINAL_MODEL_TOOLS <= names
    else:
        assert not TERMINAL_MODEL_TOOLS.intersection(names)
    assert TERMINAL_FRESH_APPROVALS == {
        "terminal_open", "terminal_input", "terminal_resize", "terminal_close",
    }


@pytest.mark.skipif(sys.platform != "darwin", reason="The owner PTY requires macOS Seatbelt")
async def test_native_terminal_uses_two_scoped_runs_and_private_output(product_connection):
    service, client, peer, _, identity, _ = product_connection
    await client.call("product.initialize", {})
    ref = await new_session(client)
    other = await new_session(client)
    request_id = uuid4().hex
    opened = await client.call("processes.terminal.open", {
        **ref, "argv": ["/bin/cat"], "request_id": request_id,
    })
    assert opened["run_id"] == request_id
    approval = await pending_approval(client, ref, request_id)
    assert approval["tool_name"] == "terminal_open"
    assert approval["arguments"]["argv"] == ["/bin/cat"] and approval["arguments"]["pty"] is True
    assert (await client.call("processes.list", ref))["processes"] == []
    with pytest.raises(RpcError, match="exige una aprobación nueva"):
        await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
            "digest": approval["digest"], "allow": True, "remember": "always"})
    assert await decide(client, ref, approval) == {"accepted": True}
    assert (await settle(client, ref, request_id))["status"] == "completed"
    [process] = (await client.call("processes.list", ref))["processes"]
    process_id = process["process_id"]
    assert process["running"] and process["terminal"]["operator_opened"]
    assert (await client.call("processes.list", other))["processes"] == []
    with pytest.raises(RpcError):
        await client.call("processes.poll", {**other, "process_id": process_id})

    marker = "JARVIS TERMINAL SINTETICA"
    sent = await control(client, ref, "terminal_input", {"process_id": process_id,
                                                          "text": marker + "\n"})
    assert sent["status"] == "completed" and sent["action_receipts"][0]["succeeded"]
    assert marker not in json.dumps(sent["action_receipts"])
    resized = await control(client, ref, "terminal_resize", {"process_id": process_id,
                                                            "rows": 28, "cols": 90})
    assert resized["action_receipts"][0]["succeeded"]
    async with asyncio.timeout(4):
        while True:
            current = await client.call("processes.poll", {**ref, "process_id": process_id})
            if marker in current["process"]["output"]:
                break
            await asyncio.sleep(0.01)
    assert current["process"]["terminal"]["rows"] == 28

    original_chat = peer.chat
    seen = {}

    async def read_terminal(message, **options):
        call = options["on_tool_call"]
        seen["listed"] = await call("terminal_list", {})
        seen["hidden"] = await call("process_poll", {"process_id": process_id})
        seen["read"] = await call("terminal_read", {"process_id": process_id})
        return await original_chat(message, **options)

    peer.chat = read_terminal
    run_id = (await client.call("runs.start", {**ref, "message": "Lee la terminal"}))["run_id"]
    run = await settle(client, ref, run_id)
    assert run["status"] == "completed"
    assert process_id in str(seen["listed"]) and seen["hidden"]["success"] is False
    assert seen["read"]["success"]
    receipt, metadata, transient = seen["read"]["contentItems"]
    assert marker not in receipt["text"] and marker not in metadata["text"]
    assert transient["text"].startswith("Salida del programa de esta terminal.")
    assert marker in json.loads(transient["text"].split(":\n", 1)[1])["output"]
    assert marker not in json.dumps(run["action_receipts"])

    await client.call("approvals.revoke", ref)
    assert (await client.call("processes.list", ref))["processes"] == []
    workspace = service.bind_product_workspace(identity.client_id, SessionRef(**ref))
    async with asyncio.timeout(4):
        while workspace.processes.has_running:
            await asyncio.sleep(0.01)
