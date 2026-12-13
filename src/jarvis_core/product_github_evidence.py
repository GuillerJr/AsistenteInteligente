"""A reviewed image or video, bound to the caller and a single GitHub upload."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import urlencode

from .client_identity import ClientIdentityError
from .media_documents import MediaError, MediaLimits, sniff_media
from .media_sources import media_source_metadata, read_media_source
from .product_projects import ProjectError
from .workspace import WorkspaceError, _parts

MAX_UPLOAD_BYTES = 10_000_000
MAX_UPLOAD_RESPONSE = 16_384
UPLOAD_ENDPOINT = "/user-attachments/assets"
UPLOAD_FIELDS = {"evidence_source", "evidence_path", "sha256", "byte_length"}
_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
_ASSET = re.compile(
    r"https://github\.com/user-attachments/assets/[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
)


def validate_evidence(args):
    """Validate before asking the owner, and again at the backend boundary."""
    source, path = args.get("evidence_source"), args.get("evidence_path")
    if (
        source not in ("composer", "workspace")
        or type(args.get("byte_length")) is not int
        or not 1 <= args["byte_length"] <= MAX_UPLOAD_BYTES
        or type(args.get("sha256")) is not str
        or not re.fullmatch("[a-f0-9]{64}", args["sha256"])
    ):
        raise ProjectError("github_evidence_invalid")
    if source == "composer":
        if type(args.get("attachment_id")) is not str or not re.fullmatch(
            "[a-f0-9]{32}", args["attachment_id"]
        ):
            raise ProjectError("github_evidence_selection_invalid")
    elif "attachment_id" in args:
        raise ProjectError("github_evidence_selection_invalid")
    return _file_type(path, source)


def _file_type(path, source):
    try:
        parts = _parts(path)
    except (WorkspaceError, UnicodeError):
        raise ProjectError("github_evidence_path_invalid") from None
    if (
        len(path.encode()) > 512
        or not path.isprintable()
        or ":" in path
        or path.startswith("~")
        or any(part != part.strip() for part in parts)
        or (source == "composer" and len(parts) != 1)
    ):
        raise ProjectError("github_evidence_path_invalid")
    mime = _TYPES.get(PurePosixPath(path).suffix.lower())
    if not mime:
        raise ProjectError("github_evidence_type_invalid")
    return parts[-1], mime


def _require_private_workspace(service, ref, run_id, owner, authorize):
    authorize()
    try:
        service.client_authority.lookup(owner, scope="owner")
    except ClientIdentityError:
        raise ProjectError("github_evidence_private_chat_required") from None
    binding = service.product.binding(owner, ref)
    if (
        service._closing
        or service._maintenance
        or ref.temporary
        or service._refs.get(run_id) != ref
        or run_id not in service._run_workspaces
        or service._current_product_workspace() is not service._run_workspaces[run_id]
        or service._run_clients.get(run_id) != owner
        or service.store.get_session(ref).archived
        or service.telegram_uses_session(ref)
        or binding["owner_id"] != owner
        or binding["members"]
        or binding["parent_session_id"]
        or run_id in service._automation_run_guards
        or run_id in service._telegram_run_context
        or run_id in service._delegated_child_runs
        or run_id in service.session_sends.linked_runs
        or run_id in service.session_sends.steered_runs
    ):
        raise ProjectError("github_evidence_private_chat_required")
    try:
        service._assert_workspace_current()
    except (WorkspaceError, OSError):
        raise ProjectError("github_evidence_unavailable") from None


def workspace_evidence_metadata(service, ref, run_id, owner, path, authorize, cancellation):
    """Metadata for a single explicit path. No token, remote request or upload authority."""
    _, mime = _file_type(path, "workspace")

    def guard():
        _require_private_workspace(service, ref, run_id, owner, authorize)

    try:
        metadata = media_source_metadata(
            service.workspace_tools, path, limits=MediaLimits(max_file_bytes=MAX_UPLOAD_BYTES),
            cancellation=cancellation, guard=guard,
        )
    except (MediaError, OSError, WorkspaceError):
        raise ProjectError("github_evidence_unavailable") from None
    if metadata["mime"] != mime:
        raise ProjectError("github_evidence_type_invalid")
    return {"evidence_source": "workspace", "evidence_path": path, **metadata}


def chat_evidence_reader(service, ref, run_id, owner, args, authorize, cancellation):
    """Resolve from the active task, never from a host path or another chat's catalog."""
    _require_private_workspace(service, ref, run_id, owner, authorize)

    def read():
        try:
            _require_private_workspace(service, ref, run_id, owner, authorize)
            path, sha = args["evidence_path"], args["sha256"]
            if args["evidence_source"] == "workspace":
                source = read_media_source(
                    service.workspace_tools,
                    path,
                    sha,
                    cancellation=cancellation,
                    limits=MediaLimits(max_file_bytes=args["byte_length"]),
                )
                _require_private_workspace(service, ref, run_id, owner, authorize)
                return source.payload

            selected = service._media_recorded_selection(ref, run_id)
            row = next(
                (item for item in selected if item["attachment_id"] == args["attachment_id"]), None
            )
            if (
                not row
                or row["source"] != "composer"
                or row["name"] != path
                or row["byte_length"] != args["byte_length"]
                or row["sha256"] != sha
                or row.get("ingress_run_id") is not None
                or row.get("source_kind") is not None
            ):
                raise ProjectError("github_evidence_not_selected")
            result = service._media_store().read(
                service._media_scope(ref),
                args["attachment_id"],
                sha,
                guard=authorize,
                cancellation=cancellation,
            )
            if row != result.manifest.public():
                raise ProjectError("github_evidence_changed")
            return result.payload
        except (MediaError, OSError, WorkspaceError):
            raise ProjectError("github_evidence_unavailable") from None

    return read


@dataclass(frozen=True)
class EvidenceUpload:
    path: str
    mime: str
    payload: bytes = field(repr=False)
    read: Callable[[], bytes] = field(repr=False)

    @classmethod
    def prepare(cls, args, reader):
        name, mime = validate_evidence(args)
        if not callable(reader):
            raise ProjectError("github_evidence_source_required")
        payload = reader()
        if (
            type(payload) is not bytes
            or len(payload) != args["byte_length"]
            or hashlib.sha256(payload).hexdigest() != args["sha256"]
        ):
            raise ProjectError("github_evidence_changed")
        try:
            sniff_media(payload, name, mime)
        except MediaError:
            raise ProjectError("github_evidence_type_invalid") from None
        query = urlencode(
            {"name": name, "content_type": mime, "repository_id": args["repository_id"]}
        )
        return cls(f"{UPLOAD_ENDPOINT}?{query}", mime, payload, reader)

    def revalidate(self):
        if self.read() != self.payload:
            raise ProjectError("github_evidence_changed")


def uploaded_url(response):
    """Keep a canonical reference only. Its visibility and contents remain unverified."""
    if (
        response.status not in (200, 201)
        or type(response.body) is not bytes
        or (len(response.body) > MAX_UPLOAD_RESPONSE)
    ):
        raise ProjectError("github_evidence_unconfirmed")

    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError
        return dict(items)

    try:
        value = json.loads(response.body.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ProjectError("github_evidence_unconfirmed") from None
    url = value.get("url") if isinstance(value, dict) else None
    if not isinstance(url, str) or not _ASSET.fullmatch(url):
        raise ProjectError("github_evidence_unconfirmed")
    return url
