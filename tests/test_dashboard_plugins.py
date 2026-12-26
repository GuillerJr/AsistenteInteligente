"""Only exact, approved data snapshots reach a local dashboard."""

import hashlib
import json

import pytest
from test_dashboard_tools import _PANEL, _panel, _start
from test_plugins import change, install, package
from test_product_interactions import product as product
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

from jarvis_core.product_interactions import ProductInteractionError
from jarvis_core.product_tools import ProductTools
from jarvis_core.tools import ToolError

_WIDGET = {"type": "list", "title": "Recordatorio", "items": ["Prueba", "Revisión"]}
_PATH = "widgets/nota.json"


def _install(store, root, agent="jarvis"):
    def mutate(manifest, files):
        for key in ("skills", "hooks", "mcp", "prompts"):
            manifest[key] = []
        files.clear()
        files[_PATH] = json.dumps(_WIDGET).encode()
        files["widgets/repetida.json"] = b'{"title":"A","title":"B","type":"stat","value":"1"}'
        files["widgets/otro.json"] = json.dumps({**_WIDGET, "source_id": "privado"}).encode()
        files["privado.json"] = json.dumps({**_WIDGET, "title": "FUERA"}).encode()
        manifest["files"] = [{"path": path, "bytes": len(raw), "media_type": "application/json",
                              "sha256": hashlib.sha256(raw).hexdigest()}
                             for path, raw in files.items()]

    row = install(store, package(root, mutate=mutate), agent)
    change(store, row, "enable")
    return store.get(agent, row.plugin_id)


async def _prepare(connection):
    service, client, peer, root, *_ = connection
    await initialize(client)
    ref = await new_session(client)
    created = await interact(client, ref, "panel.set", {"panel": _PANEL, "revision": 0})
    panel = await _panel(client, ref)
    assert panel == {**created, "scope_run_id": "host"}
    plugin = _install(service.plugins, root)

    async def read(**extra):
        message, run = await _start(client, peer, ref, "dashboard_read", {
            "panel_run_id": "host", **extra,
        })
        [receipt] = (await settle(client, ref, run))["action_receipts"]
        data = model_tool_output(peer.scoped_outputs[message][0])
        if extra.get("include_plugin_widgets"):
            audit = _receipt(receipt, data)
            assert audit["proposal_count"] == 1 and audit["omitted_plugin_widgets"] == 0
            assert audit["external_unverified"] and not receipt["verified"]
            assert "plugin_widgets" not in audit and "plugin_origin" not in audit
        return data

    assert "plugin_widgets" not in await read()
    layout = await read(include_plugin_widgets=True)
    assert layout["external_unverified"] and _PANEL["widgets"][0]["text"] not in str(layout)
    [proposal] = layout["plugin_widgets"]
    assert proposal == {
        "plugin_id": plugin.plugin_id, "revision": plugin.revision, "plugin_sha256": plugin.sha256,
        "path": _PATH, "sha256": hashlib.sha256(json.dumps(_WIDGET).encode()).hexdigest(),
        "widget": _WIDGET,
    }
    return ref, plugin, panel, {
        "action": "widget_import", "tab_id": "principal", "plugin_widget": proposal,
        "id": panel["id"], "expected_revision": panel["revision"], "panel_run_id": "host",
    }


def _receipt(receipt, output):
    raw = json.dumps(output, ensure_ascii=False).encode()
    assert receipt["output_sha256"] == hashlib.sha256(raw).hexdigest()
    assert receipt["output_bytes"] == len(raw) > 512
    assert receipt["output_truncated"] and "Recordatorio" not in receipt["output"]
    audit = json.loads(receipt["output"])
    assert audit["id"] == output["id"] and audit["revision"] == output["revision"]
    assert audit["panel_run_id"] == "host" and audit["focused_tab_id"] == "principal"
    assert audit["tab_count"] == 1 and "dashboard" not in audit
    return audit


async def test_signed_widget_import_decline_approve_deduplicate_and_preserve(product_connection):
    service, client, peer, *_ = product_connection
    ref, plugin, panel, args = await _prepare(product_connection)
    _, run = await _start(client, peer, ref, "dashboard", args)
    approval = await pending_approval(client, ref, run)
    assert approval["arguments"] == args
    await client.call("approvals.decide", {**ref, "approval_id": approval["approval_id"],
                      "digest": approval["digest"], "allow": False})
    await settle(client, ref, run)
    assert await _panel(client, ref) == panel

    message, run = await _start(client, peer, ref, "dashboard", args)
    await decide(client, ref, await pending_approval(client, ref, run))
    [saved] = (await settle(client, ref, run))["action_receipts"]
    output = model_tool_output(peer.scoped_outputs[message][0])
    assert output["snapshot"] and output["external_unverified"]
    identity = "widget_" + hashlib.sha256(f"{plugin.plugin_id}:{_PATH}".encode()).hexdigest()
    assert output["dashboard"]["tabs"][0]["widgets"] == ["sample", identity]
    assert output["widget_id"] == identity and output["revision"] == panel["revision"] + 1
    origin = {key: value for key, value in args["plugin_widget"].items() if key != "widget"}
    assert output["plugin_origin"] == origin and "Recordatorio" not in str(output)
    audit = _receipt(saved, output)
    assert audit["widget_count"] == 2 and audit["widget_id"] == identity
    assert audit["snapshot"] and audit["external_unverified"] and audit["plugin_origin"] == origin

    _, run = await _start(client, peer, ref, "dashboard", {
        **args, "expected_revision": output["revision"],
    })
    await decide(client, ref, await pending_approval(client, ref, run))
    [receipt] = (await settle(client, ref, run))["action_receipts"]
    assert receipt["error"] == "product_dashboard_widget_exists"
    change(service.plugins, plugin, "disable")
    current = await _panel(client, ref)
    assert current["revision"] == output["revision"]
    assert current["payload"]["widgets"][-1] == {
        **_WIDGET, "id": identity, "color": "primary", "symbol": "circle", "plugin_origin": origin,
    }


@pytest.mark.parametrize("mode", ["disabled", "substitution", "wrong_hash", "stale"])
async def test_import_rechecks_plugin_data_and_revision_after_approval(product_connection, mode):
    service, client, peer, *_ = product_connection
    ref, plugin, panel, args = await _prepare(product_connection)
    if mode == "substitution":
        args["plugin_widget"]["widget"] = {**_WIDGET, "title": "Cambio no revisado"}
    elif mode == "wrong_hash":
        args["plugin_widget"]["sha256"] = "a" * 64
    _, run = await _start(client, peer, ref, "dashboard", args)
    approval = await pending_approval(client, ref, run)
    if mode in {"disabled", "stale"}:
        change(service.plugins, plugin, "disable")
        if mode == "stale":
            change(service.plugins, service.plugins.get("jarvis", plugin.plugin_id), "enable")
    await decide(client, ref, approval)
    [receipt] = (await settle(client, ref, run))["action_receipts"]
    assert not receipt["succeeded"] and receipt["error"] == "product_dashboard_widget_changed"
    assert await _panel(client, ref) == panel


def test_revocation_at_final_check_rolls_back_widget_and_layout(product):
    host, store = product
    panel = store.set_panel(host.scope, host.actor, panel=_PANEL, expected_revision=0)
    called = []

    def resolve():
        if called:
            raise ProductInteractionError("revoked")
        called.append(True)
        return {**_WIDGET, "id": "inert"}, {}

    with pytest.raises(ProductInteractionError, match="revoked"):
        store.import_dashboard_widget(host.scope, host.actor, identity=panel["id"],
                                      expected_revision=panel["revision"], tab_id="principal",
                                      resolve=resolve)
    assert store.get(host.scope, host.actor, panel["id"]) == panel


@pytest.mark.parametrize("change", [
    {"source_id": "privado"}, {"type": "checklist"}, {"action": "open"},
    {"text": "extra"}, {"title": "Título\u202e"}, {"title": " "},
    {"items": ["é" * 129]}, {"items": ["a" * 256] * 10},
])
def test_untrusted_widget_cannot_request_live_sources_actions_or_unsafe_text(change):
    with pytest.raises(ToolError, match="invalid_product_arguments"):
        ProductTools(None).validate("dashboard", {
            "action": "widget_import", "tab_id": "principal", "id": "panel",
            "expected_revision": 1, "plugin_widget": {
                "plugin_id": "plugin_" + "a" * 32, "revision": 1, "path": _PATH,
                "plugin_sha256": "a" * 64, "sha256": "b" * 64, "widget": {**_WIDGET, **change},
            },
        })
