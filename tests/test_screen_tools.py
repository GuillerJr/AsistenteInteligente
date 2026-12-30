"""Screen layout authority through signed IPC and a synthetic native worker."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest
from test_media_tools import native_request, native_work
from test_pdf_tools import choice, pending
from test_service import session, settled
from test_service_media import admit
from test_service_media import media_service as media_service
from test_session_portals import check_stream_close, decide, link, opened, review, shared_streams

from jarvis_core.client_identity import ClientIdentity
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.tools import canonical_arguments

VIEW = "c" * 32
HOST = "d" * 32


@pytest.fixture
async def screen_service(media_service):
    _, client, _, _ = media_service
    await client.call("automation.attach", {"host_id": HOST, "capabilities": ["screen"]})
    return media_service


def change(action, revision=1, **fields):
    return {"action": action, "view_id": VIEW, "expected_revision": revision, **fields}


def target(ref):
    return {"target_session_id": ref["session_id"], "target_temporary": ref["temporary"]}


def layout(ref, **fields):
    return {
        "view_id": VIEW, "revision": 1, "primary": ref, "secondary": None, "split": None,
        "focused_pane": "primary", "sidebar_visible": True, "surface": None, **fields,
    }


def receipt(args, state):
    return {"schema": "jarvis.screen.v1", "succeeded": True, "verified": True,
            "effect_status": "known", "action": args["action"], "screen": state}


def multipane_receipt(args, state):
    return {**receipt(args, state), "schema": "jarvis.screen.v2", "pane": args["pane"]}


def four_pane_receipt(args, primary, second, third, fourth, *, revision, focused):
    state = layout(
        primary, revision=revision, focused_pane=focused, secondary=second, split="right",
        additional_panes={"tertiary": {"scope": third, "split": "down"},
                          "quaternary": {"scope": fourth, "split": "right"}},
        surface="queue", placement="down",
    )
    return {**receipt(args, state), "schema": "jarvis.screen.v3", "pane": args.get("pane")}


async def begin(client, model, ref, args):
    return await pending(client, model, ref, "screen", args, "Operación " + uuid4().hex)


async def dispatch(client, ref, card):
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    work = await native_work(client, HOST)
    params = native_request(HOST, work)
    assert work["command"] == "screen.layout"
    assert work["arguments"] == {
        **card["arguments"], "operation_id": params["operation_id"],
        "source_session_id": ref["session_id"], "source_temporary": ref["temporary"],
    }
    assert (await client.call("automation.claim", params))["claimed"]
    assert (await client.call("automation.check", params))["checked"]
    return params


async def complete(client, ref, run_id, params, result):
    ack = await client.call("automation.complete", {**params, "result": result})
    assert ack == {
        "accepted": True, "operation_id": params["operation_id"],
        "result_sha256": hashlib.sha256(canonical_arguments(result).encode()).hexdigest(),
        "permits_replay": False,
    }
    [action] = (await settled(client, ref, run_id))["action_receipts"]
    assert action["operation_id"] == params["operation_id"]
    return action


async def test_status_and_mutations_are_exact_one_time_and_session_bound(screen_service):
    _, client, model, _ = screen_service
    ref = await session(client)
    other = await session(client, temporary=True)
    current = layout(ref)
    expected = [
        ({"action": "status"}, {}),
        (change("split_right", 1, **target(other)), {"secondary": other, "split": "right"}),
        (change("focus", 2, pane="secondary"), {"focused_pane": "secondary"}),
        (change("navigate", 3, pane="secondary", **target(ref)), {"secondary": ref}),
        (change("close_pane", 4, pane="secondary"),
         {"secondary": None, "split": None, "focused_pane": "primary"}),
        (change("split_down", 5), {"secondary": ref, "split": "down"}),
        (change("hide_surface", 6, surface="sidebar"), {"sidebar_visible": False}),
        (change("show_surface", 7, surface="terminal"), {"surface": "terminal"}),
        (change("hide_surface", 8, surface="terminal"), {"surface": None}),
        (change("show_surface", 9, surface="browser"), {"surface": "browser"}),
        (change("show_surface", 10, surface="desktop"), {"surface": "desktop"}),
        (change("show_surface", 11, surface="portal"), {"surface": "portal"}),
        (change("navigate", 12, pane="primary", **target(other)), {"primary": other}),
    ]
    for args, changes in expected:
        run_id, card = await begin(client, model, ref, args)
        assert card["arguments"] == args
        assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
        for remember in ("session", "always"):
            with pytest.raises(RpcError):
                await client.call("approvals.decide", choice(ref, card, remember=remember))
        assert not (await client.call("approvals.decide", choice(other, card)))["accepted"]
        params = await dispatch(client, ref, card)
        if args["action"] != "status":
            current = {**current, **changes, "revision": current["revision"] + 1}
        action = await complete(client, ref, run_id, params, receipt(args, current))
        assert action["succeeded"] and action["verified"] and action["effect_status"] == "known"
        assert json.loads(action["output"]) == {"action": args["action"]}
        reply = json.loads(model.replies[-1]["contentItems"][0]["text"])
        assert json.loads(reply["output"]) == {"action": args["action"], "screen": current}
        assert action["output_sha256"] == hashlib.sha256(reply["output"].encode()).hexdigest()
        with pytest.raises(RpcError):
            await client.call("automation.claim", params)
    assert not (await client.call("sessions.messages", other))["messages"]


async def test_four_panes_retain_named_slots_and_acknowledge_the_exact_dock(screen_service):
    _, client, model, _ = screen_service
    ref, b = await session(client), await session(client)
    c, d = await session(client, temporary=True), await session(client)
    lower = {"tertiary": {"scope": c, "split": "down"}}
    both = {**lower, "quaternary": {"scope": d, "split": "right"}}
    moved = {**lower, "quaternary": {"scope": d, "split": "down"}}
    changed = {**moved, "tertiary": {"scope": b, "split": "down"}}
    state = layout(ref, additional_panes={})
    steps = [
        (change("split_right", 1, pane="secondary", **target(b)),
         {"secondary": b, "split": "right"}),
        (change("split_down", 2, pane="tertiary", **target(c)), {"additional_panes": lower}),
        (change("split_right", 3, pane="quaternary", **target(d)), {"additional_panes": both}),
        (change("focus", 4, pane="tertiary"), {}),
        (change("dock_down", 5, pane="quaternary"), {"additional_panes": moved}),
        (change("navigate", 6, pane="tertiary", **target(b)), {"additional_panes": changed}),
        (change("close_pane", 7, pane="secondary"),
         {"secondary": None, "split": None, "focused_pane": "tertiary"}),
        (change("close_pane", 8, pane="tertiary"),
         {"additional_panes": {"quaternary": moved["quaternary"]}, "focused_pane": "primary"}),
        (change("close_pane", 9, pane="quaternary"),
         {"additional_panes": {}, "focused_pane": "primary"}),
    ]
    for args, changes in steps:
        run, card = await begin(client, model, ref, args)
        params = await dispatch(client, ref, card)
        state = {**state, "revision": state["revision"] + 1, "focused_pane": args["pane"],
                 **changes}
        action = await complete(client, ref, run, params, multipane_receipt(args, state))
        assert action["succeeded"] and action["verified"]
        output = json.loads(model.replies[-1]["contentItems"][0]["text"])["output"]
        assert json.loads(output)["screen"] == state
        assert action["output_sha256"] == hashlib.sha256(output.encode()).hexdigest()


async def test_four_pane_v3_focus_and_navigation_keep_transcripts_in_their_chats(screen_service):
    _, client, model, _ = screen_service
    source, second, third = await session(client), await session(client), await session(client)
    fourth, destination = await session(client), await session(client, temporary=True)
    before = []
    for index, ref in enumerate((second, third, fourth, destination), start=2):
        marker = f"TRANSCRIPCIÓN A60 {index}"
        run = await client.call("runs.start", {**ref, "message": marker})
        assert (await settled(client, ref, run["run_id"]))["status"] == "completed"
        messages = (await client.call("sessions.messages", ref))["messages"]
        assert messages[0]["text"] == marker
        before.append((ref, messages))

    steps = [
        ({"action": "status"}, 17, "primary", fourth),
        (change("focus", 17, pane="quaternary"), 18, "quaternary", fourth),
        (change("focus", 18, pane="tertiary"), 19, "tertiary", fourth),
        (change("navigate", 19, pane="quaternary", **target(destination)),
         20, "quaternary", destination),
        ({"action": "status"}, 20, "quaternary", destination),
    ]
    delivered = []
    for args, revision, focused, visible in steps:
        run, card = await begin(client, model, source, args)
        assert card["arguments"] == args
        assert not (await client.call("approvals.decide", choice(visible, card)))["accepted"]
        params = await dispatch(client, source, card)
        result = four_pane_receipt(args, source, second, third, visible,
                                   revision=revision, focused=focused)
        action = await complete(client, source, run, params, result)
        assert action["verified"] and action["succeeded"]
        output = json.loads(model.replies[-1]["contentItems"][0]["text"])["output"]
        decoded = json.loads(output)
        assert decoded == {"action": args["action"], "screen": result["screen"]}
        delivered.append(decoded["screen"])
        assert action["output_sha256"] == hashlib.sha256(output.encode()).hexdigest()
        assert action["output_bytes"] == len(output.encode()) > 512
        assert json.loads(action["output"]) == {"action": args["action"]}

    assert delivered[-2] == delivered[-1]
    assert delivered[-3]["focused_pane"] == "tertiary"
    assert delivered[-1]["focused_pane"] == "quaternary"
    for ref, messages in before:
        assert (await client.call("sessions.messages", ref))["messages"] == messages
    messages = (await client.call("sessions.messages", source))["messages"]
    assert all("TRANSCRIPCIÓN A60" not in row["text"] for row in messages)


@pytest.mark.parametrize("fault", ["window", "revision", "focus", "destination", "temporary"])
async def test_four_pane_navigation_rejects_a_mismatched_v3_ack(screen_service, fault):
    _, client, model, _ = screen_service
    source, second = await session(client), await session(client)
    third, fourth = await session(client), await session(client, temporary=True)
    args = change("navigate", 17, pane="quaternary", **target(fourth))
    run, card = await begin(client, model, source, args)
    params = await dispatch(client, source, card)
    result = four_pane_receipt(args, source, second, third, fourth,
                               revision=18, focused="quaternary")
    state = result["screen"]
    if fault == "window":
        state["view_id"] = uuid4().hex
    elif fault == "revision":
        state["revision"] = 17
    elif fault == "focus":
        state["focused_pane"] = "tertiary"
    elif fault == "destination":
        state["additional_panes"]["quaternary"]["scope"] = third
    else:
        state["additional_panes"]["quaternary"]["scope"] = {**fourth, "temporary": False}
    action = await complete(client, source, run, params, result)
    assert not action["succeeded"] and not action["verified"]
    assert action["error"] == "screen_operation_unconfirmed"
    assert action["effect_status"] == "unknown"
    assert second["session_id"] not in json.dumps([action, model.replies])
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


@pytest.mark.parametrize("problem", [
    "fifth", "wrong_slot", "wrong_scope", "wrong_dock", "missing_focus", "private_text",
    "downgrade", "wrong_window", "archived_reference", "still_open",
])
async def test_extra_panel_ack_fails_closed_without_disclosing_contents(screen_service, problem):
    _, client, model, _ = screen_service
    ref, other = await session(client), await session(client, temporary=True)
    args = (change("close_pane", pane="tertiary") if problem == "still_open" else
            change("split_right", pane="tertiary", **target(other)))
    run, card = await begin(client, model, ref, args)
    params = await dispatch(client, ref, card)
    extra = {"tertiary": {"scope": other, "split": "right"}}
    state = layout(ref, revision=2, additional_panes=extra, focused_pane="tertiary")
    result = multipane_receipt(args, state)
    if problem == "fifth":
        extra["fifth"] = {"scope": ref, "split": "down"}
    elif problem == "wrong_slot":
        result["pane"] = "quaternary"
    elif problem == "wrong_scope":
        extra["tertiary"]["scope"] = ref
    elif problem == "wrong_dock":
        extra["tertiary"]["split"] = "down"
    elif problem == "missing_focus":
        state["focused_pane"] = "quaternary"
    elif problem == "private_text":
        extra["tertiary"]["title"] = "PRIVATE PANEL 8940"
    elif problem == "downgrade":
        result = receipt(args, layout(ref, revision=2, secondary=other, split="right"))
    elif problem == "wrong_window":
        state["view_id"] = uuid4().hex
    elif problem == "archived_reference":
        archived = await session(client)
        await client.call("sessions.update", {**archived, "archived": True})
        extra["quaternary"] = {"scope": archived, "split": "down"}
    action = await complete(client, ref, run, params, result)
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert action["error"] == "screen_operation_unconfirmed"
    assert "PRIVATE PANEL" not in json.dumps(model.replies)
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


@pytest.mark.parametrize("surface,placement", [
    ("dashboard", "down"), ("projects", "right"), ("memory", "expanded"),
    ("mcp", "down"), ("plugins", "expanded"), ("telegram", "right"),
])
async def test_inspector_discloses_only_layout_after_fresh_approval(
        screen_service, surface, placement):
    _, client, model, _ = screen_service
    ref = await session(client)
    for revision, verb in enumerate(("show_surface", "hide_surface"), start=1):
        show = verb == "show_surface"
        args = change(verb, revision, surface=surface, **({"placement": placement} if show else {}))
        run_id, card = await begin(client, model, ref, args)
        assert card["arguments"] == args
        assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
        params = await dispatch(client, ref, card)
        state = layout(ref, revision=revision + 1, additional_panes={},
                       surface=surface if show else None, placement=placement if show else None)
        result = {**receipt(args, state), "schema": "jarvis.screen.v3", "pane": None}
        action = await complete(client, ref, run_id, params, result)
        assert action["verified"] and action["succeeded"]
        assert json.loads(action["output"]) == {"action": verb}


@pytest.mark.parametrize("fault", ["old", "position", "wrong", "missing", "content", "other"])
async def test_inspector_does_not_trust_mismatched_native_ack(screen_service, fault):
    _, client, model, _ = screen_service
    ref = await session(client)
    args = (change("hide_surface", surface="memory") if fault == "other"
            else change("show_surface", surface="memory", placement="down"))
    run_id, card = await begin(client, model, ref, args)
    params = await dispatch(client, ref, card)
    state = layout(ref, revision=2, additional_panes={}, surface="memory", placement="down")
    result = {**receipt(args, state), "schema": "jarvis.screen.v3", "pane": None}
    if fault == "old":
        result["schema"] = "jarvis.screen.v2"
        state.pop("placement")
    elif fault == "position":
        state["placement"] = "expanded"
    elif fault in {"other", "wrong"}:
        state["surface"] = "telegram"
    elif fault == "missing":
        state.pop("placement")
    else:
        state["content"] = "INERT INSPECTOR MARKER 7231"
    action = await complete(client, ref, run_id, params, result)
    assert not action["succeeded"] and action["effect_status"] == "unknown"
    assert "INERT INSPECTOR" not in json.dumps(model.replies)


@pytest.mark.parametrize("fault", [None, "wrong", "missing", "old", "unsolicited", "closed"])
async def test_screen_requires_the_exact_live_portal_at_ack(screen_service, fault):
    _, client, model, _ = screen_service
    ref = await session(client)
    row = await opened(client, ref, 8123, websocket=True)
    other = await opened(client, ref, 8123)
    _, path = await link(client, ref, row)
    args = change("show_surface", surface="portal", placement="down")
    if fault != "unsolicited":
        args["portal_id"] = row["portal_id"]
    run_id, card = await begin(client, model, ref, args)
    assert card["arguments"] == args
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
    params = await dispatch(client, ref, card)
    state = layout(ref, revision=2, additional_panes={}, surface="portal", placement="down",
                   portal_id=row["portal_id"])
    result = {**receipt(args, state), "schema": "jarvis.screen.v4", "pane": None}
    if fault == "wrong":
        state["portal_id"] = other["portal_id"]
    elif fault in {"old", "missing"}:
        del state["portal_id"]
        if fault == "old":
            result["schema"] = "jarvis.screen.v3"
    elif fault == "closed":
        ticket = await review(client, ref, {"action": "close", "portal_id": row["portal_id"]})
        assert (await decide(client, ref, ticket))["closed"]
    action = await complete(client, ref, run_id, params, result)
    if fault is None:
        assert action["verified"] and action["succeeded"]
        assert row["portal_id"] in json.dumps(model.replies)
    else:
        assert not action["succeeded"] and action["effect_status"] == "unknown"
        assert action["error"] == "screen_operation_unconfirmed"
    assert path not in json.dumps([card, action, model.replies])
    assert other["portal_id"] not in json.dumps(model.replies)
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


async def test_select_second_identical_portal_then_close_only_its_live_stream(screen_service):
    _, client, model, _ = screen_service
    ref, other = await session(client), await session(client)
    async with shared_streams() as (port, requests, sockets, ended):
        args = {"websocket": True, "label": "Emisión local compartida de prueba"}
        first = await opened(client, ref, port, **args)
        second = await opened(client, ref, port, **args)
        third = await opened(client, other, port, **args)
        message = "Identificar el segundo portal de este chat"
        model.plans[message] = [("portal_list", {})]
        run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
        [listing] = (await settled(client, ref, run))["action_receipts"]
        listed = json.loads(model.replies[-1]["contentItems"][0]["text"])["output"]
        rows = json.loads(listed)["portals"]
        assert rows == [first, second]
        assert listing["output_bytes"] > 512 and not listing["output_truncated"]
        assert listing["output"] == listed
        selected = rows[1]["portal_id"]
        args = change("show_surface", surface="portal", portal_id=selected, placement="down")
        run, card = await begin(client, model, ref, args)
        params = await dispatch(client, ref, card)
        state = layout(ref, revision=2, additional_panes={}, surface="portal", placement="down",
                       portal_id=selected)
        result = {**receipt(args, state), "schema": "jarvis.screen.v4", "pane": None}
        action = await complete(client, ref, run, params, result)
        reply = json.loads(model.replies[-1]["contentItems"][0]["text"])["output"]
        assert action["verified"] and json.loads(reply)["screen"]["portal_id"] == selected
        assert action["output_sha256"] == hashlib.sha256(reply.encode()).hexdigest()
        assert json.loads(action["output"]) == {"action": "show_surface"}
        a, b = await link(client, ref, second), await link(client, other, third)
        assert not requests
        visible = json.dumps([listing, card, action, model.replies])
        assert all(s not in visible for s in (a[1], b[1], third["portal_id"]))
        await check_stream_close(client, ref, other, [second, third], sockets, ended,
                                 remaining=[first])
        assert len(requests) == 2 and all(r.startswith(b"GET /vista HTTP/1.1") for r in requests)


@pytest.mark.parametrize("fault", ["other_chat", "closed", "before_claim"])
async def test_screen_rechecks_portal_before_window_work(screen_service, fault):
    _, client, model, _ = screen_service
    ref = await session(client)
    owner_ref = await session(client) if fault == "other_chat" else ref
    row = await opened(client, owner_ref, 8123)
    args = change("show_surface", surface="portal", portal_id=row["portal_id"])
    run_id, card = await begin(client, model, ref, args)
    close = {"action": "close", "portal_id": row["portal_id"]}
    if fault == "closed":
        ticket = await review(client, owner_ref, close)
        assert (await decide(client, owner_ref, ticket))["closed"]
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    if fault == "before_claim":
        work = await native_work(client, HOST)
        ticket = await review(client, owner_ref, close)
        assert (await decide(client, owner_ref, ticket))["closed"]
        with pytest.raises(RpcError):
            await client.call("automation.claim", native_request(HOST, work))
    [action] = (await settled(client, ref, run_id))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "known"
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


@pytest.mark.parametrize("args", [
    {"action": "status", "source_session_id": "a" * 32},
    change("split_right", target_session_id="a" * 32),
    change("split_down", revision=True),
    change("focus", pane=[]),
    change("focus", pane="fifth"),
    change("dock_right", pane="primary"),
    change("dock_down", pane="quaternary", target_session_id="a" * 32),
    change("split_down", pane="primary"),
    change("split_right", pane="tertiary", target_temporary=True),
    change("close_pane", pane="primary"),
    change("show_surface", surface="other_application"),
    change("show_surface", surface="sidebar", placement="right"),
    change("show_surface", surface="memory", placement="float"),
    change("show_surface", surface="memory", portal_id="a" * 32),
    change("show_surface", surface="portal", portal_id="A" * 32),
    change("show_surface", surface="portal", portal_id="http://127.0.0.1:8123/"),
    change("hide_surface", surface="portal", portal_id="a" * 32),
    change("hide_surface", surface="telegram", placement="expanded"),
    change("hide_surface", surface="sidebar", url="https://example.org/"),
    change("navigate", pane="primary", target_session_id="a" * 32, target_temporary=1),
])
async def test_invalid_screen_request_never_reaches_approval(screen_service, args):
    _, client, model, _ = screen_service
    ref = await session(client)
    message = "Operación inválida"
    model.plans[message] = [("screen", args)]
    run_id = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
    result = await settled(client, ref, run_id)
    assert (result["status"], result["error"]) == ("failed", "invalid_arguments")
    assert not (await client.call("approvals.list", ref))["approvals"]
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


@pytest.mark.parametrize("bad_state", ["view_id", "revision", "primary", "secondary", "split",
                                       "sidebar", "extra", "verified"])
async def test_malformed_or_wrong_screen_ack_is_unknown_and_never_replayed(screen_service,
                                                                          bad_state):
    _, client, model, _ = screen_service
    ref = await session(client)
    args = change("split_down")
    run_id, card = await begin(client, model, ref, args)
    params = await dispatch(client, ref, card)
    state = layout(ref, revision=2, split="down", secondary=ref)
    result = receipt(args, state)
    if bad_state == "verified":
        result["verified"] = False
    else:
        field, value = {
            "view_id": ("view_id", "e" * 32), "revision": ("revision", 3),
            "primary": ("primary", {"session_id": "a" * 32, "temporary": False}),
            "secondary": ("secondary", None), "split": ("split", "right"),
            "sidebar": ("sidebar_visible", 1), "extra": ("private", "MARKER SYNTHETIC 7319"),
        }[bad_state]
        state[field] = value
    action = await complete(client, ref, run_id, params, result)
    assert action["effect_status"] == "unknown" and not action["succeeded"]
    assert action["error"] == "screen_operation_unconfirmed"
    assert "MARKER SYNTHETIC" not in json.dumps(model.replies)
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


async def test_native_rejects_stale_view_without_effect_or_automatic_retry(screen_service):
    _, client, model, _ = screen_service
    ref = await session(client)
    args = change("show_surface", surface="portal")
    run_id, card = await begin(client, model, ref, args)
    params = await dispatch(client, ref, card)
    result = {"schema": "jarvis.screen.v1", "succeeded": False, "verified": False,
              "effect_status": "known", "error": "screen_context_changed"}
    action = await complete(client, ref, run_id, params, result)
    assert action["effect_status"] == "known" and not action["succeeded"]
    assert action["error"] == "screen_context_changed"
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


@pytest.mark.parametrize("retire", ["delete", "archive"])
async def test_retired_destination_cannot_be_claimed_by_the_worker(screen_service, retire):
    _, client, model, _ = screen_service
    ref, other = await session(client), await session(client)
    run_id, card = await begin(client, model, ref, change("navigate", pane="primary",
                                                         **target(other)))
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    work = await native_work(client, HOST)
    if retire == "delete":
        await client.call("sessions.delete", other)
    else:
        await client.call("sessions.update", {**other, "archived": True})
    with pytest.raises(RpcError):
        await client.call("automation.claim", native_request(HOST, work))
    [action] = (await settled(client, ref, run_id))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "known"


@pytest.mark.parametrize("private_slot", ["navigation_target", "background_pane"])
async def test_navigation_rejects_another_owners_private_chat(screen_service, private_slot):
    _, client, model, root = screen_service
    await client.call("product.initialize", {})
    ref = await session(client)
    identity = ClientIdentity.generate()
    await admit(client, identity)
    workspace = root / "other-owner-workspace"
    workspace.mkdir(mode=0o700)
    async with LocalRpcClient(root / "profile", identity=identity) as other:
        await other.call("product.initialize", {
            "workspace_path": str(workspace), "workspace_name": "Trabajo de otro dueño",
        })
        private = await session(other)
        assert (await other.call("sessions.messages", private))["messages"] == []
        with pytest.raises(RpcError):
            await client.call("sessions.messages", private)

        if private_slot == "navigation_target":
            args = change("navigate", pane="primary", **target(private))
            run_id, card = await begin(client, model, ref, args)
            assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
            [action] = (await settled(client, ref, run_id))["action_receipts"]
            assert action["error"] == "screen_context_unavailable"
            assert not action["succeeded"] and action["effect_status"] == "known"
        else:
            # Even a valid navigation must not disclose an unrelated private pane.
            second, third = await session(client), await session(client)
            args = change("navigate", pane="secondary", **target(second))
            run_id, card = await begin(client, model, ref, args)
            params = await dispatch(client, ref, card)
            result = four_pane_receipt(args, ref, second, third, private,
                                       revision=2, focused="secondary")
            action = await complete(client, ref, run_id, params, result)
            assert action["error"] == "screen_operation_unconfirmed"
            assert not action["succeeded"] and action["effect_status"] == "unknown"
            assert private["session_id"] not in json.dumps([action, model.replies])
        assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
        assert (await other.call("sessions.messages", private))["messages"] == []


async def test_screen_denial_and_cancellation_never_dispatch(screen_service):
    _, client, model, _ = screen_service
    ref = await session(client)
    run_id, card = await begin(client, model, ref, {"action": "status"})
    assert (await client.call("approvals.decide", choice(ref, card, allow=False)))["accepted"]
    assert (await settled(client, ref, run_id))["error"] == "approval_denied"
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]
    run_id, card = await begin(client, model, ref, change("hide_surface", surface="sidebar"))
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    work = await native_work(client, HOST)
    assert (await client.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
    with pytest.raises(RpcError):
        await client.call("automation.claim", native_request(HOST, work))
    assert (await settled(client, ref, run_id))["status"] == "cancelled"


async def test_only_the_attached_owner_is_offered_screen_and_can_poll(screen_service):
    _, client, model, root = screen_service
    identity = ClientIdentity.generate()
    await admit(client, identity)
    owner_ref = await session(client)
    owner_run, card = await begin(client, model, owner_ref, {"action": "status"})
    async with LocalRpcClient(root / "profile", identity=identity) as other:
        ref = await session(other)
        assert not (await other.call("approvals.list", owner_ref))["approvals"]
        with pytest.raises(RpcError) as error:
            await other.call("approvals.decide", choice(owner_ref, card))
        assert error.value.code == -32003
        with pytest.raises(RpcError):
            await other.call("automation.poll", {"host_id": HOST})
        message = "Cliente diferente"
        model.plans[message] = [("screen", {"action": "status"})]
        run_id = (await other.call("runs.start", {**ref, "message": message}))["run_id"]
        result = await settled(other, ref, run_id)
        assert result["status"] == "failed" and not result["action_receipts"]
    assert (await client.call("approvals.decide", choice(owner_ref, card, allow=False)))["accepted"]
    assert (await settled(client, owner_ref, owner_run))["error"] == "approval_denied"
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


async def test_reconnecting_the_worker_invalidates_old_status_approval(screen_service):
    _, client, model, _ = screen_service
    ref = await session(client)
    run_id, card = await begin(client, model, ref, {"action": "status"})
    await client.call("automation.detach", {"host_id": HOST, "cleanup_confirmed": True})
    await client.call("automation.attach", {"host_id": HOST, "capabilities": ["screen"]})
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    [action] = (await settled(client, ref, run_id))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "known"
    assert not (await client.call("automation.poll", {"host_id": HOST}))["tasks"]


async def test_revocation_after_claim_blocks_the_final_native_check(screen_service):
    _, client, model, _ = screen_service
    ref = await session(client)
    run_id, card = await begin(client, model, ref, change("split_right"))
    params = await dispatch(client, ref, card)
    await client.call("approvals.revoke", ref)
    with pytest.raises(RpcError):
        await client.call("automation.check", params)
    await client.call("automation.complete", {
        **params, "result": {"succeeded": False, "verified": False,
                              "effect_status": "unknown", "error": "screen_context_changed"},
    })
    async with asyncio.timeout(4):
        [action] = (await settled(client, ref, run_id))["action_receipts"]
    assert not action["succeeded"] and action["effect_status"] == "unknown"
