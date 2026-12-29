"""Provider counters are correlated wire data, never model estimates or USD."""

import sys
from pathlib import Path

import pytest

from jarvis_core import codex
from jarvis_core.codex import CodexClient, CodexError


class CounterPeer(CodexClient):
    def __init__(self, directory, samples):
        super().__init__(Path(sys.executable), directory)
        self.samples = iter(samples)
        self.turn = 0
        self.requests = []
        self.fail_turns = set()

    async def account_status(self):
        return {"connected": True, "mode": "chatgpt"}

    async def request(self, method, params, *, account_epoch=None, on_dispatch=None):
        self.requests.append((method, params))
        if on_dispatch is not None:
            on_dispatch()
        if account_epoch is not None:
            self._assert_account(account_epoch)
        if method == "thread/start":
            return {"thread": {"id": "own-thread"}}
        if method == "thread/resume":
            return {"thread": {"id": params["threadId"]}}
        assert method == "turn/start"
        self.turn += 1
        turn_id = str(self.turn)
        queue = self._events[params["threadId"]]
        for turn, tokens in next(self.samples):
            packet = tokens if isinstance(tokens, dict) else {
                "tokenUsage": {"total": {"totalTokens": tokens}},
            }
            method = "item/completed" if "item" in packet else "thread/tokenUsage/updated"
            queue.put_nowait((method, {
                "threadId": params["threadId"], "turnId": turn_id if turn is None else turn,
                **packet,
            }))
        queue.put_nowait(("item/completed", {"turnId": turn_id,
            "item": {"type": "agentMessage", "id": "answer", "text": "Cuatro"}}))
        status = "failed" if self.turn in self.fail_turns else "completed"
        queue.put_nowait(("turn/completed", {"turn": {"id": turn_id, "status": status}}))
        return {"turn": {"id": turn_id}}


async def test_counter_uses_final_cumulative_delta_and_ignores_another_turn(tmp_path):
    client = CounterPeer(tmp_path / "provider", [
        [(None, 10), ("another-turn", 999), (None, 25)],
        [("1", 9999), (None, 40)],
    ])
    events = []
    try:
        await client.chat("uno", on_event=lambda *row: events.append(row))
        assert events[-1] == ("usage.final", {
            "run_total_tokens": 25, "cost": None, "source": "codex_cumulative_counter"})
        events.clear()
        await client.chat("dos", thread_id="own-thread", on_event=lambda *row: events.append(row))
        assert events[-1][1]["run_total_tokens"] == 15
        assert all(row[1]["cost"] is None for row in events)
    finally:
        await client.aclose()


async def test_resumed_thread_has_unknown_prior_counter_then_establishes_baseline(tmp_path):
    client = CounterPeer(tmp_path / "provider", [[(None, 100)], [(None, 125)]])
    events = []
    try:
        await client.chat("uno", thread_id="own-thread", on_event=lambda *row: events.append(row))
        assert events[-1][1]["run_total_tokens"] is None
        events.clear()
        await client.chat("dos", thread_id="own-thread", on_event=lambda *row: events.append(row))
        assert events[-1][1]["run_total_tokens"] == 25
    finally:
        await client.aclose()


@pytest.mark.parametrize("bad", [True, -1, "25", 10**16])
async def test_invalid_counter_cannot_become_zero_or_established_usage(tmp_path, bad):
    client = CounterPeer(tmp_path / "provider", [[(None, bad)]])
    events = []
    try:
        await client.chat("uno", on_event=lambda *row: events.append(row))
        assert not events
        assert "own-thread" not in client._thread_token_totals
    finally:
        await client.aclose()


async def test_missing_counter_loses_known_baseline_instead_of_undercounting(tmp_path):
    client = CounterPeer(tmp_path / "provider", [[(None, 10)], [], [(None, 50)]])
    events = []
    try:
        await client.chat("uno")
        await client.chat("dos", thread_id="own-thread")
        await client.chat("tres", thread_id="own-thread", on_event=lambda *row: events.append(row))
        assert events[-1][1]["run_total_tokens"] is None
    finally:
        await client.aclose()


def _window(*, last=1000, window=5100, total=100000):
    return {"tokenUsage": {"modelContextWindow": window, "last": {"totalTokens": last},
                           "total": {"totalTokens": total}}}


@pytest.mark.parametrize("fresh", [False, True])
async def test_compaction_retires_prior_occupancy_but_preserves_cumulative_usage(tmp_path, fresh):
    compacted = {"item": {"type": "contextCompaction", "id": "compact"}}
    packets = [(None, _window(last=5100)), (None, compacted)]
    if fresh:
        packets.append((None, _window(total=100020)))
    baseline = 100020 if fresh else 100000
    client = CounterPeer(tmp_path / "provider", [packets, [(None, baseline + 20)]])
    events = []
    try:
        await client.chat("Inicio")
        assert client._thread_token_totals == {"own-thread": baseline}
        if fresh:
            # Only the post-compaction sample can bound the next turn.
            with pytest.raises(codex.LocalContextRejected):
                await client.chat("12345", thread_id="own-thread")
        else:
            assert not client._thread_context_samples
        await client.chat("1234", thread_id="own-thread",
                          on_event=lambda *row: events.append(row))
        assert client.turn == 2
        assert events[-1][0] == "usage.final" and events[-1][1]["run_total_tokens"] == 20
    finally:
        await client.aclose()


async def test_context_window_uses_last_not_total_and_rejects_before_registration(tmp_path):
    client = CounterPeer(tmp_path / "provider", [
        [(None, _window(window=8000, total=90000)), (None, _window()),
         ("wrong-turn", _window(window=9000)),
         ("wrong-turn", {"item": {"type": "contextCompaction"}}),
         (None, {**_window(window=9000), "threadId": "different"})],
        [(None, 100007)],
    ])
    events = []
    try:
        await client.chat("Uno")
        # 5100 - 1000 - 4096 leaves exactly four estimated input tokens.
        for _ in range(2):
            with pytest.raises(CodexError, match="codex_context_budget_exceeded"):
                await client.chat("ññx", thread_id="own-thread")
        assert [method for method, _ in client.requests] == ["thread/start", "turn/start"]
        assert not client._events and not client._tool_turns and not client._active_turn_ids
        assert not client._uncertain_threads
        await client.chat("ññ", thread_id="own-thread",
                          on_event=lambda *item: events.append(item))
        assert client.turn == 2
        assert events[-1] == ("usage.final", {
            "run_total_tokens": 7, "cost": None, "source": "codex_cumulative_counter",
        })
        assert not client._thread_context_samples
    finally:
        await client.aclose()


async def test_memory_payload_counts_once_in_utf8_and_is_scoped_to_the_thread(tmp_path):
    window = 4096 + 1000 + len(codex._MEMORY_NOTICE.encode()) + len("🧩ñ".encode())
    client = CounterPeer(tmp_path / "provider", [[(None, _window(window=window))], [], []])
    try:
        await client.chat("Inicio", thread_id="resumed")
        await client.chat("x" * 2000, thread_id="other")
        with pytest.raises(CodexError, match="codex_context_budget_exceeded"):
            await client.chat("🧩", thread_id="resumed", memory_context="ñx")
        await client.chat("🧩", thread_id="resumed", memory_context="ñ")
        assert client.requests[-1] == ("turn/start", {
            "threadId": "resumed", "input": [
                {"type": "text", "text": codex._MEMORY_NOTICE + "ñ"},
                {"type": "text", "text": "🧩"},
            ],
        })
        assert client.turn == 3
    finally:
        await client.aclose()


@pytest.mark.parametrize("with_counter", [True, False])
async def test_completed_turn_above_advertised_window_keeps_next_turn_guard(tmp_path, with_counter):
    packet = _window(window=475000, last=527541, total=527541)
    if not with_counter:
        del packet["tokenUsage"]["total"]
    client = CounterPeer(tmp_path / "provider", [[(None, packet)]])
    events = []
    try:
        result = await client.chat("Inicio", on_event=lambda *item: events.append(item))
        assert result["thread_id"] == "own-thread"
        if with_counter:
            assert events[-1][0] == "usage.final"
            assert events[-1][1]["run_total_tokens"] == 527541
        else:
            assert not events and not client._thread_token_totals
        with pytest.raises(codex.LocalContextRejected, match="codex_context_budget_exceeded"):
            await client.chat("x", thread_id="own-thread")
        assert client._thread_context_samples == {"own-thread": (475000, 527541)}
        assert [method for method, _ in client.requests] == ["thread/start", "turn/start"]
        assert not client._uncertain_threads
    finally:
        await client.aclose()


@pytest.mark.parametrize("bad", [
    None, _window(last=True), _window(window=False), _window(last="1000"), _window(last=-1),
    _window(last=0), _window(last=6000, total=5999), _window(window=10**16), _window(total=1),
    _window(window=0), _window(window=-1), {"tokenUsage": {
        "modelContextWindow": 475000, "last": {"totalTokens": 10**16}}},
    {"tokenUsage": {"total": {"totalTokens": 100002}}},
])
async def test_missing_or_unreliable_last_sample_clears_the_prior_estimate(tmp_path, bad):
    observations = [] if bad is None else [(None, _window()), (None, bad)]
    client = CounterPeer(tmp_path / "provider", [[(None, _window())], observations, []])
    try:
        await client.chat("Inicio")
        await client.chat("Dos", thread_id="own-thread")
        assert not client._thread_context_samples
        await client.chat("Sin muestra nueva", thread_id="own-thread")
        assert client.turn == 3
    finally:
        await client.aclose()


async def test_context_sample_without_cumulative_counter_never_invents_usage(tmp_path):
    packet = _window()
    del packet["tokenUsage"]["total"]
    client = CounterPeer(tmp_path / "provider", [[(None, packet)]])
    events = []
    try:
        await client.chat("Uno", on_event=lambda *item: events.append(item))
        assert not events and not client._thread_token_totals
        with pytest.raises(CodexError, match="codex_context_budget_exceeded"):
            await client.chat("Demasiado", thread_id="own-thread")
    finally:
        await client.aclose()


async def test_failed_turn_revocation_and_close_remove_context_samples(tmp_path):
    client = CounterPeer(tmp_path / "provider", [[(None, _window())] for _ in range(4)])
    client.fail_turns.add(2)
    try:
        await client.chat("Uno")
        with pytest.raises(CodexError, match="codex_turn_failed"):
            await client.chat("Dos", thread_id="own-thread")
        assert not client._thread_context_samples and not client._thread_token_totals
        await client.chat("Ya no hay muestra", thread_id="own-thread")
        assert "own-thread" in client._thread_context_samples
        client._revoke_account()
        assert not client._thread_context_samples and not client._thread_token_totals
        client._account_revoked = False  # Synthetic account/updated for a new session.
        with pytest.raises(CodexError, match="codex_thread_recovery_required"):
            await client.chat("No reutilizar", thread_id="own-thread")
        await client.chat("Cuenta nueva", thread_id="new-thread")
        assert set(client._thread_context_samples) == {"new-thread"}
    finally:
        await client.aclose()
    assert not client._thread_context_samples and not client._thread_token_totals
