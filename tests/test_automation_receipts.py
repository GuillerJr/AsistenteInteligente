"""Signed IPC: the model gets the plan, durable receipts keep only its identity."""

import hashlib
import json

import pytest
from test_model_automation_flows import _control, _until
from test_model_automations import _change, _propose
from test_product_service import ProductPeer, initialize, model_tool_output, new_session, settle
from test_product_service import product_connection as product_connection
from test_service_automation_events import activate
from test_service_management import start_scheduler, synthetic_decision

from jarvis_core.protocol import LocalRpcClient
from jarvis_core.runtime import ToolResult
from jarvis_core.service import JarvisService


def _plan(kind, index=0):
    title = f"TITULO_PRIVADO_{index}" + 'ñ"' * 165 + "x"
    assert len(title.encode()) == 512
    prompt = "PASO_PRIVADO_" + "á" * 350
    if kind == "flow":
        return {"action": "flow_create", "enabled": False, "title": title,
                "steps": [{"prompt": prompt, "pause_after": True},
                          {"prompt": "Terminar", "pause_after": False}]}
    return {"action": "add", "enabled": False, "title": title, "prompt": prompt,
            "kind": "interval", "interval_seconds": 60}


async def _exchange(client, peer, ref, args, *, change=False):
    message = f"Recibo de prueba {args['action']} {len(peer.calls)}"
    if change:
        run_id, review = await _propose(client, peer, ref, message, args)
        assert (await synthetic_decision(client, ref, review))["accepted"]
    else:
        peer.scoped_calls[message] = [("automations", args)]
        run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    run = await settle(client, ref, run_id)
    assert run["status"] == "completed" and run["cleanup_confirmed"]
    [receipt] = run["action_receipts"]
    [reply] = peer.scoped_outputs[message]
    model = model_tool_output(reply)
    raw = json.loads(reply["contentItems"][0]["text"])["output"].encode()
    assert json.loads(raw) == model
    assert receipt["tool_name"] == "automations" and receipt["verified"]
    assert receipt["output_sha256"] == hashlib.sha256(raw).hexdigest()
    assert receipt["output_bytes"] == len(raw) > 512
    assert receipt["output_truncated"] and len(receipt["output"].encode()) <= 4096
    audit = json.loads(receipt["output"])
    assert "TITULO_PRIVADO" not in receipt["output"] and "PASO_PRIVADO" not in receipt["output"]
    events = (await client.call("events.poll", {**ref, "run_id": run_id}))["events"]
    completed = [e["payload"]["receipt"] for e in events if e["kind"] == "tool.completed"]
    assert completed == [receipt]
    return model, audit


def _check_row(kind, model, audit):
    assert not ({"title", "prompt", "steps", "spec", "receipts"} & audit.keys())
    fields = ("status", "cursor", "step_count") if kind == "flow" else ("enabled",)
    for field in (f"{kind}_id", "revision", *fields):
        assert audit[field] == model[field]


@pytest.mark.parametrize("kind", ["flow", "schedule"])
async def test_private_plan_create_and_get_have_readable_receipts(product_connection, kind):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    plan = _plan(kind)
    model, audit = await _exchange(client, peer, ref, plan, change=True)
    row = model[kind]
    assert row["title"] == plan["title"]
    _check_row(kind, row, audit[kind])
    key = f"{kind}_id"
    query = {"action": "flow_get" if kind == "flow" else "get", key: row[key]}
    detail, read = await _exchange(client, peer, ref, query)
    _check_row(kind, detail[kind], read[kind])
    if kind == "flow":
        assert detail[kind] == {**row, "steps": plan["steps"], "receipts": []}
        assert read["runner_active"] is detail["runner_active"] is False
        assert row["status"] == "paused" and row["cursor"] == 0 and row["step_count"] == 2
    else:
        assert detail[kind] == {**row, "prompt": plan["prompt"]}
        assert not row["enabled"]


@pytest.mark.parametrize("kind", ["flow", "schedule"])
async def test_private_plan_receipts_preserve_order_and_pagination(product_connection, kind):
    _, client, peer, *_ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    key, collection = f"{kind}_id", f"{kind}s"
    ids = set()
    for index in range(9):
        created = await _change(client, peer, ref, _plan(kind, index))
        ids.add(created[kind][key])
    assert len(ids) == 9
    query = {"action": "flow_list" if kind == "flow" else "list"}
    for offset, size, following in ((0, 8, 8), (8, 1, None)):
        model, audit = await _exchange(client, peer, ref, {**query, "offset": offset})
        assert audit["next_offset"] == model["next_offset"] == following
        if kind == "flow":
            assert audit["runner_active"] is model["runner_active"] is False
        assert len(audit[collection]) == size
        for original, summary in zip(model[collection], audit[collection], strict=True):
            _check_row(kind, original, summary)
            ids.remove(summary[key])
    assert not ids


def test_short_plan_is_private_even_without_clipping():
    output = json.dumps({"flow": {"title": "Privado", "flow_id": "a" * 32, "revision": 1,
                                  "steps": [{"prompt": "Privado"}], "receipts": []}})
    assert len(output.encode()) < 512
    receipt = JarvisService._receipt(ToolResult("automations", True, True, output=output))
    assert json.loads(receipt["output"]) == {"flow": {"flow_id": "a" * 32, "revision": 1}}
    assert receipt["output_truncated"]


async def test_edited_checkpoint_and_private_receipt_survive_service_restart(product_connection):
    service, client, peer, root, key, _ = product_connection
    await initialize(client)
    ref = await new_session(client)
    await start_scheduler(client)
    await activate(client)
    plan = {**_plan("flow"), "enabled": True}
    flow = (await _change(client, peer, ref, plan))["flow"]
    identity = flow["flow_id"]
    first = await _until(service, identity, "paused")
    assert first["cursor"] == 1 and len(first["receipts"]) == 1
    revised = [plan["steps"][0], {"prompt": "Último paso nuevo", "pause_after": False}]
    await _change(client, peer, ref, {**_control(first, "flow_update"), "steps": revised})
    query = {"action": "flow_get", "flow_id": identity}
    old_detail, old_preview = await _exchange(client, peer, ref, query)
    assert old_detail["flow"]["steps"] == revised
    assert old_preview["flow"]["cursor"] == 1
    await client.aclose()
    await service.aclose()

    next_peer = ProductPeer()
    reopened = JarvisService(root / "p", next_peer, bootstrap_public_key=key.public_key)
    next_peer.service = reopened
    other = LocalRpcClient(root / "p", identity=key, max_frame_bytes=1024 * 1024)
    await reopened.start()
    try:
        await other.connect()
        await initialize(other)
        assert not (await other.call("automation.list"))["runner_running"]
        await start_scheduler(other)
        await activate(other)
        assert await _exchange(other, next_peer, ref, query) == (old_detail, old_preview)
        await _change(other, next_peer, ref, _control(first, "flow_resume"),
                      expected_error="automation_revision_conflict")
        resume = _control(old_detail["flow"], "flow_resume")
        await _change(other, next_peer, ref, resume, allow=False)
        assert await _exchange(other, next_peer, ref, query) == (old_detail, old_preview)
        await _change(other, next_peer, ref, resume)
        final = await _until(reopened, identity, "completed")
        assert final["cursor"] == 2 and final["receipts"][:1] == first["receipts"]
        _, preview = await _exchange(other, next_peer, ref, query)
        assert preview["flow"]["cursor"] == 2 and preview["flow"]["status"] == "completed"
        messages = [item["message"] for item in peer.calls + next_peer.calls]
        assert [messages.count(step["prompt"]) for step in revised] == [1, 1]
        assert plan["steps"][1]["prompt"] not in messages
    finally:
        await other.aclose()
        await reopened.aclose()


def test_full_occurrence_page_and_rearm_receipt_keep_all_identities():
    rows = [{"occurrence_id": f"{i:032x}", "schedule_revision": 2**52 - 1,
             "scheduled_at": 253402214399.0, "status": "interrupted", "outcome": "unknown",
             "error_code": "x" * 128, "run_id": f"{i + 10:032x}"} for i in range(10)]
    for payload in ({"runs": rows, "next_offset": 10},
                    {"schedule_id": "a" * 32, "status": "proposed", "delay_seconds": 30}):
        raw = json.dumps(payload)
        receipt = JarvisService._receipt(ToolResult("automations", True, True, output=raw))
        assert len(receipt["output"].encode()) <= 4096
        assert json.loads(receipt["output"]) == payload
        assert receipt["output_truncated"] is (len(raw.encode()) > 4096)
