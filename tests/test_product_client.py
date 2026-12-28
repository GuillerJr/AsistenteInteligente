"""All transport, prompt, identity and text-UI evidence here is synthetic."""

import asyncio
import json
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.product_client import (
    ClientSession,
    ProductClient,
    ProductClientError,
    ProductClientLimits,
    bounded_json,
    create_identity,
    decode_json,
    execute_cli,
    parser,
    run_tui,
)
from jarvis_core.runtime import ApprovalRequest
from jarvis_core.tools import canonical_arguments, operation_digest

SESSION = "a" * 32
RUN = "b" * 32
WORKSPACE = "c" * 32


class Writer:
    def __init__(self):
        self.frames = []

    def write(self, data):
        self.frames.append(data)

    async def drain(self):
        pass


class Wire:
    def __init__(self):
        self.calls = []
        self.cancelled = False
        self.pending_after_cancel = 1
        self.now = 0

    async def sleep(self, amount):
        self.now += amount

    async def request(self, method, params):
        self.calls.append((method, params))
        if method == "service.local_status":
            return {"profile_id": "synthetic", "generation": 1}
        if method == "product.initialize":
            return {"workspaces": [{"workspace_id": WORKSPACE, "path": "/fixture/project"}]}
        if method == "sessions.create":
            return {"session": {"session_id": SESSION, "temporary": params["temporary"]}}
        if method == "runs.start":
            return {"run_id": params["request_id"], "status": "queued"}
        if method == "events.poll":
            return {k: params[k] for k in ("session_id", "run_id", "temporary")} | {
                "events": [], "has_more": False}
        if method == "runs.cancel":
            self.cancelled = True
            return {"run_id": RUN, "accepted": True}
        if method == "runs.get":
            if self.cancelled and self.pending_after_cancel:
                self.pending_after_cancel -= 1
                return {"run": {"run_id": RUN, "status": "cleaning", "outcome": "pending"}}
            return {"run": {"run_id": RUN, "status": "cancelled" if self.cancelled else "completed",
                            "outcome": "unknown" if self.cancelled else "known",
                            "answer": None if self.cancelled else "Respuesta sintética"}}
        if method == "sessions.messages":
            return {"messages": [], "has_more": False}
        raise AssertionError(method)

    def client(self, **limits):
        return ProductClient(self.request, clock=lambda: self.now, sleep=self.sleep,
                             limits=replace(ProductClientLimits(), **limits))


def test_identity_creation_is_new_private_and_never_auto_admits(tmp_path):
    directory = tmp_path / "identity"
    public = create_identity(directory)
    assert len(public) == 64
    assert public == ClientIdentity.load(directory / "identity.key").public_key
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "identity.key").stat().st_mode) == 0o600
    assert list(directory.iterdir()) == [directory / "identity.key"]
    with pytest.raises(ProductClientError, match="identity_creation_failed"):
        create_identity(directory)


async def test_connect_uses_only_explicit_identity_no_fallback(tmp_path, monkeypatch):
    directory = tmp_path / "selected"
    create_identity(directory)
    key_path = directory / "identity.key"
    observed = []

    class Transport:
        def __init__(self, state, *, identity, timeout, max_frame_bytes):
            observed.append((state, identity.public_key, timeout, max_frame_bytes))

        async def connect(self):
            return self

        async def call(self, method, params):
            return {"synthetic": True}

        async def aclose(self):
            pass

    def forbidden(*_args, **_kwargs):
        raise AssertionError("implicit identity fallback")

    monkeypatch.setattr("jarvis_core.product_client.LocalRpcClient", Transport)
    monkeypatch.setattr(ClientIdentity, "for_profile", forbidden)
    client = await ProductClient.connect(Path("/fixture/profile"), key_path)
    assert observed[0][0] == Path("/fixture/profile")
    assert observed[0][1] == ClientIdentity.load(key_path).public_key
    await client.close()
    with pytest.raises(ProductClientError, match="explicit_paths_required"):
        await ProductClient.connect(Path("relative"), key_path)


@pytest.mark.parametrize("failure", ["eof", "overrun"])
async def test_handshake_and_read_failures_expose_no_partial_frame(tmp_path, monkeypatch, failure):
    directory = tmp_path / "selected"
    create_identity(directory)

    async def interrupted(*_args):
        if failure == "eof":
            raise asyncio.IncompleteReadError(b"PRIVATE_A02", None)
        raise asyncio.LimitOverrunError("PRIVATE_A02", 100)

    monkeypatch.setattr("jarvis_core.product_client.LocalRpcClient.connect", interrupted)
    with pytest.raises(ProductClientError, match="connection_unavailable") as connect:
        await ProductClient.connect(tmp_path, directory / "identity.key")
    with pytest.raises(ProductClientError, match="read_unavailable") as read:
        await ProductClient(interrupted).status()
    for error in (connect.value, read.value):
        assert not error.unknown and "PRIVATE_A02" not in str(error.receipt())


async def test_prompt_preserves_exact_text_scope_and_request_identity_without_retry():
    wire = Wire()
    client = wire.client()
    message = "  texto\n`$(no_ejecutar)` \x1b[31m  "
    started = await client.start_prompt(ClientSession(SESSION, True), message, request_id=RUN)
    assert started["run_id"] == RUN
    assert wire.calls == [("runs.start", {"session_id": SESSION, "temporary": True,
                                         "message": message, "request_id": RUN})]


async def test_lost_mutation_ack_is_unknown_and_exact_request_is_not_resent():
    calls = []

    async def request(method, params):
        calls.append((method, params))
        raise ConnectionResetError("SYNTHETIC_PRIVATE_INPUT_MUST_NOT_LEAK")

    client = ProductClient(request)
    for _ in range(2):
        with pytest.raises(ProductClientError, match="mutation_unconfirmed") as captured:
            await client.start_prompt(ClientSession(SESSION), "synthetic prompt", request_id=RUN)
        assert "SYNTHETIC_PRIVATE_INPUT_MUST_NOT_LEAK" not in str(captured.value)
        assert captured.value.receipt()["outcome"] == "unknown"
    assert len(calls) == 1


async def test_cancel_ack_is_not_success_and_waits_for_real_terminal_receipt():
    wire = Wire()
    receipt = await wire.client().cancel_run(ClientSession(SESSION), RUN)
    assert receipt["cancel_accepted"] is True and receipt["settled"] is True
    assert receipt["cancellation_confirmed"] is False and receipt["effects_known"] is False
    assert receipt["outcome"] == "unknown"
    assert [name for name, _ in wire.calls].count("runs.get") == 2
    assert [name for name, _ in wire.calls].count("runs.cancel") == 1


async def test_cleanup_deadline_preserves_uncertainty_instead_of_succeeding():
    wire = Wire()
    wire.pending_after_cancel = 10000
    with pytest.raises(ProductClientError, match="run_deadline") as captured:
        await wire.client(cleanup_deadline=0.2).cancel_run(ClientSession(SESSION), RUN)
    assert captured.value.unknown is True
    assert [name for name, _ in wire.calls].count("runs.cancel") == 1


def test_frames_reject_duplicates_nonfinite_depth_and_escape_terminal_controls():
    for data in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e999}']:
        with pytest.raises(ProductClientError):
            decode_json(data)
    with pytest.raises(ProductClientError, match="frame_limit"):
        decode_json(b" " * 1024, maximum=128)
    value = None
    for _ in range(25):
        value = [value]
    with pytest.raises(ProductClientError, match="frame_limit"):
        bounded_json(value)
    output = bounded_json({"answer": "\x1b]52;c;YQ==\x07\u202e"})
    assert b"\x1b" not in output and b"\x07" not in output
    assert json.loads(output)["answer"].startswith("\x1b")


async def test_history_must_match_exact_scope_and_complete_load_cannot_truncate():
    async def request(_method, params):
        return {"messages": [{"session_id": SESSION, "sequence": params["after"] + 1,
                              "role": "user", "text": "Sintético"}], "has_more": True}

    client = ProductClient(request, limits=replace(ProductClientLimits(), max_pages=1))
    with pytest.raises(ProductClientError, match="history_limit"):
        await client.messages(ClientSession(SESSION), complete=True)
    with pytest.raises(ProductClientError, match="response_invalid"):
        await client.messages(ClientSession("f" * 32))


async def test_tui_is_finite_explicit_and_never_executes_or_echoes_unknown_commands():
    wire, writer = Wire(), Writer()
    reader = asyncio.StreamReader()
    reader.feed_data(b"status\nnew Chat de prueba\nprompt $(touch marker)\nrm -rf privado\nquit\n")
    reader.feed_eof()
    await run_tui(wire.client(), reader, writer)
    start = next(params for method, params in wire.calls if method == "runs.start")
    assert start["message"] == "$(touch marker)"
    frames = [json.loads(row) for row in writer.frames]
    assert frames[-1]["error"] == "client_command_unavailable"
    assert all("rm -rf privado" not in row.decode() for row in writer.frames)
    assert not any(name in {"approvals.decide", "process.spawn"} for name, _ in wire.calls)


async def test_cli_prompt_requires_explicit_selected_session_and_does_not_rewrite_message():
    wire = Wire()
    args = parser().parse_args(["--temporary", "prompt", "--session-id", SESSION,
        "--message", "  texto exacto  ", "--request-id", RUN, "--no-wait"])
    result = await execute_cli(wire.client(), args)
    assert result["run_id"] == RUN
    assert wire.calls[0][1]["message"] == "  texto exacto  "
    assert wire.calls[0][1]["temporary"] is True


async def test_client_exposes_no_approval_mutation_route():
    wire = Wire()
    with pytest.raises(ProductClientError, match="method_unavailable"):
        await wire.client()._call("approvals.decide", {"allow": True})
    assert wire.calls == []


@pytest.mark.parametrize("changed", ["session_id", "run_id", "digest"])
async def test_approval_review_rejects_foreign_scope_or_invalid_digest(changed):
    row = {"approval_id": "d" * 32, "session_id": SESSION, "run_id": RUN,
           "tool_name": "synthetic_action", "digest": "e" * 64,
           "arguments": {"text": "SYNTHETIC_PRIVATE_ARGUMENT"}}
    row[changed] = "f" * 32 if changed != "digest" else "invalid-digest"
    calls = []

    async def request(method, params):
        calls.append((method, params))
        return {"approvals": [row]}

    with pytest.raises(ProductClientError, match="response_invalid") as captured:
        await ProductClient(request).approvals(ClientSession(SESSION), RUN)
    assert "SYNTHETIC_PRIVATE_ARGUMENT" not in str(captured.value)
    assert calls == [("approvals.list", {"session_id": SESSION, "temporary": False,
                                         "run_id": RUN})]


@pytest.mark.parametrize("changed", [
    "operation_id", "tool_name", "arguments", "arguments_json", "both_arguments",
    "digest", "duplicate_approval", "duplicate_operation",
])
async def test_client_binds_each_review_to_one_exact_operation_and_argument_snapshot(changed):
    args = {"path": "prueba.txt", "text": "SYNTHETIC_PRIVATE_ARGUMENT"}
    op = ApprovalRequest(RUN, SESSION, "f" * 32, "workspace_write", canonical_arguments(args), "")
    review = {"approval_id": "d" * 32, "session_id": SESSION, "run_id": RUN,
              "operation_id": op.operation_id, "tool_name": op.tool_name, "arguments": args,
              "arguments_json": op.arguments_json, "digest": operation_digest(op)}
    rows = [review]

    async def request(method, params):
        assert method == "approvals.list"
        return {"approvals": rows}

    client = ProductClient(request)
    scope = ClientSession(SESSION)
    [public] = (await client.approvals(scope, RUN))["approvals"]
    assert public["operation_id"] == op.operation_id and public["review_in_app"] is True
    assert "arguments" not in public and "arguments_json" not in public
    if changed in ("duplicate_approval", "duplicate_operation"):
        other = replace(op, operation_id="e" * 32) if changed == "duplicate_approval" else op
        rows.append({**review, "operation_id": other.operation_id,
                     "digest": operation_digest(other),
                     "approval_id": "e" * 32 if changed == "duplicate_operation" else "d" * 32})
    elif changed in ("arguments", "arguments_json", "both_arguments"):
        altered = {**args, "path": "otro.txt"}
        if changed != "arguments_json":
            review["arguments"] = altered
        if changed != "arguments":
            review["arguments_json"] = canonical_arguments(altered)
    else:
        review[changed] = {"operation_id": "e" * 32, "tool_name": "workspace_edit",
                           "digest": "e" * 64}[changed]
    with pytest.raises(ProductClientError, match="response_invalid") as captured:
        await client.approvals(scope, RUN)
    assert "SYNTHETIC_PRIVATE_ARGUMENT" not in str(captured.value)


@pytest.mark.parametrize("status, allowed", [
    ("queued", {"pending"}), ("running", {"pending"}), ("waiting_approval", {"pending"}),
    ("cancelling", {"pending"}), ("cleaning", {"pending"}), ("completed", {"known"}),
    ("failed", {"known", "unknown"}), ("cancelled", {"known", "unknown"}),
    ("interrupted", {"unknown"}),
])
async def test_run_outcome_must_agree_with_status_before_polling_events(status, allowed):
    scope = ClientSession(SESSION)
    calls = []

    async def wire(method, params):
        calls.append(method)
        assert method == "runs.get" and params["run_id"] == RUN
        return {"run": {"run_id": RUN, "status": status, "outcome": outcome}}

    client = ProductClient(wire)
    for outcome in ("pending", "known", "unknown"):
        calls.clear()
        if outcome in allowed:
            assert (await client.get_run(scope, RUN))["outcome"] == outcome
        else:
            with pytest.raises(ProductClientError, match="response_invalid") as rejected:
                await client.wait_run(scope, RUN)
            receipt = rejected.value.receipt()
            assert receipt["request_id"] == RUN and receipt["outcome"] == "unknown"
            assert not receipt["permits_replay"]
        assert calls == ["runs.get"]


async def test_terminal_observation_drains_last_delta_and_all_pages_before_return():
    scope = ClientSession(SESSION)
    settled, polls, updates = False, [], []

    async def wire(method, params):
        nonlocal settled
        assert params["run_id"] == RUN
        if method == "runs.get":
            # The final transaction becomes visible on this read. A client
            # polling events first would have seen an empty page and stopped.
            settled = True
            return {"run": {"run_id": RUN, "status": "completed",
                            "outcome": "known", "answer": "último"}}
        assert method == "events.poll"
        polls.append(params["after"])
        page = {**scope.params, "run_id": RUN, "events": [], "has_more": False}
        if not settled:
            return page
        if params["after"] == 0:
            return {**page, "events": [
                {"sequence": 1, "kind": "answer.delta", "payload": {"text": "último"}}
            ], "has_more": True}
        return {**page, "events": [{"sequence": 2, "kind": "run_settled", "payload": {}}]}

    async def consume(event):
        updates.append(event)

    receipt = await ProductClient(wire).wait_run(scope, RUN, on_update=consume)
    assert receipt["settled"] and polls == [0, 1]
    assert updates == [{"run_id": RUN, "sequence": 1, "kind": "answer.delta", "text": "último"},
                       {"run_id": RUN, "sequence": 2, "kind": "run_settled"}]


@pytest.mark.parametrize("change", [
    {"run_id": SESSION}, {"session_id": RUN}, {"temporary": True}, {"temporary": 0},
    {"events": [], "has_more": True}, {"has_more": 1}, {"sequence": 3},
    {"sequence": 1}, {"sequence": 0}, {"sequence": 2.0}, {"kind": "invalid name"},
    {"extra": True}, {"payload": []},
])
async def test_invalid_event_page_never_delivers_even_its_valid_prefix(change):
    scope = ClientSession(SESSION)
    updates = []

    async def wire(method, _params):
        if method == "runs.get":
            return {"run": {"run_id": RUN, "status": "completed", "outcome": "known"}}
        assert method == "events.poll"
        row = {"sequence": 2, "kind": "run_settled", "payload": {}}
        page = {**scope.params, "run_id": RUN, "has_more": False, "events": [
            {"sequence": 1, "kind": "answer.delta", "payload": {"text": "prefijo"}}, row]}
        (row if set(change) & row.keys() else page).update(change)
        return page

    async def consume(event):
        updates.append(event)

    with pytest.raises(ProductClientError, match="response_invalid") as captured:
        await ProductClient(wire).wait_run(scope, RUN, on_update=consume)
    assert not updates
    assert captured.value.unknown and captured.value.request_id == RUN


@pytest.mark.parametrize("bad", ["", False, 0, [], {}])
async def test_invalid_request_id_is_not_replaced_with_a_fresh_operation(bad):
    wire = Wire()
    client = wire.client()
    with pytest.raises(ProductClientError, match="identity_invalid"):
        await client.start_prompt(ClientSession(SESSION), "consulta", request_id=bad)
    with pytest.raises(ProductClientError, match="identity_invalid"):
        await client.project_tool(ClientSession(SESSION), "project_register", {}, request_id=bad)
    assert not wire.calls


@pytest.mark.parametrize("code", [-32600, -32601, -32602])
async def test_cli_shows_safe_rpc_error_without_echoing_the_service_text(code):
    from jarvis_core.protocol import RpcError

    async def rejected(method, params):
        raise RpcError(code, "PRIVATE_MARKER")

    with pytest.raises(ProductClientError) as failure:
        await ProductClient(rejected).start_prompt(
            ClientSession(SESSION), "mensaje", request_id=RUN
        )
    receipt = failure.value.receipt()
    assert receipt["rpc_code"] == code and receipt["request_id"] == RUN
    assert receipt["message"] and "PRIVATE_MARKER" not in str(receipt)
    assert receipt["outcome"] == "rejected" and not receipt["permits_replay"]
