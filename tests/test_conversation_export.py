"""Signed native RPC, isolated real workspace and a synthetic chat provider."""

import hashlib
import os
import stat
from pathlib import Path

import pytest
from test_service_management import management as management
from test_service_management import run, session, settled
from test_service_media import imported

from jarvis_core import conversation_export
from jarvis_core.client_identity import ClientIdentity
from jarvis_core.media_attachments import AttachmentScope
from jarvis_core.protocol import LocalRpcClient, RpcError

REVIEW = "sessions.export.review"
DECIDE = "sessions.export.decide"


async def review(client, ref, name="Sesión de prueba.md"):
    return await client.call(REVIEW, {**ref, "filename": name})


def decision(ticket, allow=True):
    return {k: ticket[k] for k in (
        "session_id", "temporary", "review_id", "review_digest"
    )} | {"allow": allow}


async def selected(client, ref):
    row = await imported(client, ref, b"NO COPIAR EL CONTENIDO", name="nota.txt")
    started = await client.call("runs.start", {
        **ref, "message": "Consulta sintética", "attachment_ids": [row["attachment_id"]],
    })
    assert (await settled(client, ref, started["run_id"]))["status"] == "completed"
    return row


async def test_export_signed_real_workspace_references_and_receipt(management):
    service, client, peer, root = management
    await client.call("product.initialize", {})
    a, b = await session(client), await session(client)
    await run(client, b, "OTRO CHAT")
    row = await selected(client, a)
    draft = await imported(client, a, b"SIN ENVIAR", name="borrador.txt")
    await run(client, a, "Segundo turno")
    count = len(peer.calls)
    scope = service.profile_lease.scope
    ticket = await review(client, a)
    assert service.profile_lease.scope == scope
    path = Path(ticket["workspace"]) / ticket["filename"]
    assert path.parent == service.workspace_tools.root and root in path.parents
    assert ticket["message_count"] == 4 and ticket["attachment_count"] == 1
    assert ticket["title_sha256"] == hashlib.sha256("Chat sintético".encode()).hexdigest()
    assert not path.exists() and "Consulta sintética" not in str(ticket)
    assert "Consulta sintética" not in repr(service.exports.pending)
    receipt = await client.call(DECIDE, decision(ticket))
    assert service.profile_lease.scope.generation == scope.generation + 1
    data = path.read_bytes()
    assert receipt == {
        **{k: ticket[k] for k in (
            "filename", "workspace", "message_count", "attachment_count", "sha256", "bytes"
        )},
        "status": "exported", "operation_id": ticket["review_id"],
    }
    assert receipt["sha256"] == hashlib.sha256(data).hexdigest() and receipt["bytes"] == len(data)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.stat().st_nlink == 1
    text = data.decode()
    assert text.index("Consulta sintética") < text.index("Respuesta de prueba: Consulta sintética")
    assert text.index("Respuesta de prueba: Consulta sintética") < text.index("Segundo turno")
    assert "[Adjunto 1](#adjunto-1)" in text and "### Adjunto 1" in text
    assert "nota.txt" in text and row["sha256"] in text and row["attachment_id"] in text
    assert all(x not in text for x in (
        "OTRO CHAT", "NO COPIAR", "borrador.txt", draft["sha256"], "synthetic_", str(root)
    ))
    assert len(peer.calls) == count
    with pytest.raises(RpcError):
        await client.call(DECIDE, decision(ticket))
    assert path.read_bytes() == data


async def test_owner_can_review_legacy_chat_and_decline_only_once(management):
    service, client, _, _ = management
    ref = await session(client)
    await run(client, ref, "Legado")
    other = await session(client)
    scope = service.profile_lease.scope
    first = await review(client, ref)
    ticket = await review(client, ref, "archivo.MD")
    for invalid in (decision(first), decision(ticket) | other,
                    decision(ticket) | {"review_digest": "a" * 64},
                    decision(ticket) | {"filename": "otro.md"}, decision(ticket, 1)):
        with pytest.raises(RpcError):
            await client.call(DECIDE, invalid)
    assert (await client.call(DECIDE, decision(ticket, False)))["status"] == "denied"
    assert service.profile_lease.scope == scope
    with pytest.raises(RpcError):
        await client.call(DECIDE, decision(ticket))
    assert not list(service.workspace_tools.root.glob("*.[mM][dD]"))


@pytest.mark.parametrize("scope", ["owner", "read"])
async def test_shared_reader_or_collaborator_cannot_export_or_spend_review(management, scope):
    _, client, _, root = management
    await client.call("product.initialize", {})
    ref = await session(client)
    await run(client, ref, "Solo titular")
    identity = ClientIdentity.generate()
    invite = await client.call("clients.review", {
        "public_key": identity.public_key, "scope": scope, "expected_revision": 1,
    })
    await client.call("clients.admit", {k: invite[k] for k in ("review_id", "review_digest")})
    await client.call("product.coordination", {
        **ref, "kind": "session.member", "arguments": {
            "member_id": identity.client_id, "expected_revision": 1,
            "role": "read" if scope == "read" else "collaborate",
        },
    })
    other = LocalRpcClient(root / "p", identity=identity, max_frame_bytes=1024 * 1024)
    await other.connect()
    try:
        ticket = await review(client, ref)
        await other.call("sessions.context", ref)
        for method, args in ((REVIEW, {**ref, "filename": "robo.md"}), (DECIDE, decision(ticket))):
            with pytest.raises(RpcError) as denied:
                await other.call(method, args)
            assert denied.value.code == -32003
        assert (await client.call(DECIDE, decision(ticket, False)))["status"] == "denied"
    finally:
        await other.aclose()


async def test_invalid_destinations_temporary_and_empty_chat_cannot_be_exported(management):
    service, client, _, root = management
    temp = await session(client, temporary=True)
    await run(client, temp, "RAM")
    with pytest.raises(RpcError):
        await review(client, temp)
    ref = await session(client)
    with pytest.raises(RpcError):
        await review(client, ref)
    await run(client, ref, "Documento")
    outside = root / "fuera.md"
    outside.write_bytes(b"original")
    (service.workspace_tools.root / "enlace.md").symlink_to(outside)
    for invalid in ("../fuera.md", str(outside), "sub/a.md", r"sub\a.md", ".oculto.md",
                    "archivo.txt", "AGENTS.md", "a\ng.md", "a\u202e.md", "enlace.md",
                    "🟢" * 50 + ".md", "nombre.md ", "x:y.md", 1):
        with pytest.raises(RpcError):
            await review(client, ref, invalid)
    assert outside.read_bytes() == b"original" and not service.exports.pending


@pytest.mark.parametrize("cause", [
    "expired", "permission", "attachment", "title", "history", "collision", "busy",
])
async def test_review_invalidation_leaves_no_export(management, monkeypatch, cause):
    service, client, _, _ = management
    await client.call("product.initialize", {})
    ref = await session(client)
    row = await selected(client, ref)
    ticket = await review(client, ref)
    path = Path(ticket["workspace"]) / ticket["filename"]
    if cause == "expired":
        now = conversation_export.monotonic()
        monkeypatch.setattr(conversation_export, "monotonic", lambda: now + 121)
    elif cause == "permission":
        await client.call("approvals.revoke", ref)
    elif cause == "attachment":
        await client.call("media.revoke", {
            **ref, "attachment_id": row["attachment_id"], "sha256": row["sha256"],
        })
    elif cause == "title":
        await client.call("sessions.update", {**ref, "title": "Título cambiado"})
    elif cause == "history":
        await run(client, ref, "Mensaje posterior")
    elif cause == "collision":
        path.write_bytes(b"original")
    else:
        await client.call("runs.start", {**ref, "message": "esperar"})
    with pytest.raises(RpcError):
        await client.call(DECIDE, decision(ticket))
    assert path.read_bytes() == b"original" if cause == "collision" else not path.exists()
    assert not service.exports.pending and not list(path.parent.glob(".jarvis-tmp-*"))


@pytest.mark.parametrize("cause", ["revoke", "racing_file", "attachment", "uncertain"])
async def test_last_guard_exclusive_publish_and_uncertain_receipt(management, monkeypatch, cause):
    service, client, _, _ = management
    ref = await session(client)
    if cause == "attachment":
        row = await selected(client, ref)
    else:
        await run(client, ref, "Cierre")
    ticket = await review(client, ref)
    path = Path(ticket["workspace"]) / ticket["filename"]
    original = os.fsync

    def sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            if cause == "uncertain" and path.exists():
                raise OSError
        elif os.fstat(fd).st_size == ticket["bytes"]:
            if cause == "revoke":
                service.authority.revoke(ref["session_id"])
            elif cause == "attachment":
                media = service._media_store()
                media.revoke(AttachmentScope(ref["session_id"], media.workspace_id),
                             row["attachment_id"], row["sha256"], guard=lambda: None)
            elif cause == "racing_file":
                path.write_bytes(b"original")
        original(fd)

    monkeypatch.setattr(os, "fsync", sync)
    if cause == "uncertain":
        result = await client.call(DECIDE, decision(ticket))
        assert result["status"] == "uncertain" and path.exists()
        with pytest.raises(RpcError):
            await client.call(DECIDE, decision(ticket))
    else:
        with pytest.raises(RpcError):
            await client.call(DECIDE, decision(ticket))
        assert path.read_bytes() == b"original" if cause == "racing_file" else not path.exists()
    assert not list(path.parent.glob(".jarvis-tmp-*"))


async def test_workspace_roundtrip_does_not_reactivate_old_review(management):
    _, client, _, root = management
    await client.call("product.initialize", {})
    ref = await session(client)
    await run(client, ref, "Vinculación")
    ticket = await review(client, ref)
    other = root / "otra-carpeta"
    other.mkdir(mode=0o700)
    await client.call("workspace.set", {**ref, "path": str(other)})
    await client.call("workspace.set", {**ref, "path": ticket["workspace"]})
    with pytest.raises(RpcError):
        await client.call(DECIDE, decision(ticket))
    assert not (Path(ticket["workspace"]) / ticket["filename"]).exists()
    await client.call("workspace.set", {**ref, "path": str(other)})
    new = await review(client, ref)
    assert new["workspace"] == str(other)
    assert (await client.call(DECIDE, decision(new)))["status"] == "exported"
    assert (other / new["filename"]).is_file()


async def test_export_crosses_history_pages_and_file_read_limit_without_truncation(management):
    from jarvis_core.state import SessionRef

    service, client, peer, _ = management
    ref = await session(client)
    for index in range(54):
        service.store.append_message(SessionRef(**ref), "user", f"Bloque {index:02} " + "ñ" * 800)
    ticket = await review(client, ref)
    receipt = await client.call(DECIDE, decision(ticket))
    data = (Path(receipt["workspace"]) / receipt["filename"]).read_bytes()
    assert receipt["status"] == "exported" and receipt["bytes"] == len(data) > 65536
    assert receipt["message_count"] == 54 and not peer.calls
    assert data.count(b"Bloque ") == 54 and data.count("ñ".encode()) == 54 * 800
    assert data.index(b"Bloque 00 ") < data.index(b"Bloque 49 ") < data.index(b"Bloque 53 ")
