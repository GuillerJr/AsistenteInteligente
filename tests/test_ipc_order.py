"""A-02 on the private service socket. Only inference and owner decisions are synthetic."""

import asyncio
import base64
import json
from uuid import uuid4

import pytest
from test_service_management import management as management
from test_service_management import pending, run, session, settled, synthetic_decision

from jarvis_core.product_client import ClientSession, ProductClient, ProductClientError
from jarvis_core.protocol import IncompatibleServiceError, LocalRpcClient, RpcError
from jarvis_core.state import SessionRef


async def test_catalog_request_pages_and_one_real_workspace_effect(management):
    service, owner, peer, _ = management
    await owner.call("product.initialize")
    tools = (await owner.call("tools.list"))["tools"]
    write, = [row for row in tools if row["name"] == "workspace_write"]
    assert write["requires_confirmation"] and write["input_schema"]["type"] == "object"
    ref, other = await session(owner), await session(owner)
    scope, key = ClientSession(**ref), uuid4().hex
    path = service._workspace_path / "orden.txt"
    peer.plans["escribe"] = [("workspace_write", {"path": path.name, "text": "A02"})]
    params = {**ref, "request_id": key, "message": "escribe"}
    first = await owner.call("runs.start", params)
    operation = await pending(owner, ref, key)
    assert first["run_id"] == operation["run_id"] == key
    assert not path.exists()

    # Another connection starts a fresh transport counter, not a fresh turn.
    async with LocalRpcClient(
        service.directory, identity=owner.identity, max_frame_bytes=262144
    ) as reader:
        duplicate = await reader.call("runs.start", params)
        assert duplicate == {"run_id": key, "status": "waiting_approval"}
        assert await pending(reader, ref, key) == operation
        with pytest.raises(RpcError) as rejected:
            await reader.call("runs.start", {**params, "message": "otra"})
        assert rejected.value.code == -32012
        foreign = await run(owner, other, "otro chat")
        assert foreign["status"] == "completed"
        with pytest.raises(RpcError):
            await reader.call("events.poll", {**other, "run_id": key})

        # Keep the real run open at its approval boundary and populate the
        # persisted stream beyond two pages, including two large JSON records.
        for i in range(106):
            service.store.append_event(SessionRef(**ref), key, "qa.progress", {
                "index": i, "data": "á" * 24000 if i in (4, 5) else ""})
        assert (await synthetic_decision(owner, ref, operation))["accepted"]
        client = ProductClient(reader.call)
        received = []

        async def update(item):
            if "sequence" in item:
                received.append(item)

        receipt = await client.wait_run(scope, key, on_update=update, deadline=10)
        assert receipt["run_id"] == key and receipt["status"] == "completed"
        effect, = receipt["action_receipts"]
        assert effect["tool_name"] == "workspace_write" and effect["verified"]
        assert path.read_bytes() == b"A02"
        info = path.stat()
        assert (await reader.call("runs.start", params)) == {"run_id": key, "status": "completed"}
        assert [message for message, _ in peer.calls].count("escribe") == 1
        current = path.stat()
        assert len(peer.replies) == 1
        assert (current.st_ino, current.st_mtime_ns) == (info.st_ino, info.st_mtime_ns)
        assert [e["sequence"] for e in received] == list(range(1, len(received) + 1))
        assert all(e["run_id"] == key for e in received)
        assert received[0]["kind"] == "run_queued" and received[-1]["kind"] == "run_settled"
        assert sum(e["kind"] == "qa.progress" for e in received) == 106
        persisted = service.store.list_events(SessionRef(**ref), key, limit=500)
        assert [(e["sequence"], e["kind"]) for e in received] == [
            (event.sequence, event.kind) for event in persisted]
        first_page = await client.events(scope, key)
        assert first_page["has_more"] and 0 < first_page["after"] < 50
        after = first_page["after"]
        assert (await client.events(scope, key, after=after))["events"][0] == received[after]
        assert await client.events(scope, key, after=len(received)) == {
            "events": [], "after": len(received), "has_more": False}


async def test_an_oversized_event_is_never_skipped_or_returned_as_a_partial_page(management):
    service, owner, peer, _ = management
    ref = await session(owner)
    peer.plans["pausa"] = [("workspace_write", {"path": "nunca.txt", "text": "NO"})]
    key = (await owner.call("runs.start", {**ref, "message": "pausa"}))["run_id"]
    ticket = await pending(owner, ref, key)
    # DEL is one byte in storage but six bytes when escaped on the wire.
    record = service.store.append_event(
        SessionRef(**ref), key, "qa.large", {"data": "\x7f" * 45000}
    )
    service.store.append_event(SessionRef(**ref), key, "qa.next", {})
    page = await owner.call("events.poll", {**ref, "run_id": key})
    assert page["has_more"] and page["events"][-1]["sequence"] == record.sequence - 1
    with pytest.raises(RpcError) as error:
        await owner.call("events.poll", {**ref, "run_id": key, "after": record.sequence - 1})
    assert error.value.code == -32004 and "excede" in str(error.value)
    assert (await synthetic_decision(owner, ref, ticket, allow=False))["accepted"]
    await settled(owner, ref, key)
    assert not (service._workspace_path / "nunca.txt").exists()


async def test_signed_rejections_are_bounded_and_leave_no_turn(management):
    service, owner, peer, _ = management
    ref = await session(owner)
    sentinel = "PRIVATE_A02_DO_NOT_ECHO"
    for method, params, expected in (
        ("missing.operation", {"body": sentinel}, -32601),
        ("health", {"bad": sentinel}, -32602),
        ("tools.list", {"extra": sentinel}, -32602),
        ("events.poll", {**ref, "run_id": uuid4().hex, "after": True}, -32602),
        ("events.poll", {**ref, "run_id": uuid4().hex, "after": -1}, -32602),
        ("events.poll", {**ref, "run_id": []}, -32602),
        *(("runs.start", {**ref, "request_id": value, "message": sentinel}, -32602)
          for value in (None, False, 0, "", [], {}, sentinel)),
    ):
        with pytest.raises(RpcError) as failure:
            await owner.call(method, params)
        assert failure.value.code == expected
        assert sentinel not in str(failure.value) and 1 <= len(str(failure.value)) <= 128
    assert not peer.calls and not service.store.list_runs(SessionRef(**ref))
    assert (await owner.call("health"))["version"] == 1


@pytest.mark.parametrize("failure", ["timeout", "internal", "encoding", "eof", "overrun"])
async def test_lost_reply_after_signed_start_keeps_one_effect_and_one_id(
    management, monkeypatch, failure
):
    service, owner, peer, _ = management
    ref = await session(owner)
    key, scope = uuid4().hex, ClientSession(**ref)
    path = service._workspace_path / "acuse.txt"
    peer.plans["escribe"] = [("workspace_write", {"path": path.name, "text": "A02"})]
    original = service.server._handlers["runs.start"]
    dispatches = []
    dropped = []
    start_reply = {}

    async def lose_reply(params):
        accepted = await original(params)
        dispatches.append(accepted["run_id"])
        if failure == "timeout":
            raise TimeoutError
        if failure == "internal":
            raise RuntimeError("PRIVATE_A02")
        if failure == "encoding":
            return object()  # The handler succeeded, but _send cannot encode this result.
        if failure == "overrun":
            return {**accepted, "private": "x" * 8192}
        start_reply.update(accepted)
        return start_reply

    monkeypatch.setitem(service.server._handlers, "runs.start", lose_reply)
    if failure == "eof":
        send = service.server._send

        async def truncate(writer, response):
            # events.poll echoes the same run ID on the recovery connection.
            # Drop exactly the result object returned by the start handler.
            if response.get("result") is start_reply:
                dropped.append(response["id"])
                writer.write(b'{"jsonrpc":"2.0","result":"PRIVATE_A02')
                await writer.drain()
                writer.close()
                return
            await send(writer, response)

        monkeypatch.setattr(service.server, "_send", truncate)

    async with LocalRpcClient(
        service.directory, identity=owner.identity, max_frame_bytes=4096
    ) as sender:
        attempts = []

        async def request(method, params):
            attempts.append(method)
            return await sender.call(method, params)

        client = ProductClient(request)
        for _ in range(2):
            with pytest.raises(ProductClientError, match="mutation_unconfirmed") as captured:
                await client.start_prompt(scope, "escribe", request_id=key)
            receipt = captured.value.receipt()
            assert receipt["outcome"] == "unknown" and not receipt["permits_replay"]
            assert receipt["request_id"] == key and "PRIVATE_A02" not in str(receipt)
            assert "Revísalo en Jarvis" in receipt["message"]
        assert attempts == ["runs.start"] and dispatches == [key]

    # Recover using the original ID on a separate signed connection.
    ticket = await pending(owner, ref, key)
    assert not path.exists()
    assert (await synthetic_decision(owner, ref, ticket))["accepted"]
    events = []

    async def collect(event):
        if "sequence" in event:
            events.append(event)

    result = await ProductClient(owner.call).wait_run(scope, key, deadline=10, on_update=collect)
    assert result["run_id"] == key and result["status"] == "completed"
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    assert all(e["run_id"] == key for e in events)
    assert events[0]["kind"] == "run_queued" and events[-1]["kind"] == "run_settled"
    assert len(dropped) == (1 if failure == "eof" else 0)
    effect, = result["action_receipts"]
    assert effect["verified"] and path.read_bytes() == b"A02"
    assert len(peer.calls) == len(peer.replies) == 1


async def test_local_size_rejection_precedes_dispatch_and_preserves_signed_counter(management):
    service, owner, peer, _ = management
    ref = await session(owner)
    key, scope = uuid4().hex, ClientSession(**ref)
    async with LocalRpcClient(
        service.directory, identity=owner.identity, max_frame_bytes=4096
    ) as sender:
        client = ProductClient(sender.call)
        with pytest.raises(ProductClientError, match="rpc_rejected") as rejected:
            await client.start_prompt(scope, "x" * 3000, request_id=key)
        receipt = rejected.value.receipt()
        assert receipt["rpc_code"] == -32004 and receipt["outcome"] == "rejected"
        assert not service.store.list_runs(SessionRef(**ref)) and not peer.calls
        assert (await sender.call("health"))["version"] == 1


async def test_real_wire_version_inner_id_and_bad_arguments_never_dispatch(management):
    service, owner, peer, _ = management
    ref = await session(owner)
    key = uuid4().hex
    # Read only the test profile's synthetic discovery token. No account state.
    token = service.server.token_path.read_text()
    reader, writer = await asyncio.open_unix_connection(service.server.socket_path)

    async def send(request):
        writer.write(json.dumps({"auth": token, **request}).encode() + b"\n")
        await writer.drain()
        frame = await asyncio.wait_for(reader.readline(), 3)
        assert len(frame) < 1024
        value = json.loads(frame)
        assert value["jsonrpc"] == "2.0" and value["id"] == request["id"]
        return value

    try:
        hello = {"jsonrpc": "2.0", "id": "handshake", "method": "client.challenge",
                 "params": {"client_id": owner.identity.client_id}}
        rejected = await send({**hello, "jsonrpc": "1.0"})
        assert rejected["error"]["code"] == -32600 and "versión" in rejected["error"]["message"]
        challenge = (await send(hello))["result"]

        async def signed(sequence, **changes):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "runs.start",
                               "params": {**ref, "request_id": key, "message": "NO EJECUTAR"},
                               **changes}).encode()
            return await send({
                "jsonrpc": "2.0", "id": 1, "method": "client.request",
                "params": {"body": base64.b64encode(body).decode(), "sequence": sequence,
                           "signature": owner.identity.sign(challenge, sequence, body)}})

        for invalid in (True, 1.0, "1"):
            assert (await signed(1, id=invalid))["error"]["code"] == -32001
        invalid_version = await signed(1, jsonrpc="1.0")
        assert invalid_version["error"] == {
            "code": -32600, "message": "La versión de JSON-RPC no es compatible."}
        assert (await signed(1))["error"]["code"] == -32001
        assert (await signed(2, params=["NO EJECUTAR"]))["error"]["code"] == -32602
        assert (await signed(3, method="unknown"))["error"]["code"] == -32601
        assert (await signed(4, method="health", params={}))["result"]["version"] == 1
        assert not peer.calls and not service.store.list_runs(SessionRef(**ref))
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize("change", [{"service": "otro"}, {"protocol": "otro"},
                                    {"version": 2}, {"version": True}])
async def test_signed_client_closes_on_incompatible_handshake(management, monkeypatch, change):
    service, owner, peer, _ = management
    original = service.server._dispatch

    async def incompatible(frame):
        response = await original(frame)
        if "protocol" in response.get("result", {}):
            response["result"].update(change)
        return response

    monkeypatch.setattr(service.server, "_dispatch", incompatible)
    client = LocalRpcClient(service.directory, identity=owner.identity)
    with pytest.raises(IncompatibleServiceError, match="versión"):
        await client.connect()
    with pytest.raises(RuntimeError, match="conectado"):
        await client.call("tools.list")
    assert not peer.calls
