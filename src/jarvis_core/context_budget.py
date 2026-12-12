"""Byte envelope for a fresh Jarvis turn, independent of model token accounting."""

from __future__ import annotations

import json

from jarvis_core.codex import MAX_DYNAMIC_TOOL_BYTES, MAX_DYNAMIC_TOOLS, LocalContextRejected
from jarvis_core.state import StateError

_TURN_BYTES = 320 * 1024
_TEXT_BYTES = 64 * 1024
_FRAMING_BYTES = 4096
_MAX_HISTORY_BYTES = 16000
_STORE_MIN_BUDGET = 4096


def history_budget(*, message, tool_specs, instructions, memory_context, context_data):
    """Reserve pending text and tool descriptions exactly once before restoring history.

    Match the client's UTF-8 tool catalog check and reserve one function tag per
    entry. The fixed allowance covers labels, namespace, alias and framing.
    This estimates local context bytes, not transport bytes or remote context.
    """
    tool_bytes = len(json.dumps(tool_specs, ensure_ascii=False, allow_nan=False).encode())
    if len(tool_specs) > MAX_DYNAMIC_TOOLS or tool_bytes > MAX_DYNAMIC_TOOL_BYTES:
        raise LocalContextRejected("codex_tools_invalid")
    tool_bytes += len(tool_specs) * len(', "type": "function"')
    text_bytes = sum(len(value.encode()) for value in (
        message, instructions, memory_context, context_data,
    ))
    available = min(_TEXT_BYTES, _TURN_BYTES - tool_bytes) - _FRAMING_BYTES - text_bytes
    if available < 0:
        raise LocalContextRejected("codex_context_budget_exceeded")
    return min(available, _MAX_HISTORY_BYTES)


def prepare_history(store, ref, *, run_id, frozen, message, tool_specs, instructions,
                    memory_context, context_data):
    """Restore only this chat, or keep the entire frozen handoff unchanged."""
    budget = history_budget(
        message=message, tool_specs=tool_specs, instructions=instructions,
        memory_context=memory_context, context_data=context_data,
    )
    max_items = 99 if context_data else 100
    if frozen is not None:
        history = frozen
    else:
        try:
            history = store.context_for_provider(
                ref, exclude_run_id=run_id, max_items=max_items,
                max_bytes=max(_STORE_MIN_BUDGET, budget),
            )
        except StateError as error:
            if error.code not in {
                "context_checkpoint_exceeds_budget", "context_history_budget_exceeded",
            }:
                raise
            raise LocalContextRejected(error.code) from None
    # Below the store's minimum we still permit an empty or already fitting
    # history. Never slice a checkpoint, steering ledger, or frozen handoff.
    if history and (len(history) > max_items or len(json.dumps(
        history, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    ).encode()) > budget):
        raise LocalContextRejected("session_yield_history_too_large" if frozen is not None
                                   else "context_checkpoint_exceeds_budget")
    return history, budget
