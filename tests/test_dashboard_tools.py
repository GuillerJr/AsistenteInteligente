"""Dashboard tools and controls share the signed, scoped panel authority."""

from uuid import uuid4

import pytest
from test_product_service import (
    decide,
    initialize,
    interact,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection

from jarvis_core.protocol import RpcError

_PANEL = {
    "title": "Panel de prueba", "layout": "grid",
    "theme": {"appearance": "system", "accent": "accent"},
    "widgets": [{"id": "sample", "type": "text", "title": "Nota",
                 "text": "CONTENIDO SINTÉTICO PRIVADO DEL PANEL"}],
}


async def _panel(client, ref, *, run_id=None):
    snapshot = await client.call("product.snapshot", {**ref, **(
        {"run_id": run_id} if run_id else {}
    )})
    return next(row for row in snapshot["interactions"] if row["kind"] == "panel")


async def _start(client, peer, ref, name, arguments):
    message = uuid4().hex
    peer.scoped_calls[message] = [(name, arguments)]
    return message, (await client.call("runs.start", {**ref, "message": message}))["run_id"]


async def test_signed_dashboard_updates_keep_widget_contents_and_reject_stale_writes(
    product_connection,
):
    _, client, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    panel = await interact(client, ref, "panel.set", {"panel": _PANEL, "revision": 0})

    async def update(row, action, **fields):
        return await interact(client, ref, "panel.dashboard", {
            "id": row["id"], "revision": row["revision"], "action": action, **fields,
        })

    created = await update(panel, "tab_create", tab_id="notas", title="Notas")
    assert [tab["id"] for tab in created["dashboard"]["tabs"]] == ["principal", "notas"]
    with pytest.raises(RpcError):
        await update(panel, "focus_tab", tab_id="notas")
    reordered = await update(created, "tabs_reorder", tab_ids=["notas", "principal"])
    moved = await update(reordered, "widget_move", widget_id="sample", tab_id="notas", position=0)
    resized = await update(moved, "widget_resize", widget_id="sample", width=6, height=4)
    focused = await update(resized, "focus_tab", tab_id="notas")
    persisted = await _panel(client, ref)
    assert persisted["revision"] == focused["revision"]
    assert persisted["payload"]["dashboard"] == focused["dashboard"] == {
        "tabs": [{"id": "notas", "title": "Notas", "widgets": ["sample"]},
                 {"id": "principal", "title": "Principal", "widgets": []}],
        "sizes": {"sample": {"width": 6, "height": 4}}, "focused_tab_id": "notas",
    }
    assert persisted["payload"]["widgets"] == panel["payload"]["widgets"]


async def test_model_dashboard_read_and_fresh_approval_target_the_exact_host_panel(
    product_connection,
):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    original = await interact(client, ref, "panel.set", {"panel": _PANEL, "revision": 0})
    message, run_id = await _start(client, peer, ref, "dashboard_read", {"panel_run_id": "host"})
    assert (await settle(client, ref, run_id))["status"] == "completed"
    layout = model_tool_output(peer.scoped_outputs[message][0])
    assert layout["id"] == original["id"] and layout["revision"] == original["revision"]
    assert layout["panel_run_id"] == "host" and "widgets" not in layout
    assert _PANEL["widgets"][0]["text"] not in str(layout)

    arguments = {"action": "tab_create", "id": layout["id"], "panel_run_id": "host",
                 "expected_revision": layout["revision"], "tab_id": "revision", "title": "Revisión"}
    _, run_id = await _start(client, peer, ref, "dashboard", arguments)
    approval = await pending_approval(client, ref, run_id)
    assert approval["tool_name"] == "dashboard" and approval["arguments"] == arguments
    with pytest.raises(RpcError, match="aprobación nueva"):
        await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
            "digest": approval["digest"], "allow": True, "remember": "session"})
    assert (await _panel(client, ref))["revision"] == original["revision"]
    denied = await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
        "digest": approval["digest"], "allow": False})
    assert denied["accepted"]
    await settle(client, ref, run_id)
    assert (await _panel(client, ref))["revision"] == original["revision"]

    message, run_id = await _start(client, peer, ref, "dashboard", arguments)
    assert (await decide(client, ref, await pending_approval(client, ref, run_id)))["accepted"]
    assert (await settle(client, ref, run_id))["status"] == "completed"
    updated = model_tool_output(peer.scoped_outputs[message][0])
    assert updated["revision"] == original["revision"] + 1
    assert updated["dashboard"]["tabs"][-1]["id"] == "revision"
    assert (await _panel(client, ref))["payload"]["dashboard"] == updated["dashboard"]


async def test_model_dashboard_cannot_target_another_chats_run_or_panel(product_connection):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref_a, ref_b = await new_session(client), await new_session(client)
    _, run_a = await _start(client, peer, ref_a, "dashboard_read", {})
    await settle(client, ref_a, run_a)
    panel = await interact(
        client, ref_a, "panel.set", {"panel": _PANEL, "revision": 0}, run_id=run_a,
    )
    args = {
        "action": "tab_create", "panel_run_id": run_a, "id": panel["id"],
        "expected_revision": panel["revision"], "tab_id": "propia", "title": "Pestaña propia",
    }
    _, run_b = await _start(client, peer, ref_b, "dashboard", args)
    assert (await decide(client, ref_b, await pending_approval(client, ref_b, run_b)))["accepted"]
    [receipt] = (await settle(client, ref_b, run_b))["action_receipts"]
    assert not receipt["succeeded"] and receipt["error"] == "product_dashboard_scope_invalid"
    assert (await _panel(client, ref_a, run_id=run_a))["revision"] == panel["revision"]

    message, read = await _start(client, peer, ref_a, "dashboard_read", {"panel_run_id": run_a})
    await settle(client, ref_a, read)
    assert model_tool_output(peer.scoped_outputs[message][0])["id"] == panel["id"]
    _, edit = await _start(client, peer, ref_a, "dashboard", args)
    assert (await decide(client, ref_a, await pending_approval(client, ref_a, edit)))["accepted"]
    await settle(client, ref_a, edit)
    updated = await _panel(client, ref_a, run_id=run_a)
    assert updated["payload"]["dashboard"]["tabs"][-1]["id"] == "propia"
