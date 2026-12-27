"""A-15. Isolated SQLite state and real synthetic attachment catalogs."""

import hashlib
import json
import re

import pytest

from jarvis_core import conversation_markdown as markdown
from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.media_attachments import (
    DIRECTORY,
    PUBLIC_PDF_SOURCE,
    AttachmentScope,
    AttachmentStore,
)
from jarvis_core.state import StateLimits, StateStore
from jarvis_core.workspace import WorkspaceTools

WORKSPACE = "b" * 64
RUN = "f" * 32


@pytest.fixture
def store(tmp_path):
    path = tmp_path.resolve() / "state" / "sessions.sqlite3"
    with StateStore(path, limits=StateLimits(max_page_size=2)) as value:
        yield value


@pytest.fixture
def media(tmp_path):
    root = tmp_path.resolve() / "workspace"
    root.mkdir(mode=0o700)
    attachments = AttachmentStore(WorkspaceTools(root), WORKSPACE)
    yield attachments
    attachments.close()


def allow():
    pass


def snapshot(store, ref, media=None, *, guard=allow, workspace=WORKSPACE):
    return markdown.conversation_snapshot(
        store, ref, attachments=media, workspace_id=workspace, guard=guard,
    )


def unavailable():
    return pytest.raises(markdown.ConversationExportError, match=r"^export_attachment_unavailable$")


def ingest(media, ref, ident="1", **kwargs):
    return media.ingest_bytes(
        AttachmentScope(ref.session_id, WORKSPACE, ref.temporary),
        b"CUERPO PRIVADO", f"nota-{ident}.txt",
        attachment_id=ident * 32, guard=allow, **kwargs,
    )


def settle(store, ref, selection=None, *, run_id=RUN, receipt=None):
    store.create_run(
        ref, run_id=run_id, user_text="Revisar", background_delegation=True,
        attachment_context=None if selection is None else {"attachments": selection},
    )
    store.finish_run(
        ref, run_id, status="completed", assistant_text="Listo",
        receipt=receipt or {"private": "RECIBO PRIVADO"},
    )


def test_order_identity_timestamps_duplicates_and_visibility_across_pages(store):
    ref = store.create_session("Prueba", agent_id="agente_local").ref
    store.set_provider_thread(ref, "thread_private")
    store.append_message(ref, "user", "Primero")
    store.append_message(ref, "system", "Registro privado")
    store.append_message(ref, "assistant", "Duplicado")
    store.append_message(ref, "assistant", "Duplicado")
    store.append_message(store.create_session().ref, "user", "Otra sesión")
    store.append_message(ref, "user", "Último")
    first = snapshot(store, ref)
    text = first.data.decode()
    assert first.revision == 5 and first.message_count == 4 and first.attachment_count == 0
    assert first.agent_id == "agente_local" and "agente_local" in text
    assert text.index("Primero") < text.index("Duplicado") < text.index("Último")
    assert text.count("Duplicado") == 2
    assert text.count("## Usuario") == 2 and text.count("## Jarvis") == 2
    assert len(re.findall(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", text)) == 4
    for private in ("Registro privado", "Otra sesión", "thread_private", ref.session_id):
        assert private not in text
    assert first.sha256 == hashlib.sha256(first.data).hexdigest()
    assert snapshot(store, ref) == first
    store.set_provider_thread(ref, "thread_changed")
    other = snapshot(store, ref)
    assert other.data == first.data and other.fingerprint != first.fingerprint
    store.update_session(ref, title="Cambio")
    assert snapshot(store, ref).sha256 != first.sha256


def test_render_data_as_literals_and_suppress_credentials(store):
    credential = "github_pat_" + "a" * 36
    ref = store.create_session(f"Proyecto ``\n# {credential}").ref
    store.append_message(
        ref, "user",
        "Texto\r\n~~~~\n![img](https://example.com/)\n<script>alert(0)</script>\n"
        "Authorization: Bearer secreto_no_exportable\napi_key='valor privado'\n"
        f"{credential}\n\u202eSeguro",
    )
    item = snapshot(store, ref)
    text = item.data.decode()
    assert text.startswith("# ``` Proyecto `` # [credencial omitida] ```")
    assert "\n~~~~~text\nTexto\n~~~~\n![img]" in text
    assert "\nSeguro\n~~~~~\n" in text
    for unsafe in (credential, "secreto_no_exportable", "valor privado", "\u202e"):
        assert unsafe not in text and unsafe not in item.title
    assert "Texto" not in repr(item) and "Proyecto" not in repr(item)


def test_sensitive_message_bytes_never_enter_the_markdown(store):
    ref = store.create_session().ref
    chat_id = "123456789:" + "T" * 35
    secret = "-----BEGIN PRIVATE KEY-----\nDATO PRIVADO\n-----END PRIVATE KEY-----"
    store.append_message(ref, "assistant", f"Antes\n{chat_id}\n{secret}\nDespués\n/bot{chat_id}/")
    text = snapshot(store, ref).data.decode()
    assert "Antes\n[credencial omitida]\n[credencial omitida]\nDespués" in text
    assert "DATO PRIVADO" not in text and chat_id not in text


def test_no_empty_active_oversize_or_permissionless_document(store, monkeypatch):
    ref = store.create_session().ref
    store.append_message(ref, "system", "Interno")
    with pytest.raises(markdown.ConversationExportError, match="export_empty"):
        snapshot(store, ref)
    run = store.create_run(ref, user_text="En curso")
    with pytest.raises(markdown.ConversationExportError, match="export_busy"):
        snapshot(store, ref)
    store.finish_run(ref, run.run_id, status="completed", receipt={})
    store.append_message(ref, "assistant", "Resultado")
    calls = 0

    def revoke():
        nonlocal calls
        calls += 1
        if calls == 4:  # Revoked when fetching the second page.
            raise ClientIdentityError("client_not_admitted")

    with pytest.raises(ClientIdentityError, match="client_not_admitted"):
        snapshot(store, ref, guard=revoke)
    allowed = snapshot(store, ref)
    monkeypatch.setattr(markdown, "_MAX_BYTES", len(allowed.data) - 1)
    with pytest.raises(markdown.ConversationExportError, match="export_too_large"):
        snapshot(store, ref)


def test_selected_references_only_deduplicated_across_turns(store, media, monkeypatch):
    ref = store.create_session().ref
    row = ingest(media, ref)
    ingest(media, ref, "2")  # Draft still in the composer.
    ingest(media, store.create_session().ref, "3")
    settle(store, ref, [row.public()])
    settle(store, ref, [row.public()], run_id="e" * 32)
    result = snapshot(store, ref, media)
    text = result.data.decode()
    assert result.attachment_count == 1
    assert text.count("[Adjunto 1](#adjunto-1)") == 2
    assert text.count("### Adjunto 1") == 1
    for expected in (row.name, row.sha256, row.attachment_id, row.mime, f"{row.byte_length} bytes"):
        assert expected in text
    for private in ("nota-2", "nota-3", "CUERPO PRIVADO", "RECIBO PRIVADO", WORKSPACE):
        assert private not in text
    with unavailable():
        snapshot(store, ref)
    with unavailable():
        snapshot(store, ref, media, workspace="a" * 64)
    monkeypatch.setattr(markdown, "_MAX_MEDIA_BYTES", row.byte_length - 1)
    with pytest.raises(markdown.ConversationExportError, match="export_too_large"):
        snapshot(store, ref, media)


def test_fork_only_exports_its_own_messages_and_attachment_authority(store, media):
    parent = store.create_session().ref
    row = ingest(media, parent)
    settle(store, parent, [row.public()])
    branch = store.fork_session(parent).ref
    store.append_message(parent, "user", "Solo en el original")
    store.append_message(branch, "user", "Solo en la rama")
    result = snapshot(store, branch, media)
    assert result.attachment_count == 0 and result.message_count == 3
    text = result.data.decode()
    assert "Revisar" in text and "Listo" in text and "Solo en la rama" in text
    hidden = (row.name, row.sha256, parent.session_id, "Solo en el original", "JARVIS_SESSION")
    for private in hidden:
        assert private not in text


@pytest.mark.parametrize("reason", ["session", "hash", "revoked", "corrupt", "missing"])
def test_reject_stale_or_foreign_reference(store, media, reason):
    ref = store.create_session().ref
    row = ingest(media, ref)
    choice = row.public()
    if reason == "session":
        choice["session_id"] = store.create_session().ref.session_id
    if reason == "hash":
        choice["sha256"] = "c" * 64
    settle(store, ref, [choice])
    if reason == "revoked":
        scope = AttachmentScope(ref.session_id, WORKSPACE)
        media.revoke(scope, row.attachment_id, row.sha256, guard=allow)
    if reason in ("corrupt", "missing"):
        blob = media.workspace._root / DIRECTORY / ref.session_id / (row.attachment_id + ".blob")
        if reason == "corrupt":
            blob.write_bytes(b"distinto")
        else:
            blob.unlink()
    with unavailable():
        snapshot(store, ref, media)


@pytest.mark.parametrize("explicit", [True, False])
def test_telegram_ingress_revocation_with_or_without_selection(store, media, explicit):
    ref = store.create_session().ref
    row = ingest(media, ref, source="telegram", ingress_run_id=RUN, source_kind="document")
    settle(store, ref, [row.public()] if explicit else None)
    item = snapshot(store, ref, media)
    assert item.attachment_count == 1 and item.data.count(row.sha256.encode()) == 1
    media.revoke(AttachmentScope(ref.session_id, WORKSPACE), row.attachment_id,
                 row.sha256, guard=allow)
    with unavailable():
        snapshot(store, ref, media)


def test_generated_receipt_requires_existing_manifest_and_hides_origin(store, media):
    ref = store.create_session().ref
    url = "https://example.com/paper.pdf"
    row = media.ingest_bytes(
        AttachmentScope(ref.session_id, WORKSPACE), b"%PDF-1.7\n%%EOF\n", "publico.pdf",
        attachment_id="d" * 32, guard=allow, source=PUBLIC_PDF_SOURCE, source_url=url,
        ingress_run_id=RUN, source_kind="document",
    )
    output = {"attachment_id": row.attachment_id, "sha256": row.sha256, "url": url}
    settle(store, ref, receipt={"action_receipts": [
        {"tool_name": "pdf", "succeeded": True, "output": json.dumps(output)},
    ]})
    text = snapshot(store, ref, media).data.decode()
    assert row.sha256 in text and url not in text
    manifest = media.workspace._root / DIRECTORY / ref.session_id / (row.attachment_id + ".json")
    manifest.unlink()
    with unavailable():
        snapshot(store, ref, media)


@pytest.mark.parametrize("tool", ["tts", "nodes"])
def test_missing_generated_file_after_service_interruption(store, media, tool):
    ref = store.create_session().ref
    run = store.create_run(ref, user_text="Generar archivo")
    output = {"attachment_id": "e" * 32, "sha256": "a" * 64}
    if tool == "nodes":
        output = {"command": "screen.snapshot", "attachment": output}
    store.append_event(ref, run.run_id, "tool.completed", {"receipt": {
        "tool_name": tool, "succeeded": True, "output": json.dumps(output),
    }})
    store.close()
    with StateStore(store.path) as reopened:
        with unavailable():
            snapshot(reopened, ref, media)


@pytest.mark.parametrize("change", ["revoke", "append", "rename", "new_run"])
def test_revalidate_after_reading_the_blob(store, media, monkeypatch, change):
    ref = store.create_session().ref
    row = ingest(media, ref)
    settle(store, ref, [row.public()])
    original = media.read

    def racing_read(scope, *args, **kwargs):
        result = original(scope, *args, **kwargs)
        if change == "revoke":
            media.revoke(scope, row.attachment_id, row.sha256, guard=allow)
        elif change == "append":
            store.append_message(ref, "user", "Nuevo")
        elif change == "new_run":
            store.create_run(ref)
        else:
            store.update_session(ref, title="Distinto")
        return result

    monkeypatch.setattr(media, "read", racing_read)
    code = "export_attachment_unavailable" if change == "revoke" else "export_changed"
    with pytest.raises(markdown.ConversationExportError, match=code):
        snapshot(store, ref, media)
