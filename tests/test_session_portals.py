"""Signed IPC and model approvals over actual synthetic loopback HTTP services."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import pytest
from test_pdf_tools import choice, pending
from test_portal_transport import MARKER, fetch, request, response
from test_portal_transport import service as upstream
from test_portal_websocket import handshake
from test_service import session, settled
from test_service_media import admit
from test_service_media import media_service as media_service

from jarvis_core import session_portals
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.portal_tools import PORTAL_RECEIPT_BYTES
from jarvis_core.portal_transport import PortalListener, PortalTransportError
from jarvis_core.protocol import LocalRpcClient, RpcError
from jarvis_core.workspace import WorkspaceError


def open_args(port, **options):
    return {"action": "open", "label": "Vista sintética", "target_port": port,
            "path": "/vista", "ttl_seconds": 300, **options}


async def review(client, ref, args):
    return (await client.call("portal.review", {**ref, **args}))["review"]


async def decide(client, ref, ticket, allow=True, **overrides):
    return await client.call("portal.decide", {
        **ref, "review_id": ticket["review_id"], "digest": ticket["digest"],
        "allow": allow, **overrides,
    })


async def opened(client, ref, port, **options):
    ticket = await review(client, ref, open_args(port, **options))
    return (await decide(client, ref, ticket))["portal"]


async def link(client, ref, row):
    result = await client.call("portal.link", {**ref, "portal_id": row["portal_id"]})
    assert result["portal"] == row
    parts = urlsplit(result["url"])
    assert parts.scheme == "http" and parts.hostname == "127.0.0.1"
    return parts.port, parts.path


async def read_portal(address):
    port, path = address
    return await fetch(port, request(port, route=path))


@pytest.mark.parametrize("temporary", [False, True])
async def test_portal_is_exact_review_then_explicit_private_link(media_service, temporary):
    core, client, _, root = media_service
    await client.call("product.initialize", {"temporary": temporary})
    ref = await session(client, temporary=temporary)
    other = await session(client)
    async with upstream(response()) as (port, requests):
        args = open_args(port)
        ticket = await review(client, ref, args)
        assert ticket["target"] == {key: args[key] for key in args if key != "action"}
        assert not core.portals.blockers and not requests
        with pytest.raises(RpcError):
            await decide(client, other, ticket)
        ticket = await review(client, ref, args)
        with pytest.raises(RpcError):
            await decide(client, ref, ticket, digest="0" * 64)
        assert not core.portals.blockers and not requests
        ticket = await review(client, ref, args)
        assert await decide(client, ref, ticket, False) == {"denied": True}
        with pytest.raises(RpcError):
            await decide(client, ref, ticket)
        row = await opened(client, ref, port)
        assert not requests  # Allocation is independent from upstream reachability.
        assert (await client.call("portal.list", ref))["portals"] == [row]
        assert not (await client.call("portal.list", other))["portals"]
        with pytest.raises(RpcError):
            await link(client, other, row)
        address = await link(client, ref, row)
        assert MARKER in await read_portal(address)
        assert len(requests) == 1 and requests[0].startswith(b"GET /vista HTTP/1.1\r\n")
        token = address[1].split("/")[-1].encode()
        assert token not in json.dumps(row).encode()
        assert not any(token in file.read_bytes() for file in root.rglob("*") if file.is_file())
        close = await review(client, ref, {"action": "close", "portal_id": row["portal_id"]})
        assert close["portal"] == row
        assert await decide(client, ref, close, False) == {"denied": True}
        assert MARKER in await read_portal(address)
        close = await review(client, ref, {"action": "close", "portal_id": row["portal_id"]})
        assert await decide(client, ref, close) == {"closed": True, "portal_id": row["portal_id"]}
        assert not core.portals.blockers
        with pytest.raises(OSError):
            await read_portal(address)
        assert MARKER in await fetch(port)  # Closing a portal keeps the service running.


@pytest.mark.parametrize("changes", [
    {"target_port": 80}, {"target_port": True}, {"path": "//localhost/control"},
    {"path": "/vista?privado=1"}, {"ttl_seconds": 14}, {"ttl_seconds": 901},
    {"label": " "}, {"label": "\u200foculto"}, {"label": "á" * 61}, {"host": "example.org"},
    {"subresources": []}, {"subresources": None}, {"subresources": "/a.css"},
    {"subresources": [True]}, {"subresources": ["/a.js"]}, {"subresources": ["/a.svg"]},
    {"subresources": ["/a.css", "/a.css"]}, {"subresources": ["/a.png#x"]},
    {"subresources": ["/a/../secret.css"]}, {"subresources": ["/b%2Fa.jpg"]},
    {"subresources": ["http://127.0.0.1:8123/a.css"]}, {"subresources": ["//other/a.png"]},
    {"subresources": ["/a.png?token=x"]}, {"subresources": ["/" + "a" * 156 + ".jpg"]},
    {"subresources": [f"/{n}.png" for n in range(9)]},
    {"path": "/a.png", "subresources": ["/a.png"]},
    {"redirects": []}, {"redirects": None}, {"redirects": [True]}, {"redirects": "/end"},
    {"redirects": ["/vista"]}, {"redirects": ["/a", "/a"]}, {"redirects": ["../end"]},
    {"redirects": ["/end?token=x"]}, {"redirects": ["http://127.0.0.1:8123/end"]},
    {"redirects": ["/a.css"], "subresources": ["/a.css"]},
    {"websocket": False}, {"websocket": 1}, {"websocket": "true"}, {"websocket": None},
    {"websocket": True, "redirects": ["/final"]},
    {"websocket": True, "subresources": ["/app.css"]},
    {"redirects": ["/" + "x" * 160]}, {"redirects": [f"/{n}" for n in range(5)]},
])
async def test_invalid_target_fails_before_review_or_listener(media_service, changes):
    core, client, _, _ = media_service
    ref = await session(client)
    with pytest.raises(RpcError) as error:
        await review(client, ref, open_args(8123, **changes))
    assert error.value.code == -32602
    assert not core.portals.blockers and not core.portals._reviews


async def test_websocket_requires_its_own_review_and_never_downgrades_to_http(media_service):
    core, client, model, _ = media_service
    ref, other = await session(client), await session(client)
    async with upstream(response()) as (port, requests):
        args = open_args(port, websocket=True)
        ticket = await review(client, ref, args)
        assert ticket["target"]["websocket"] is True
        assert await decide(client, ref, ticket, False) == {"denied": True}
        assert not core.portals.blockers and not requests
        run_id, card = await pending(client, model, ref, "portal", args, "Vista de texto en vivo")
        assert card["arguments"] == args
        assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
        [receipt] = (await settled(client, ref, run_id))["action_receipts"]
        row = json.loads(receipt["output"])["portal"]
        assert row["websocket"] is True
        assert (await client.call("portal.list", ref))["portals"] == [row]
        assert not (await client.call("portal.list", other))["portals"]
        address = await link(client, ref, row)
        assert address[1] not in json.dumps(model.replies) and not requests
        assert MARKER not in await read_portal(address)
        assert len(requests) == 1 and b"upgrade: websocket" in requests[0].lower()
        ticket = await review(client, ref, {"action": "close", "portal_id": row["portal_id"]})
        assert ticket["portal"] == row
        assert (await decide(client, ref, ticket))["closed"]


@asynccontextmanager
async def shared_streams():
    sockets = []
    ended = [asyncio.Event(), asyncio.Event()]

    async def stream(reader, writer):
        index = len(sockets)
        sockets.append(writer)
        writer.write(handshake(requests[index]) + b"\x81\x01" + bytes([65 + index]))
        await writer.drain()
        if await reader.read() == b"":
            ended[index].set()

    async with upstream(stream) as (port, requests), asyncio.timeout(8):
        yield port, requests, sockets, ended


async def check_stream_close(client, first, second, rows, sockets, ended, *, remaining=None):
    readers, writers = [], []
    try:
        for ref, row, marker in zip((first, second), rows, (b"A\n", b"B\n"), strict=True):
            local, path = await link(client, ref, row)
            reader, writer = await asyncio.open_connection("127.0.0.1", local)
            readers.append(reader)
            writers.append(writer)
            writer.write(request(local, route=path))
            await writer.drain()
            assert b"200 OK" in await reader.readuntil(b"\r\n\r\n")
            assert await reader.readline() == marker
        close = {"action": "close", "portal_id": rows[0]["portal_id"]}
        with pytest.raises(RpcError):
            await review(client, second, close)
        assert (await decide(client, first, await review(client, first, close)))["closed"]
        await ended[0].wait()
        assert await readers[0].read() == b"" and not ended[1].is_set()
        sockets[1].write(b"\x81\x05SIGUE")
        await sockets[1].drain()
        assert await readers[1].readline() == b"SIGUE\n"
        assert (await client.call("portal.list", first))["portals"] == (remaining or [])
        assert (await client.call("portal.list", second))["portals"] == [rows[1]]
    finally:
        for writer in writers:
            writer.close()
            await writer.wait_closed()


async def test_closing_one_stream_preserves_the_other_chat_on_the_same_endpoint(media_service):
    _, client, _, _ = media_service
    await client.call("product.initialize", {})
    first, second = await session(client), await session(client)
    async with shared_streams() as (port, requests, sockets, ended):
        rows = [await opened(client, ref, port, websocket=True) for ref in (first, second)]
        assert not requests
        await check_stream_close(client, first, second, rows, sockets, ended)
        assert len(requests) == 2


async def test_asset_review_rejects_changes_denial_and_other_chat(media_service):
    core, client, _, _ = media_service
    ref, other = await session(client), await session(client)
    document = b'<link rel="stylesheet" href="/qa.css">'
    css = b"h1 { color: blue }"
    pages = {"/vista": response(document, media_type="text/html"),
             "/qa.css": response(css, media_type="text/css")}
    async with upstream(pages) as (port, requests):
        args = open_args(port, subresources=["/qa.css"])
        ticket = await review(client, ref, args)
        assert ticket["target"]["subresources"] == ["/qa.css"]
        with pytest.raises(RpcError):
            await decide(client, ref, ticket, subresources=["/other.css"])
        # A failed mutation advances the profile generation. Obtain a current
        # ticket so each boundary is exercised independently.
        ticket = await review(client, ref, args)
        with pytest.raises(RpcError):
            await decide(client, other, ticket)
        ticket = await review(client, ref, args)
        assert await decide(client, ref, ticket, False) == {"denied": True}
        assert not core.portals.blockers and not requests
        row = await opened(client, ref, port, subresources=["/qa.css"])
        assert row["subresources"] == ["/qa.css"]
        assert not (await client.call("portal.list", other))["portals"]
        with pytest.raises(RpcError):
            await link(client, other, row)
        own = await opened(client, other, port, subresources=["/unused.css"])
        assert css in await read_portal(await link(client, ref, row))
        assert css not in await read_portal(await link(client, other, own))
        assert [item.split()[1] for item in requests] == [b"/vista", b"/qa.css", b"/vista"]


async def test_redirect_order_bound_to_review_and_exact_chat(media_service):
    core, client, _, _ = media_service
    ref, other = await session(client), await session(client)
    chain = ["/inicio", "/final"]
    pages = {"/vista": response(status="302 Found", headers=("Location: /inicio",)),
             "/inicio": response(status="302 Found", headers=("Location: /final",)),
             "/final": response()}
    async with upstream(pages) as (port, requests):
        args = open_args(port, redirects=chain)
        ticket = await review(client, ref, args)
        assert ticket["target"]["redirects"] == chain
        with pytest.raises(RpcError):
            await decide(client, ref, ticket, redirects=chain[::-1])
        ticket = await review(client, ref, args)
        assert await decide(client, ref, ticket, False) == {"denied": True}
        assert not core.portals.blockers and not requests
        row = await opened(client, ref, port, redirects=chain)
        assert row["redirects"] == chain and not requests
        assert (await client.call("portal.list", ref))["portals"] == [row]
        assert not (await client.call("portal.list", other))["portals"]
        with pytest.raises(RpcError):
            await link(client, other, row)
        assert MARKER in await read_portal(await link(client, ref, row))
        second = await opened(client, other, port, redirects=chain[::-1])
        assert b"502 Bad Gateway" in await read_portal(await link(client, other, second))
        assert [item.split()[1] for item in requests] == [
            b"/vista", b"/inicio", b"/final", b"/vista",
        ]
        close = await review(client, ref, {"action": "close", "portal_id": row["portal_id"]})
        assert close["portal"]["redirects"] == chain
        assert (await decide(client, ref, close))["closed"]


@pytest.mark.parametrize("step", ["document", "asset", "redirect"])
async def test_portal_expires_during_read_without_stopping_other_chat(
    media_service, monkeypatch, step,
):
    core, client, _, _ = media_service
    monkeypatch.setattr(session_portals, "PORTAL_MIN_TTL", 2)
    ref, other = await session(client), await session(client, temporary=True)
    entered, disconnected = asyncio.Event(), asyncio.Event()

    async def blocked(reader, writer):
        if step != "document" and len(requests) == 1:
            if step == "asset":
                writer.write(response(b'<img src="/pending.png">', media_type="text/html"))
            else:
                writer.write(response(status="302 Found", headers=("Location: /second",)))
            await writer.drain()
            return
        entered.set()
        assert await reader.read() == b""
        disconnected.set()

    async with upstream(blocked) as (port, requests), upstream(response()) as (other_port, _):
        resources = {"asset": {"subresources": ["/pending.png"]},
                     "redirect": {"redirects": ["/second", "/final"]}}.get(step, {})
        row = await opened(client, ref, port, ttl_seconds=2, **resources)
        address = await link(client, ref, row)
        survivor = await opened(client, other, other_port)
        survivor_address = await link(client, other, survivor)
        active_read = asyncio.create_task(read_portal(address))
        async with asyncio.timeout(5):
            await entered.wait()
            assert await active_read == b""
            await disconnected.wait()
        assert len(requests) == (1 if step == "document" else 2)
        assert not (await client.call("portal.list", ref))["portals"]
        with pytest.raises(RpcError):
            await link(client, ref, row)
        with pytest.raises(OSError):
            await read_portal(address)
        assert MARKER in await read_portal(survivor_address)
        assert row["portal_id"] not in core.portals._entries


async def test_only_originating_chat_can_close_an_active_read(media_service):
    _, client, _, _ = media_service
    await client.call("product.initialize", {"temporary": False})
    ref, other = await session(client), await session(client)
    entered, disconnected = asyncio.Event(), asyncio.Event()
    other_marker = b"Vista independiente del segundo chat"

    async def partial(reader, writer):
        if entered.is_set():
            writer.write(response())
            await writer.drain()
            return
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 500\r\n\r\n"
                     + MARKER)
        await writer.drain()
        entered.set()
        assert await reader.read() == b""
        disconnected.set()

    async with (upstream(partial) as (port, requests),
                upstream(response(other_marker)) as (other_port, other_requests)):
        row = await opened(client, ref, port)
        address = await link(client, ref, row)
        survivor = await opened(client, other, other_port, path="/independiente")
        survivor_address = await link(client, other, survivor)
        active_read = asyncio.create_task(read_portal(address))
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                args = {"action": "close", "portal_id": row["portal_id"]}
                with pytest.raises(RpcError) as foreign_review:
                    await review(client, other, args)
                assert foreign_review.value.code == -32011
                ticket = await review(client, ref, args)
                with pytest.raises(RpcError) as foreign_decision:
                    await decide(client, other, ticket)
                assert foreign_decision.value.code == -32011
                # Even a rejected mutating RPC advances the profile generation.
                with pytest.raises(RpcError, match="profile_generation_stale") as stale:
                    await decide(client, ref, ticket)
                assert stale.value.code == -32037
                assert (await client.call("portal.list", ref))["portals"] == [row]
                assert not active_read.done() and not disconnected.is_set()
                ticket = await review(client, ref, args)
                assert await decide(client, ref, ticket) == {
                    "closed": True, "portal_id": row["portal_id"],
                }
                assert await active_read == b""
                await disconnected.wait()
        finally:
            active_read.cancel()
            await asyncio.gather(active_read, return_exceptions=True)
        assert not (await client.call("portal.list", ref))["portals"]
        assert (await client.call("portal.list", other))["portals"] == [survivor]
        with pytest.raises(OSError):
            await read_portal(address)
        assert MARKER in await fetch(port, request(port, route="/control"))
        assert other_marker in await read_portal(survivor_address)
        assert [payload.split(b"\r\n", 1)[0] for payload in requests] == [
            b"GET /vista HTTP/1.1", b"GET /control HTTP/1.1",
        ]
        assert [payload.split(b"\r\n", 1)[0] for payload in other_requests] == [
            b"GET /independiente HTTP/1.1",
        ]


@pytest.mark.parametrize("operation", ["archive", "delete", "revoke", "shutdown"])
async def test_session_or_owner_retirement_cuts_access(media_service, operation):
    core, admin, _, root = media_service
    ref = await session(admin)
    async with upstream(response()) as (port, _):
        if operation == "revoke":
            identity = ClientIdentity.generate()
            await admit(admin, identity)
            async with LocalRpcClient(root / "profile", identity=identity) as owner:
                row = await opened(owner, ref, port)
                address = await link(owner, ref, row)
                assert not (await admin.call("portal.list", ref))["portals"]
                with pytest.raises(RpcError):
                    await link(admin, ref, row)
                await admin.call("clients.revoke", {"client_id": identity.client_id,
                                                   "expected_revision": 2})
        else:
            row = await opened(admin, ref, port)
            address = await link(admin, ref, row)
            if operation == "archive":
                await admin.call("sessions.update", {**ref, "archived": True})
            elif operation == "delete":
                await admin.call("sessions.delete", ref)
            else:
                await core.aclose()
        with pytest.raises(OSError):
            await read_portal(address)
        assert MARKER in await fetch(port)


async def test_portal_capacity_and_no_targeting_another_link(media_service):
    core, client, _, _ = media_service
    ref, other = await session(client), await session(client)
    async with upstream(response()) as (port, _):
        row = await opened(client, ref, port)
        address = await link(client, ref, row)
        ticket = await review(client, other, open_args(address[0], path=address[1]))
        with pytest.raises(RpcError):
            await decide(client, other, ticket)
        assert not (await client.call("portal.list", other))["portals"]
        for _ in range(3):
            await opened(client, ref, port)
        ticket = await review(client, ref, open_args(port))
        with pytest.raises(RpcError):
            await decide(client, ref, ticket)
        assert len(core.portals._entries) == 4
        assert MARKER in await read_portal(address)


async def test_binding_change_retires_the_link_before_egress(media_service, monkeypatch):
    core, client, _, _ = media_service
    ref = await session(client)
    async with upstream(response()) as (port, requests):
        row = await opened(client, ref, port)
        address = await link(client, ref, row)

        def changed():
            raise WorkspaceError("workspace_identity_changed")

        monkeypatch.setattr(core, "_assert_workspace_current", changed)
        assert await read_portal(address) == b""
        async with asyncio.timeout(3):
            while core.portals.blockers:
                await asyncio.sleep(0.002)
        assert not requests
        with pytest.raises(OSError):
            await read_portal(address)


async def test_read_client_cannot_use_any_portal_endpoint(media_service):
    _, admin, _, root = media_service
    ref = await session(admin)
    identity = ClientIdentity.generate()
    ticket = await admin.call("clients.review", {
        "public_key": identity.public_key, "scope": "read", "expected_revision": 1,
    })
    await admin.call("clients.admit", {key: ticket[key] for key in ("review_id", "review_digest")})
    async with LocalRpcClient(root / "profile", identity=identity) as reader:
        assert await reader.call("sessions.list")
        for method, fields in (
            ("portal.list", {}),
            ("portal.link", {"portal_id": "0" * 32}),
            ("portal.review", open_args(8123)),
            ("portal.decide", {"review_id": "0" * 32, "digest": "0" * 64, "allow": True}),
        ):
            with pytest.raises(RpcError) as error:
                await reader.call(method, {**ref, **fields})
            assert error.value.code == -32003


async def test_model_needs_fresh_approval_and_never_receives_the_link(media_service):
    core, client, model, _ = media_service
    ref = await session(client)
    async with upstream(response()) as (port, requests):
        run_id, card = await pending(client, model, ref, "portal", open_args(port),
                                     "Abrir enlace de prueba")
        assert not core.portals.blockers and not requests
        for remember in ("session", "always"):
            with pytest.raises(RpcError):
                await client.call("approvals.decide", choice(ref, card, remember=remember))
        assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
        result = await settled(client, ref, run_id)
        [receipt] = result["action_receipts"]
        payload = json.loads(receipt["output"])
        row = payload["portal"]
        assert receipt["succeeded"] and payload["reachability"] == "not_checked"
        address = await link(client, ref, row)
        assert address[1] not in json.dumps(result) and address[1] not in json.dumps(model.replies)
        model.plans["Listar portales"] = [("portal_list", {})]
        run_id = (await client.call("runs.start", {**ref, "message": "Listar portales"}))["run_id"]
        [receipt] = (await settled(client, ref, run_id))["action_receipts"]
        assert json.loads(receipt["output"]) == {"portals": [row]}
        assert MARKER in await read_portal(address)
        run_id, card = await pending(client, model, ref, "portal",
                                     {"action": "close", "portal_id": row["portal_id"]},
                                     "Cerrar enlace de prueba")
        assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
        [receipt] = (await settled(client, ref, run_id))["action_receipts"]
        assert json.loads(receipt["output"]) == {"closed": True, "portal_id": row["portal_id"]}
        with pytest.raises(OSError):
            await read_portal(address)


async def test_maximum_portals_keep_all_ids_and_the_exact_full_list_hash(media_service):
    _, client, model, _ = media_service
    ref = await session(client)
    async with upstream(response()) as (port, requests):
        options = {
            "label": "🟢" * 30, "path": "/" + "a" * 1023,
            "redirects": [f"/{n}" + "r" * 158 for n in range(4)],
            "subresources": [f"/{n}" + "x" * 154 + ".css" for n in range(8)],
        }
        run, card = await pending(client, model, ref, "portal", open_args(port, **options),
                                  "Abrir un destino con todos los recursos")
        assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
        [opening] = (await settled(client, ref, run))["action_receipts"]
        assert opening["succeeded"] and not opening["output_truncated"]
        first = json.loads(opening["output"])["portal"]
        assert all(first[key] == value for key, value in options.items())
        rows = [first] + [await opened(client, ref, port, **options) for _ in range(3)]
        message = "Revisar los cuatro destinos"
        model.plans[message] = [("portal_list", {})]
        run = (await client.call("runs.start", {**ref, "message": message}))["run_id"]
        [listing] = (await settled(client, ref, run))["action_receipts"]
        raw = json.loads(model.replies[-1]["contentItems"][0]["text"])["output"].encode()
        assert json.loads(raw) == {"portals": rows}
        assert listing["output_bytes"] == len(raw) > PORTAL_RECEIPT_BYTES
        assert listing["output_sha256"] == hashlib.sha256(raw).hexdigest()
        assert listing["output_truncated"]
        assert len(listing["output"].encode()) <= PORTAL_RECEIPT_BYTES
        assert json.loads(listing["output"]) == {"portal_ids": [row["portal_id"] for row in rows]}
        assert not requests


@pytest.mark.parametrize("redirect", [False, True])
async def test_model_approval_covers_explicit_routes_and_omits_private_url(media_service, redirect):
    _, client, model, _ = media_service
    ref = await session(client)
    document = response(b"<p>QA</p>", media_type="text/html")
    pages = {"/vista": response(status="307 Redirect", headers=("Location: /final",)),
             "/final": document}
    async with upstream(pages if redirect else document) as (port, requests):
        args = open_args(port, subresources=["/app.css", "/banner.jpeg"])
        if redirect:
            args["redirects"] = ["/final"]
        run_id, card = await pending(client, model, ref, "portal", args, "Abrir vista estática")
        assert card["arguments"] == args
        assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
        [receipt] = (await settled(client, ref, run_id))["action_receipts"]
        assert receipt["succeeded"], receipt.get("error")
        row = json.loads(receipt["output"])["portal"]
        assert row["subresources"] == args["subresources"]
        assert row.get("redirects") == args.get("redirects")
        address = await link(client, ref, row)
        assert not requests and address[1] not in receipt["output"]
        assert b"<p>QA</p>" in await read_portal(address)
        assert len(requests) == (2 if redirect else 1)


async def test_cancelled_model_allocation_never_leaves_a_listener(media_service, monkeypatch):
    core, client, model, _ = media_service
    ref = await session(client)
    entered, stopped = asyncio.Event(), asyncio.Event()

    async def delayed(**kwargs):
        kwargs["guard"]()
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(PortalListener, "start", delayed)
    run_id, card = await pending(client, model, ref, "portal", open_args(8123))
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    async with asyncio.timeout(5):
        await entered.wait()
        assert (await client.call("runs.cancel", {**ref, "run_id": run_id}))["accepted"]
        await stopped.wait()
    assert (await settled(client, ref, run_id))["status"] == "cancelled"
    assert not core.portals.blockers and not (await client.call("portal.list", ref))["portals"]


async def test_unconfirmed_startup_cleanup_is_retained_and_never_published(
    media_service, monkeypatch
):
    core, client, model, _ = media_service
    ref = await session(client)

    class PartialListener:
        port = 8472
        revoked = False
        close_attempts = 0

        def revoke(self):
            self.revoked = True

        async def aclose(self):
            self.close_attempts += 1
            if self.close_attempts == 1:
                raise PortalTransportError("portal_cleanup_incomplete")

    listener = PartialListener()

    async def failed(**_):
        raise PortalTransportError("portal_cleanup_incomplete", listener=listener)

    monkeypatch.setattr(PortalListener, "start", failed)
    run_id, card = await pending(client, model, ref, "portal", open_args(8123))
    assert (await client.call("approvals.decide", choice(ref, card)))["accepted"]
    [receipt] = (await settled(client, ref, run_id))["action_receipts"]
    assert receipt["effect_status"] == "unknown" and not receipt["succeeded"]
    assert listener.revoked and listener.close_attempts == 1
    assert core.portals.blockers and not (await client.call("portal.list", ref))["portals"]
    await core.portals.aclose()
    assert listener.close_attempts == 2 and not core.portals.blockers
