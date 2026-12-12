"""Exercise the real turn registration and write lock without a process or account."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis_core.codex import CodexClient, CodexError


class DispatchPeer(CodexClient):
    def __init__(self, directory):
        super().__init__(Path(sys.executable), directory)
        self._process = SimpleNamespace(stdin=self, returncode=None)
        self._threads.update(("A", "B"))
        self._events["B"] = asyncio.Queue()
        self._active_turn_ids["B"] = "other"
        self._thread_token_totals["A"] = 40
        self._thread_context_samples["A"] = (10000, 40)
        self.sent = []
        self.stops = 0
        self.ack = False
        self.draining = asyncio.Event()

    async def account_status(self):
        return {"connected": True, "mode": "chatgpt"}

    def write(self, data):
        request = json.loads(data)
        self.sent.append(request["method"])
        if not self.ack:
            return
        if request["method"] == "turn/start":
            self._pending[request["id"]].set_result({"turn": {"id": "turn-A"}})
        else:
            assert request["method"] == "turn/interrupt"
            assert request["params"] == {"threadId": "A", "turnId": "turn-A"}
            self._pending[request["id"]].set_result({})
            self._events["A"].put_nowait(("turn/completed", {
                "turn": {"id": "turn-A", "status": "interrupted"},
            }))

    async def drain(self):
        self.draining.set()
        if not self.ack:
            await asyncio.Event().wait()

    async def _stop_process(self, *, retry=False):
        self.stops += 1
        self._process = None
        await super()._stop_process(retry=retry)


@pytest.fixture
async def peer(tmp_path):
    client = DispatchPeer(tmp_path / "provider")
    try:
        yield client
    finally:
        await client.aclose()


def assert_local_rejection(peer):
    assert not peer.sent and peer.stops == 0
    assert not peer._pending and not peer._tool_turns and not peer._uncertain_threads
    assert set(peer._events) == {"B"} and peer.active_turn_id("B") == "other"
    assert peer._thread_token_totals["A"] == 40
    assert peer._thread_context_samples["A"] == (10000, 40)


async def test_cancellation_waiting_for_write_lock_does_not_stop_other_threads(peer):
    async with peer._write_lock:
        task = asyncio.create_task(peer.chat("Fragmento", thread_id="A"))
        async with asyncio.timeout(2):
            while not peer._pending:
                await asyncio.sleep(0)
            assert "A" in peer._events
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert_local_rejection(peer)


async def test_local_review_revoked_at_final_guard_does_not_quarantine_other_threads(peer):
    def revoke(method):
        assert method == "turn/start"
        raise CodexError("context_summary_revoked")

    peer.before_io = revoke
    with pytest.raises(CodexError, match="context_summary_revoked"):
        await peer.chat("Fragmento", thread_id="A")
    assert_local_rejection(peer)


async def test_cancellation_after_write_without_ack_quarantines_all_affected_threads(peer):
    task = asyncio.create_task(peer.chat("Fragmento", thread_id="A"))
    async with asyncio.timeout(2):
        await peer.draining.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert peer.sent == ["turn/start"] and peer.stops == 1
    assert peer._uncertain_threads == {"A", "B"}
    assert not peer._pending and "A" not in peer._events
    assert not peer._thread_token_totals and not peer._thread_context_samples


async def test_cancellation_after_ack_interrupts_only_the_known_turn(peer):
    peer.ack = True
    task = asyncio.create_task(peer.chat("Fragmento", thread_id="A"))
    async with asyncio.timeout(2):
        while peer.active_turn_id("A") is None:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert peer.sent == ["turn/start", "turn/interrupt"] and peer.stops == 0
    assert not peer._uncertain_threads and not peer._pending
    assert set(peer._events) == {"B"} and peer.active_turn_id("B") == "other"
