"""Run-bound secure input and the real adapter with synthetic GitHub transport."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_product_service import initialize, model_tool_output, new_session, settle, snapshot_until
from test_product_service import product_connection as product_connection

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.product_projects_github import GitHubResponse
from jarvis_core.protocol import RpcError
from jarvis_core.secure_credentials import (
    GITHUB_CREDENTIAL_TOOL,
    SecureCredentialTools,
    github_credential_tool_allowed,
)
from jarvis_core.state import SessionRef
from jarvis_core.tools import ApprovalAuthority, ToolCancelled, ToolCatalog

OWNER = "a" * 64
RUN = "1" * 32
REF = SessionRef("2" * 32, True)
TOKEN = "qa-synthetic-not-a-real-token"


class _Authority:
    revoked = False

    def lookup(self, client_id, *, scope):
        if self.revoked or client_id != OWNER or scope != "owner":
            raise ClientIdentityError("fixture_client_revoked")


class _Transport:
    def __init__(self):
        self.calls = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = False
        self.fail = False
        self.release.set()

    async def request(self, method, path, headers, body):
        self.calls.append((method, path, headers["Authorization"], body))
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.fail:
            raise RuntimeError(TOKEN)
        return GitHubResponse(200, json.dumps({"id": 42, "login": TOKEN}).encode())


class _Wire:
    def __init__(self):
        self.transport = self
        self.writes = []
        self.draining = asyncio.Event()
        self.closed = False
        self.aborted = False

    def write(self, frame):
        self.writes.append(frame)

    async def drain(self):
        self.draining.set()
        await asyncio.Event().wait()

    def close(self):
        self.closed = True

    def abort(self):
        self.aborted = True

    async def wait_closed(self):
        assert self.closed


@pytest.fixture
def setup():
    authority = _Authority()
    service = SimpleNamespace(
        client_authority=authority,
        _refs={RUN: REF},
        _run_clients={RUN: OWNER},
        _automation_run_guards={},
        _delegated_child_runs={},
        _telegram_run_context={},
        host_tools={},
        product=SimpleNamespace(_authorize=lambda *_: None),
        _assert_run_client=lambda _: authority.lookup(OWNER, scope="owner"),
        provider_choice=SimpleNamespace(assert_current=lambda _: None),
        _provider_epochs={RUN: "fixture"},
        _adapter=SimpleNamespace(bridge=SimpleNamespace(assert_can_execute=lambda _: None)),
        _model_control_scope=lambda _: (SimpleNamespace(run_id=RUN), None),
    )
    transport = _Transport()
    now = [1.0]
    tools = SecureCredentialTools(service, transport=transport, clock=lambda: now[0])
    return service, transport, tools, now


async def _request(tools, cancellation=None):
    catalog = ToolCatalog(tools.definitions(), tools.specs(), authority=ApprovalAuthority())
    task = asyncio.create_task(catalog.execute(
        GITHUB_CREDENTIAL_TOOL, {}, session_id=REF.session_id, run_id=RUN,
        cancellation=cancellation,
    ))
    await asyncio.sleep(0)
    prompt = tools.snapshot(REF, RUN, OWNER)
    assert prompt is not None
    return task, prompt


async def test_secure_owner_value_only_reaches_fixed_github_request(setup):
    _, transport, tools, _ = setup
    result, prompt = await _request(tools)
    assert prompt == {"id": prompt["id"], "run_id": RUN, "adapter": "github",
                      "destination": "https://api.github.com/user", "status": "pending"}
    assert tools.snapshot(REF, RUN, "b" * 64) is None
    other_chat = SessionRef("3" * 32, True)
    assert tools.snapshot(other_chat, RUN, OWNER) is None
    submit = {"id": prompt["id"], "allow": True, "token": TOKEN}
    for ref, owner, args in ((other_chat, OWNER, submit), (REF, "b" * 64, submit),
                             (REF, OWNER, {**submit, "id": "3" * 32})):
        with pytest.raises(RpcError, match="ya no está disponible"):
            await tools.decide(ref, RUN, owner, args)
    for invalid in ({**submit, "host": "other.invalid"}, {**submit, "token": "x" * 513},
                    {**submit, "token": "token inválido"}):
        with pytest.raises(RpcError, match="no es válida"):
            await tools.decide(REF, RUN, OWNER, invalid)
    assert not transport.calls
    assert await tools.decide(REF, RUN, OWNER, submit) == {"id": prompt["id"], "status": "verified"}
    settled = await result
    assert settled.verified
    assert json.loads(settled.output) == {"adapter": "github", "status": "verified"}
    assert TOKEN not in repr(settled)
    assert transport.calls == [("GET", "/user", "Bearer " + TOKEN, b"")]
    with pytest.raises(RpcError, match="ya no está disponible"):
        await tools.decide(REF, RUN, OWNER, submit)


async def test_decline_and_revocation_do_not_use_credential(setup):
    service, transport, tools, _ = setup
    result, prompt = await _request(tools)
    assert await tools.decide(REF, RUN, OWNER, {"id": prompt["id"], "allow": False}) == {
        "id": prompt["id"], "status": "declined",
    }
    assert (await result).error == "credential_declined"
    result, prompt = await _request(tools)
    submit = asyncio.create_task(tools.decide(
        REF, RUN, OWNER, {"id": prompt["id"], "allow": True, "token": TOKEN},
    ))
    await asyncio.sleep(0)
    service.client_authority.revoked = True
    with pytest.raises(RpcError, match="ya no está disponible"):
        await submit
    assert (await result).error == "credential_unavailable"
    assert not transport.calls


async def test_cancellation_settles_in_flight_check_and_blocks_duplicate_submission(setup):
    _, transport, tools, _ = setup
    cancellation = asyncio.Event()
    result, prompt = await _request(tools, cancellation)
    transport.release.clear()
    args = {"id": prompt["id"], "allow": True, "token": TOKEN}
    submit = asyncio.create_task(tools.decide(REF, RUN, OWNER, args))
    await transport.entered.wait()
    with pytest.raises(RpcError, match="ya no está disponible"):
        await tools.decide(REF, RUN, OWNER, args)
    cancellation.set()
    with pytest.raises(ToolCancelled):
        await result
    with pytest.raises(RpcError, match="ya no está disponible"):
        await submit
    assert transport.cancelled and len(transport.calls) == 1
    assert tools.snapshot(REF, RUN, OWNER) is None


async def test_revocation_after_tls_setup_prevents_authorization_write(setup, monkeypatch):
    service, _, _, _ = setup
    tools = SecureCredentialTools(service)
    wire = _Wire()
    opening, connected = asyncio.Event(), asyncio.Event()

    async def open_connection(host, port, **options):
        assert (host, port, options["server_hostname"]) == ("api.github.com", 443, "api.github.com")
        opening.set()
        await connected.wait()
        return None, wire

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    result, prompt = await _request(tools)
    submit = asyncio.create_task(tools.decide(
        REF, RUN, OWNER, {"id": prompt["id"], "allow": True, "token": TOKEN},
    ))
    async with asyncio.timeout(2):
        await opening.wait()
        service.client_authority.revoked = True
        connected.set()
        with pytest.raises(RpcError, match="ya no está disponible"):
            await submit
        assert (await result).error == "credential_unavailable"
    assert wire.closed and not wire.writes


async def test_default_transport_cancellation_aborts_buffered_credential(setup, monkeypatch):
    service, _, _, _ = setup
    tools = SecureCredentialTools(service)
    wire = _Wire()

    async def open_connection(*_args, **_kwargs):
        return None, wire

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    cancellation = asyncio.Event()
    result, prompt = await _request(tools, cancellation)
    submit = asyncio.create_task(tools.decide(
        REF, RUN, OWNER, {"id": prompt["id"], "allow": True, "token": TOKEN},
    ))
    async with asyncio.timeout(2):
        await wire.draining.wait()
        cancellation.set()
        with pytest.raises(ToolCancelled):
            await result
        with pytest.raises(RpcError, match="ya no está disponible"):
            await submit
    assert wire.aborted and wire.closed and len(wire.writes) == 1


async def test_expiry_and_transport_errors_never_reveal_value(setup):
    _, transport, tools, now = setup
    cancellation = asyncio.Event()
    result, prompt = await _request(tools, cancellation)
    now[0] += 180
    args = {"id": prompt["id"], "allow": True, "token": TOKEN}
    with pytest.raises(RpcError, match="ya no está disponible"):
        await tools.decide(REF, RUN, OWNER, args)
    cancellation.set()
    with pytest.raises(ToolCancelled):
        await result
    assert not transport.calls
    result, prompt = await _request(tools)
    transport.fail = True
    receipt = await tools.decide(REF, RUN, OWNER, {**args, "id": prompt["id"]})
    assert receipt == {"id": prompt["id"], "status": "rejected"}
    assert (await result).error == "credential_rejected"


def test_secret_tool_excludes_non_interactive_runs(setup):
    service, _, _, _ = setup
    assert github_credential_tool_allowed(service, RUN)
    for index in (service._automation_run_guards, service._delegated_child_runs,
                  service._telegram_run_context, service.host_tools):
        index[RUN] = object()
        assert not github_credential_tool_allowed(service, RUN)
        index.clear()
    service._run_clients[RUN] = "b" * 64
    assert not github_credential_tool_allowed(service, RUN)


async def test_signed_product_prompt_is_one_shot_and_invisible_to_other_chat(product_connection):
    service, owner, peer, *_ = product_connection
    transport = _Transport()
    service.secure_credentials._transport = transport
    await initialize(owner)
    current, other = await new_session(owner), await new_session(owner)
    peer.scoped_calls["verifica"] = [(GITHUB_CREDENTIAL_TOOL, {})]
    run_id = (await owner.call("runs.start", {**current, "message": "verifica"}))["run_id"]
    active = {**current, "run_id": run_id}
    snapshot = await snapshot_until(owner, current, lambda row: "credential_request" in row,
                                    run_id=run_id)
    request = snapshot["credential_request"]
    assert request["destination"] == "https://api.github.com/user"
    assert "credential_request" not in await owner.call("product.snapshot", other)
    value = {**active, "kind": "credential.decide", "arguments": {
        "id": request["id"], "allow": True, "token": TOKEN,
    }}
    assert (await owner.call("product.interaction", value))["result"] == {
        "id": request["id"], "status": "verified",
    }
    assert (await settle(owner, current, run_id))["status"] == "completed"
    [output] = peer.scoped_outputs["verifica"]
    assert model_tool_output(output) == {"adapter": "github", "status": "verified"}
    with pytest.raises(RpcError):
        await owner.call("product.interaction", value)
    assert len(transport.calls) == 1
    for method in ("product.snapshot", "runs.get", "events.poll"):
        assert TOKEN not in json.dumps(await owner.call(method, active))
