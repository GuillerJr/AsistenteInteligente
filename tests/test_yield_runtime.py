"""Turn handoff evidence from a synthetic provider and its exact stdio protocol."""

import asyncio
import json
import sys

import pytest

from jarvis_core.bridge import CodexBridge
from jarvis_core.codex import CodexClient
from jarvis_core.runtime import (
    AgentRuntime,
    ApprovalGrant,
    FinalAnswer,
    RunContext,
    ToolDefinition,
    ToolProposal,
    ToolResult,
    TurnHandoff,
    current_dispatch_operation,
)

NAME = "sessions_yield"


class Gate:
    def __init__(self, *, allow=True):
        self.allow = allow
        self.requests = []

    async def request(self, operation, cancellation):
        self.requests.append(operation)
        return ApprovalGrant(operation.digest) if self.allow else None


class Provider:
    def __init__(self):
        self.steps = 0

    async def next_step(self, context):
        self.steps += 1
        return ToolProposal(NAME, {}) if self.steps == 1 else FinalAnswer("Resultado sintético")


def tool(execute, *, can_yield=True):
    return ToolDefinition(NAME, lambda arguments: None, execute,
                          requires_confirmation=True, can_yield=can_yield)


async def handoff(arguments, cancellation):
    return TurnHandoff(NAME, True, True, output='{"status":"staged"}')


async def clean(context):
    pass


async def settle(handle):
    return await asyncio.wait_for(handle.await_settled(), 8)


async def test_handoff_stops_before_another_step_and_has_no_final_answer():
    provider, gate = Provider(), Gate()
    observed, cleaned = [], []

    async def cleanup(context):
        cleaned.extend(context.tool_results)

    runtime = AgentRuntime(provider, (tool(handoff),), approval_gate=gate, cleanup=cleanup,
                           on_tool_result=lambda context, receipt: observed.append(receipt))
    result = await settle(runtime.start("sesion", "Cede cuando esté revisado"))
    assert provider.steps == 1 and len(gate.requests) == 1
    assert result.status == "completed" and result.cleanup_confirmed
    assert result.answer is result.answer_source is None
    assert tuple(observed) == tuple(cleaned) == result.action_receipts
    assert result.handoff_id == observed[0].operation_id == gate.requests[0].operation_id


async def test_provider_text_and_ordinary_receipts_cannot_signal_handoff():
    provider = Provider()

    async def fake_handoff(arguments, cancellation):
        return ToolResult(NAME, True, True, output='{"status":"yielded"}')

    runtime = AgentRuntime(provider, (tool(fake_handoff),), approval_gate=Gate(), cleanup=clean)
    result = await settle(runtime.start("sesion", "Cede"))
    assert provider.steps == 2 and result.answer == "Resultado sintético"
    assert result.handoff_id is None


@pytest.mark.parametrize("case", ["unauthorized_tool", "missing_cleanup", "denied"])
async def test_handoff_requires_enabled_tool_current_approval_and_cleanup(case):
    executions = []

    async def execute(arguments, cancellation):
        executions.append(True)
        return await handoff(arguments, cancellation)

    provider = Provider()
    runtime = AgentRuntime(provider, (tool(execute, can_yield=case != "unauthorized_tool"),),
                           approval_gate=Gate(allow=case != "denied"),
                           cleanup=None if case == "missing_cleanup" else clean)
    result = await settle(runtime.start("sesion", "Cede"))
    assert provider.steps == 1 and result.handoff_id is None
    if case == "denied":
        assert result.error == "approval_denied" and not executions and not result.action_receipts
    else:
        assert executions == [True] and result.error == "turn_handoff_not_allowed"
        assert result.action_receipts[0].effect_status == "unknown"


def test_tool_cannot_register_handoff_without_confirmation():
    with pytest.raises(ValueError, match="turn_handoff_requires_confirmation"):
        ToolDefinition(NAME, lambda arguments: None, handoff, can_yield=True)


async def test_cancellation_during_handoff_cleanup_keeps_custody_and_removes_handoff():
    entered, release = asyncio.Event(), asyncio.Event()

    async def cleanup(context):
        entered.set()
        await release.wait()

    runtime = AgentRuntime(Provider(), (tool(handoff),), approval_gate=Gate(), cleanup=cleanup)
    handle = runtime.start("sesion", "Cede")
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert handle.cancel().accepted
        assert not handle._settled.done()
    finally:
        release.set()
    result = await settle(handle)
    assert result.status == "cancelled" and result.cleanup_confirmed and result.handoff_id is None


class ParallelPeer:
    supports_turn_handoff = True

    async def chat(self, message, *, on_tool_call, **options):
        await asyncio.gather(on_tool_call(NAME, {}), on_tool_call("otro_tool", {}))


async def test_bridge_refuses_handoff_while_another_callback_is_pending():
    bridge = CodexBridge(ParallelPeer(), prepare=lambda context: {},
                         on_event=lambda *args: None, on_thread=lambda *args: None)
    context = RunContext("run", "sesion", "Cede", (NAME, "otro_tool"))
    try:
        proposal = await asyncio.wait_for(bridge.next_step(context), 2)
        assert proposal.tool_name == NAME
        with pytest.raises(ValueError, match="provider_handoff_unavailable"):
            bridge.assert_can_yield(context.run_id)
    finally:
        await bridge.cleanup(context)
    assert not bridge._turns


PEER = r'''
import json, os, sys
from pathlib import Path

wire = Path(os.environ['HOME']) / 'handoff-wire.jsonl'
thread_id, turn_id = 'thread-handoff', 'turn-handoff'
scenario = None

def emit(value):
    print(json.dumps(value), flush=True)

def tool_call(identity):
    emit({'id': identity, 'method': 'item/tool/call', 'params': {
        'threadId': thread_id, 'turnId': turn_id, 'callId': str(identity),
        'namespace': 'jarvis_direct', 'tool': 'sessions_yield', 'arguments': {},
    }})

for line in sys.stdin:
    message = json.loads(line)
    with wire.open('a') as stream:
        stream.write(json.dumps(message) + '\n')
    method, params = message.get('method'), message.get('params', {})
    if 'id' not in message or method is None:
        continue
    result = {}
    if method == 'initialize':
        result = {'userAgent': 'jarvis/0.163.0 (synthetic peer)'}
    elif method == 'account/read':
        result = {'account': {'type': 'chatgpt'}}
    elif method == 'thread/start':
        result = {'thread': {'id': thread_id}}
    elif method == 'turn/start':
        scenario = params['input'][0]['text']
        result = {'turn': {'id': turn_id}}
    elif method == 'turn/interrupt':
        assert params == {'threadId': thread_id, 'turnId': turn_id}
    emit({'id': message['id'], 'result': result})
    if method == 'turn/start':
        tool_call(101)
    elif method == 'turn/interrupt' and scenario != 'only_ack':
        if scenario == 'extra_call':
            tool_call(102)
        terminal = {'threadId': thread_id, 'turn': {
            'id': turn_id, 'status': 'completed' if scenario == 'completed' else 'interrupted',
        }}
        if scenario == 'wrong_outer_id':
            terminal['turnId'] = 'another-turn'
        emit({'method': 'turn/completed', 'params': terminal})
'''


@pytest.mark.parametrize("scenario", [
    "interrupted", "completed", "only_ack", "extra_call", "wrong_outer_id", "late_call",
])
async def test_handoff_requires_exact_terminal_interruption_and_sends_no_tool_reply(
    tmp_path, scenario, monkeypatch,
):
    script = tmp_path / "handoff-peer"
    script.write_text(f"#!{sys.executable}\n" + PEER)
    script.chmod(0o700)
    client = CodexClient(script.resolve(), tmp_path.resolve() / "state", timeout=3)
    tool_spec = {"name": NAME, "description": "Cesión de prueba", "inputSchema": {
        "type": "object", "properties": {}, "additionalProperties": False,
    }}
    bridge = CodexBridge(client, prepare=lambda context: {"tool_specs": [tool_spec]},
                         on_event=lambda *args: None, on_thread=lambda *args: None)
    late_requests = []
    if scenario == "late_call":
        terminal_observed = asyncio.Event()
        interrupt = client._interrupt_and_settle
        serve = client._serve_tool_request

        async def observe_interrupt(*args, **kwargs):
            result = await interrupt(*args, **kwargs)
            if result:
                terminal_observed.set()
            return result

        async def inject_during_cleanup(identity, params, turn):
            await serve(identity, params, turn)
            try:
                await terminal_observed.wait()
            except asyncio.CancelledError:
                pass
            # Feed the reader's handler while its exact armed turn retires,
            # after observing the peer's real terminal notification.
            late_requests.append((terminal_observed.is_set(), client._accept_tool_request({
                "id": 103, "params": {**params, "callId": "late"},
            })))

        monkeypatch.setattr(client, "_interrupt_and_settle", observe_interrupt)
        monkeypatch.setattr(client, "_serve_tool_request", inject_during_cleanup)

    async def execute(arguments, cancellation):
        operation = current_dispatch_operation()
        bridge.assert_can_yield(operation.run_id)
        return await handoff(arguments, cancellation)

    gate = Gate()
    runtime = AgentRuntime(bridge, (tool(execute),), approval_gate=gate, cleanup=bridge.cleanup)
    try:
        result = await settle(runtime.start("sesion", scenario))
        assert len(gate.requests) == 1 and result.answer is None
        assert len(result.action_receipts) == 1
        assert isinstance(result.action_receipts[0], TurnHandoff)
        assert client.active_turn_id("thread-handoff") is None
        path = client.directory / "home" / "handoff-wire.jsonl"
        records = [json.loads(line) for line in path.read_text().splitlines()]
        assert sum(row.get("method") == "turn/start" for row in records) == 1
        assert sum(row.get("method") == "turn/interrupt" for row in records) == 1
        assert not any(row.get("id") in {101, 102, 103} for row in records)
        if scenario == "late_call":
            assert late_requests == [(True, True)]
        if scenario == "interrupted":
            assert result.status == "completed" and result.cleanup_confirmed
            assert result.handoff_id == gate.requests[0].operation_id
        else:
            assert result.status == "failed" and result.error == "cleanup_failed"
            assert result.handoff_id is None and not result.cleanup_confirmed
    finally:
        await client.aclose()
