"""A-15. Reproducible, passive Markdown for one authorized conversation.

The caller owns the review and destination. No attachment contents, tool outputs,
provider IDs, system records or unsent uploads are part of the document.
"""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BytesIO

from .media_attachments import AttachmentManifest, AttachmentScope, AttachmentStore
from .media_documents import MediaError, MediaLimits
from .state import SessionRef, StateLimits, StateStore

_MAX_BYTES = 8 * 1024 * 1024
_MAX_INPUT_BYTES = 48 * 1024 * 1024
_MAX_MEDIA_BYTES = MediaLimits().max_session_bytes
_LIMITS = StateLimits()
_UNAVAILABLE = "export_attachment_unavailable"

# Only the generated section links are active. A copied command, a model
# response containing HTML or an image URL must remain inert even in GFM.
_CONTROLS = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]"
)
_CREDENTIAL = re.compile(
    r"(?:github_pat_|gh[pousr]_|sk-|tvly-)[a-z0-9_-]{12,}"
    r"|\b(?:bot)?[1-9][0-9]{0,18}:[a-z0-9_-]{20,}"
    r"|\beyJ[a-z0-9_-]{6,}\.[a-z0-9_-]+\.[a-z0-9_-]+"
    r"|-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----[\s\S]*?"
    r"(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----|\Z)"
    r"|\b(?:bearer|basic)[ \t]+[a-z0-9_./+=~-]{8,}"
    r"|\b(?:api[_-]?key|(?:access|refresh|id|bot)[_-]?token|token|password|secret|contraseña)"
    r"""["']?[ \t]*[:=][ \t]*(?:"[^"\n]*"|'[^'\n]*'|[^\s&]+)"""
    r"|https?://[^/\s@]+@|/p/[a-f0-9]{64}",
    re.IGNORECASE,
)


class ConversationExportError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ConversationMarkdown:
    data: bytes = field(repr=False)
    sha256: str
    revision: int
    message_count: int
    attachment_count: int
    fingerprint: str
    agent_id: str
    title: str = field(repr=False)
    references: tuple[AttachmentManifest, ...] = field(repr=False)

    def verify_references(self, attachments: AttachmentStore, scope: AttachmentScope, guard):
        if not self.references:
            return
        if sum(row.byte_length for row in self.references) > _MAX_MEDIA_BYTES:
            raise ConversationExportError("export_too_large")
        try:
            for row in self.references:
                result = attachments.read(scope, row.attachment_id, row.sha256, guard=guard)
                if result.manifest != row:
                    raise ConversationExportError(_UNAVAILABLE)
                del result
            # An earlier item can be withdrawn while another one is being read.
            current = {row.attachment_id: row for row in attachments.list(scope, guard=guard)}
            if any(current.get(row.attachment_id) != row for row in self.references):
                raise ConversationExportError(_UNAVAILABLE)
        except MediaError:
            raise ConversationExportError(_UNAVAILABLE) from None


def _plain(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u2028", "\n").replace("\u2029", "\n")
    return _CREDENTIAL.sub("[credencial omitida]", _CONTROLS.sub("", text))


def _inline(text):
    # Surround with spaces to isolate a leading or trailing backtick.
    fence = "`" * (1 + max(map(len, re.findall(r"`+", text)), default=0))
    return f"{fence} {text} {fence}"


def _literal(text):
    fence = "~" * max(3, 1 + max(map(len, re.findall(r"~+", text)), default=0))
    return f"{fence}text\n{text}\n{fence}\n\n"


def _date(ns):
    seconds, fraction = divmod(ns, 1_000_000_000)
    stamp = datetime.fromtimestamp(seconds, UTC)
    return f"{stamp:%Y-%m-%dT%H:%M:%S}.{fraction // 1_000_000:03d}Z"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _object(raw):
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise ConversationExportError(_UNAVAILABLE) from None
    if not isinstance(obj, dict):
        raise ConversationExportError(_UNAVAILABLE)
    return obj


def _lookup(catalog, data):
    identity = data.get("attachment_id") if isinstance(data, dict) else None
    row = catalog.get(identity) if isinstance(identity, str) else None
    if row is None or row.revoked or row.sha256 != data.get("sha256"):
        raise ConversationExportError(_UNAVAILABLE)
    return row


def _run_references(run_id, selection, actions, catalog):
    """Use durable evidence even when a referenced file left the catalog."""
    linked = {}
    if selection is not None:
        choices = _object(selection).get("attachments")
        if not isinstance(choices, list) or len(choices) > 8:
            raise ConversationExportError(_UNAVAILABLE)
        for choice in choices:
            row = _lookup(catalog, choice)
            if row.public() != choice or row.attachment_id in linked:
                raise ConversationExportError(_UNAVAILABLE)
            linked[row.attachment_id] = row
    for action in actions:
        if not isinstance(action, dict):
            raise ConversationExportError(_UNAVAILABLE)
        tool = action.get("tool_name")
        if action.get("succeeded") is not True or tool not in ("tts", "pdf", "nodes"):
            continue
        data = _object(action.get("output"))
        if tool == "nodes":
            if data.get("command") not in ("camera.snapshot", "screen.snapshot"):
                continue
            data = data.get("attachment")
        row = _lookup(catalog, data)
        if row.ingress_run_id != run_id:
            raise ConversationExportError(_UNAVAILABLE)
        linked[row.attachment_id] = row
    # Ingress survives missing final receipts, including an interrupted turn.
    for row in catalog.values():
        if row.ingress_run_id == run_id:
            if row.revoked:
                raise ConversationExportError(_UNAVAILABLE)
            linked[row.attachment_id] = row
    return tuple(linked.values())


def _references(db, ref, catalog, guard):
    # create_run records the selection immediately after run_queued and the
    # optional background marker. Do not scan the tool/event stream for IDs
    # mentioned by the model.
    turns = db.execute(
        "SELECT r.run_id,r.status,r.receipt_json,(SELECT payload_json FROM events e "
        "WHERE e.run_id=r.run_id AND e.sequence BETWEEN 2 AND 3 "
        "AND e.kind='media.references') FROM runs r WHERE r.session_id=?",
        (ref.session_id,),
    )
    result = {}
    budget = _MAX_INPUT_BYTES
    for run_id, status, receipt, selection in turns:
        if len(result) % 32 == 0:
            guard()
        if receipt is None:
            raise ConversationExportError("export_busy")
        budget -= len(receipt.encode()) + len((selection or "").encode())
        if budget < 0 or len(result) >= _LIMITS.max_runs_per_session:
            raise ConversationExportError("export_too_large")
        actions = _object(receipt).get("action_receipts", [])
        if not isinstance(actions, list):
            raise ConversationExportError(_UNAVAILABLE)
        if status == "interrupted":
            # After a restart the final receipt records only the interruption.
            # A completed tool can already have delivered an attachment.
            events = db.execute(
                "SELECT payload_json FROM events WHERE run_id=? AND kind='tool.completed'",
                (run_id,),
            )
            for index, (raw,) in enumerate(events):
                if index % 32 == 0:
                    guard()
                budget -= len(raw.encode())
                if budget < 0 or index >= _LIMITS.max_events_per_run:
                    raise ConversationExportError("export_too_large")
                actions.append(_object(raw).get("receipt"))
        result[run_id] = _run_references(run_id, selection, actions, catalog)
    return result


def _render(db, session, context, references, workspace_id, page_size, guard):
    out = BytesIO()

    def append(value):
        block = value.encode()
        if out.tell() + len(block) > _MAX_BYTES:
            raise ConversationExportError("export_too_large")
        out.write(block)

    title = " ".join(_plain(session.title).split()) or "Conversación"
    append(f"# {_inline(title)}\n\n")
    agent = "Jarvis"
    if session.agent_id != "jarvis":
        agent += " · " + _inline(_plain(session.agent_id))
    fingerprint = hashlib.sha256(_canonical([
        "jarvis.conversation.markdown/1", workspace_id, vars(session.ref), session.created_ns,
        session.title, session.agent_id, session.archived, session.parent_session_id,
        session.provider_thread_id, context,
    ]))
    messages = db.execute(
        "SELECT message_id,sequence,role,text,run_id,created_ns FROM messages "
        "WHERE session_id=? ORDER BY sequence", (session.ref.session_id,),
    )
    selected: dict[str, AttachmentManifest] = {}
    indexes = {}
    seen = visible = 0
    budget = _MAX_INPUT_BYTES
    while page := messages.fetchmany(page_size):
        guard()
        for identity, sequence, role, text, run_id, created in page:
            seen += 1
            if sequence != seen or (run_id is not None and run_id not in references):
                raise ConversationExportError("export_changed")
            budget -= len(text.encode())
            if budget < 0 or seen > _LIMITS.max_messages_per_session:
                raise ConversationExportError("export_too_large")
            fingerprint.update(_canonical([identity, sequence, role, text, run_id, created]))
            if role not in ("user", "assistant"):
                continue
            content = _plain(text)
            if not content.strip():
                continue
            visible += 1
            author = "Usuario" if role == "user" else agent
            append(f"## {author} · {_date(created)}\n\n")
            append(_literal(content))
            files = references.get(run_id, ())
            if files:
                links = []
                for row in files:
                    selected[row.attachment_id] = row
                    index = indexes.setdefault(row.attachment_id, len(selected))
                    links.append(f"[Adjunto {index}](#adjunto-{index})")
                append("Referencias del turno · " + " · ".join(links) + "\n\n")
                references[run_id] = ()
    if seen != context["message_count"] or seen != context["revision"]:
        raise ConversationExportError("export_changed")
    if not visible:
        raise ConversationExportError("export_empty")
    if selected:
        append("## Referencias\n\n")
    for index, row in enumerate(selected.values(), 1):
        fingerprint.update(_canonical(row.public()))
        append(f"### Adjunto {index}\n\n")
        name = _inline(" ".join(_plain(row.name).split()) or "Adjunto")
        append(f"{name} · {_inline(row.mime)} · {row.byte_length} bytes\n\n")
        append(f"- ID de adjunto {_inline(row.attachment_id)}\n- SHA-256 {_inline(row.sha256)}\n\n")
    data = out.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    fingerprint.update(digest.encode())
    return ConversationMarkdown(
        data, digest, context["revision"], visible, len(selected), fingerprint.hexdigest(),
        session.agent_id, title, tuple(selected.values()),
    )


def conversation_snapshot(
    store: StateStore,
    ref: SessionRef,
    *,
    attachments: AttachmentStore | None,
    workspace_id: str,
    guard: Callable[[], None],
) -> ConversationMarkdown:
    """Read a consistent history and verify every distinct attachment once."""
    guard()
    original = store.get_session(ref)
    try:
        if attachments is not None:
            scope = AttachmentScope(ref.session_id, workspace_id, ref.temporary)
            rows = attachments.list(scope, guard=guard)
        else:
            rows = ()
        catalog = {row.attachment_id: row for row in rows}
        # A single SQLite snapshot prevents overlap or gaps between pages. Do
        # not hold the database transaction during potentially expensive I/O.
        with store._transaction(ref.temporary, read_only=True) as db:
            session = store._session_record(store._session(db, ref), ref.temporary)
            if session != original:
                raise ConversationExportError("export_changed")
            context = store._context_snapshot(db, ref)
            references = _references(db, ref, catalog, guard)
            document = _render(
                db, session, context, references, workspace_id,
                min(store.limits.max_page_size, 50), guard,
            )
        if attachments is not None:
            document.verify_references(attachments, scope, guard)
    except MediaError:
        raise ConversationExportError(_UNAVAILABLE) from None
    guard()
    with store._transaction(ref.temporary, read_only=True) as db:
        if (store._session_record(store._session(db, ref), ref.temporary) != original
                or store._context_snapshot(db, ref) != context
                or db.execute("SELECT count(*) FROM runs WHERE session_id=?",
                              (ref.session_id,)).fetchone()[0] != len(references)):
            raise ConversationExportError("export_changed")
    return document
