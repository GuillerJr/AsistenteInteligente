"""A-50. Own synthetic profiles only, with real Unix sockets and ephemeral keys."""

import asyncio
import os
import socket
import stat
import tempfile
from pathlib import Path

import pytest

from jarvis_core import agent_link
from jarvis_core.agent_link import AgentLink, AgentLinkError, validate_endpoint
from jarvis_core.protocol import authenticated_client


@pytest.fixture
def root():
    # Keep the Darwin sockaddr_un path short inside the supervised temporary root.
    with tempfile.TemporaryDirectory(prefix="jl-") as name:
        yield Path(name).resolve()


async def echo(public_key, payload):
    return {"from": public_key, "payload": payload}


def allow(_):
    return True


def guard():
    pass


@pytest.fixture
async def pair(root):
    for name in ("a", "b"):
        (root / name).mkdir(mode=0o700)
    left = AgentLink(root / "a", echo, lambda key: key == right.endpoint["public_key"])
    right = AgentLink(root / "b", echo, lambda key: key == left.endpoint["public_key"])
    try:
        yield left, right
    finally:
        await asyncio.gather(left.aclose(), right.aclose())


async def test_two_private_profiles_pin_each_other_and_do_not_inherit_rpc_identity(pair):
    left, right = pair
    destination = right.endpoint
    assert validate_endpoint(destination) == destination
    assert not Path(destination["path"]).exists()
    events = []

    async def receive(key, payload):
        assert authenticated_client.get() is None
        events.append((key, payload))
        return {"accepted": True}

    right._receive = receive
    token = authenticated_client.set("only-in-the-initiating-rpc")
    try:
        await asyncio.gather(left.start(), right.start(), right.start())
        assert right.endpoint == destination
        for link in pair:
            path = Path(link.endpoint["path"])
            assert stat.S_ISSOCK(path.stat().st_mode)
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            assert list(path.parent.iterdir()) == [path]
        message = {"turn": "A-50", "text": "¿Qué hora es?"}
        result = await left.exchange(destination, message, guard=lambda: events.append("guard"))
        assert result == {"accepted": True}
        assert events == ["guard", (left.endpoint["public_key"], message), "guard"]
        answer = {"answer": "12:00", "turn": "A-50"}
        assert await right.exchange(left.endpoint, answer, guard=guard) == {
            "from": right.endpoint["public_key"], "payload": answer,
        }
    finally:
        authenticated_client.reset(token)
    await right.aclose()
    assert not Path(destination["path"]).exists()
    with pytest.raises(AgentLinkError, match="agent_link_closed"):
        await right.start()
    restarted = AgentLink(Path(destination["path"]).parent, echo, allow)
    assert restarted.endpoint["public_key"] != destination["public_key"]
    await restarted.aclose()


@pytest.mark.parametrize("change", [
    {"extra": True}, {"path": "relative/agents.sock"}, {"path": "/tmp/service.sock"},
    {"path": "/tmp/../a/agents.sock"}, {"path": "/tmp//a/agents.sock"},
    {"path": "/tmp/\x00/agents.sock"}, {"path": "/" + "ü" * 50 + "/agents.sock"},
    {"public_key": "A" * 64}, {"public_key": "z" * 64}, {"public_key": "a" * 63},
])
def test_public_card_only_accepts_a_canonical_local_link_endpoint(change):
    with pytest.raises(AgentLinkError, match="agent_link_invalid"):
        validate_endpoint({"path": "/tmp/a/agents.sock", "public_key": "a" * 64, **change})


async def test_wrong_recipient_or_unadmitted_sender_never_gets_to_content(pair, root):
    left, right = pair
    await asyncio.gather(left.start(), right.start())
    unexpected = AgentLink(root / "a", echo, allow)
    wrong_key = unexpected.endpoint["public_key"]
    left._allowed = allow
    events = []

    async def receive(*args):
        events.append(args)
        return {}

    right._receive = receive
    with pytest.raises(AgentLinkError, match="agent_link_authentication"):
        await left.exchange({**right.endpoint, "public_key": wrong_key}, {"marker": "A-50"},
                            guard=lambda: events.append("write"))
    right._allowed = lambda key: key == wrong_key
    with pytest.raises(AgentLinkError):
        await left.exchange(right.endpoint, {}, guard=lambda: events.append("write"))
    with pytest.raises(AgentLinkError, match="agent_link_denied"):
        await left.exchange(left.endpoint, {}, guard=guard)
    assert not events
    await unexpected.aclose()


@pytest.mark.parametrize("at", ["before_send", "receiver", "after_ack"])
async def test_revocation_prevents_unapproved_send_or_return(pair, at):
    left, right = pair
    await asyncio.gather(left.start(), right.start())
    calls = []

    def verify():
        if at == "before_send" or (at == "after_ack" and calls):
            raise AgentLinkError("approval_revoked")

    async def receive(key, payload):
        calls.append(payload)
        if at == "receiver":
            right._allowed = lambda _: False
        return {"ack": "not-for-revoked-peer"}

    right._receive = receive
    with pytest.raises(AgentLinkError) as caught:
        await left.exchange(right.endpoint, {"id": 7}, guard=verify)
    assert calls == ([] if at == "before_send" else [{"id": 7}])
    assert caught.value.code == (
        "agent_link_unavailable" if at == "receiver" else "approval_revoked"
    )


@pytest.mark.parametrize("direction", ["request", "response"])
@pytest.mark.parametrize("mutation", ["repeated_frame", "modified_body"])
async def test_only_the_current_exchange_can_deliver_its_exact_bytes(
    pair, monkeypatch, direction, mutation,
):
    left, right = pair
    await asyncio.gather(left.start(), right.start())
    deliveries = []
    saved = []
    original = agent_link._frame

    async def receive(key, payload):
        deliveries.append(payload)
        return {"id": 7}

    def frame(key, context, body):
        packet = original(key, context, body)
        if (key is left._key) == (direction == "request"):
            if saved:
                if mutation == "repeated_frame":
                    return saved[0]
                return packet.replace(b'"id":7', b'"id":9')
            saved.append(packet)
        return packet

    right._receive = receive
    monkeypatch.setattr(agent_link, "_frame", frame)
    assert await left.exchange(right.endpoint, {"id": 7}, guard=guard) == {"id": 7}
    with pytest.raises(AgentLinkError):
        await left.exchange(right.endpoint, {"id": 7}, guard=guard)
    assert deliveries == [{"id": 7}] * (1 if direction == "request" else 2)


async def test_bounded_frames_timeouts_and_sanitized_failures(pair):
    left, right = pair
    await asyncio.gather(left.start(), right.start())
    for payload in ({"value": "ñ" * 32768}, {"value": float("inf")}, [], {"value": object()}):
        with pytest.raises(AgentLinkError, match="agent_link_frame"):
            await left.exchange(right.endpoint, payload, guard=guard)
    for timeout in (0, True, -1, float("nan"), float("inf"), 11):
        with pytest.raises(AgentLinkError, match="agent_link_timeout"):
            await left.exchange(right.endpoint, {}, guard=guard, timeout=timeout)
    with pytest.raises(AgentLinkError, match="agent_link_timeout"):
        await left.exchange(right.endpoint, {}, guard=guard, timeout=1e-12)

    async def fail(key, payload):
        raise RuntimeError("private-error-from-B")

    right._receive = fail
    with pytest.raises(AgentLinkError) as caught:
        await left.exchange(right.endpoint, {}, guard=guard)
    assert str(caught.value) == "agent_link_unavailable"


async def test_concurrency_cancellation_and_listener_shutdown(pair, monkeypatch):
    left, right = pair
    await asyncio.gather(left.start(), right.start())
    entered = asyncio.Event()
    stopped = asyncio.Event()
    monkeypatch.setattr(agent_link, "_CONNECTIONS", 1)

    async def busy(key, payload):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    right._receive = busy
    call = asyncio.create_task(left.exchange(right.endpoint, {}, guard=guard))
    await asyncio.wait_for(entered.wait(), timeout=3)
    with pytest.raises(AgentLinkError, match="agent_link_busy"):
        await left.exchange(right.endpoint, {}, guard=guard)
    reader, writer = await asyncio.open_unix_connection(right.endpoint["path"])
    try:
        assert await asyncio.wait_for(reader.read(1), timeout=2) == b""
    finally:
        writer.close()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    await asyncio.wait_for(right.aclose(), timeout=2)
    assert stopped.is_set()


async def test_rejects_unsafe_paths_and_preserves_a_replacement(pair, root):
    left, right = pair
    directory = root / "b"
    path = Path(right.endpoint["path"])
    directory.chmod(0o755)
    with pytest.raises(AgentLinkError):
        await right.start()
    directory.chmod(0o700)
    path.symlink_to(root / "missing")
    with pytest.raises(AgentLinkError):
        await right.start()
    assert path.is_symlink()
    path.unlink()
    await asyncio.gather(left.start(), right.start())
    alias = root / "c"
    alias.symlink_to(directory, target_is_directory=True)
    with pytest.raises(AgentLinkError):
        await left.exchange({**right.endpoint, "path": str(alias / path.name)}, {}, guard=guard)
    path.chmod(0o666)
    with pytest.raises(AgentLinkError, match="agent_link_unsafe"):
        await left.exchange(right.endpoint, {}, guard=guard)
    path.unlink()
    path.write_text("replacement")
    await right.aclose()
    assert path.read_text() == "replacement"


async def test_only_a_lease_can_recover_an_owned_refused_socket(pair, root):
    left, right = pair
    stale = left.endpoint["path"]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind(stale)
        os.chmod(stale, 0o600)
    with pytest.raises(AgentLinkError, match="agent_link_busy"):
        await left.start()
    lease_checks = []
    recovered = AgentLink(root / "a", echo, allow, recover_stale=lambda: lease_checks.append(1))
    collision = AgentLink(root / "a", echo, allow, recover_stale=guard)
    try:
        await recovered.start()
        assert len(lease_checks) == 2
        with pytest.raises(AgentLinkError, match="agent_link_busy"):
            await collision.start()
        await right.start()
        right._allowed = allow
        result = await right.exchange(recovered.endpoint, {"check": True}, guard=guard)
        assert result["payload"] == {"check": True}
    finally:
        await asyncio.gather(collision.aclose(), recovered.aclose())
