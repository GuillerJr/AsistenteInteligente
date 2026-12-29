"""Real signed chat and file admission with synthetic Codex and GitHub peers."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from test_media_tools import synthetic_png
from test_product_github_pr import Peer
from test_product_service import (
    decide,
    initialize,
    model_tool_output,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection
from test_service_media import imported

from jarvis_core.product_github_pr import pr_management_view
from jarvis_core.product_projects_github import GitHubHTTPS, GitHubResponse
from jarvis_core.product_tools import ProductTools
from jarvis_core.protocol import RpcError
from jarvis_core.tools import ToolError

_URL = "https://github.com/user-attachments/assets/12345678-1234-1234-1234-123456789abc"
_PULL = "/repos/jarvis/prueba/pulls/7"
_TOKEN = "jarvis-synthetic-only"
_FILE = "evidencia QA.png"
_PAYLOAD = synthetic_png()


@pytest.fixture
async def connected(product_connection, monkeypatch):
    service, client, model, _, identity, _ = product_connection
    http = Peer("upload_evidence")
    uploads = []
    f = SimpleNamespace(client=client, model=model, http=http, uploads=uploads, interrupt=None,
                        reads=[], deny_checks=False)

    async def request(_self, method, path, headers, body, *, before_dispatch):
        assert method == "GET"  # No commit, edit or comment is part of this approval.
        before_dispatch()
        f.reads.append(path)
        if path.endswith("/check-runs?per_page=100"):
            if f.deny_checks:
                return GitHubResponse(403, b'{"message":"missing check permissions"}')
            return GitHubResponse(200, b'{"total_count":0,"check_runs":[]}')
        if path.endswith("/pulls/7/files?per_page=100"):
            return GitHubResponse(200, b"[]")
        return await http.request(method, path, headers, body)

    async def upload(_self, path, headers, body, *, before_dispatch):
        assert headers["Authorization"] == "Bearer " + _TOKEN
        if f.interrupt:
            f.interrupt()
        before_dispatch()
        uploads.append((path, body))
        return GitHubResponse(201, json.dumps({"url": _URL}).encode())

    monkeypatch.setattr(GitHubHTTPS, "request", request)
    monkeypatch.setattr(GitHubHTTPS, "upload_attachment", upload)
    workspace = (await initialize(client))["workspaces"][0]
    root = Path(workspace["path"])
    (root / "qa").mkdir(mode=0o700)
    source = root / "qa" / _FILE
    source.write_bytes(_PAYLOAD)
    ref = await new_session(client, workspace_id=workspace["workspace_id"])
    connection = (await client.call("product.projects", {
        **ref, "kind": "github.connect", "arguments": {
            "token": _TOKEN, "owner": "jarvis", "repository": "prueba",
        },
    }))["result"]
    assert connection["attachment_upload_allowed"] is True
    status = (await client.call("product.projects", {
        **ref, "kind": "github.status", "arguments": {},
    }))["result"]
    assert connection == status and _TOKEN not in json.dumps(status)
    f.backend = service.product.github[identity.client_id, "jarvis"]["backend"]
    f.source, f.ref = source, ref
    f.destination = {"owner": "jarvis", "repository": "prueba", "login": "jarvis-ci",
                     "account_id": 23, "connection_id": connection["credential_id"]}
    f.reads.clear()
    return f


def _upload_arguments(f, pr):
    return {
        **f.destination, "action": "upload_evidence",
        "repository_id": pr["repository_id"], "number": pr["number"],
        "expected_head_sha": pr["head_sha"], "expected_pr_revision": pr["pr_revision"],
        "evidence_source": "workspace", "evidence_path": "qa/" + _FILE,
        "sha256": hashlib.sha256(_PAYLOAD).hexdigest(), "byte_length": len(_PAYLOAD),
    }


@pytest.fixture
async def evidence(connected):
    f = connected
    client, ref = f.client, f.ref
    review = (await client.call("product.tool.start", {
        **ref, "tool": "github_pull_request", "request_id": uuid4().hex,
        "arguments": {"number": 7},
    }))["run_id"]
    card = await pending_approval(client, ref, review)
    assert (await decide(client, ref, card))["accepted"]
    await settle(client, ref, review)
    pr = (await client.call("product.tool.result", {**ref, "run_id": review}))["payload"]
    assert (pr["owner"], pr["repository"]) == ("jarvis", "prueba")
    f.review, f.args = card, _upload_arguments(f, pr)
    return f


async def _proposal(f, *, attachments=()):
    run = uuid4().hex
    message = "Publicar evidencia " + run
    f.model.scoped_calls[message] = [("github_publish", f.args)]
    request = {**f.ref, "message": message, "request_id": run,
               "attachment_ids": list(attachments)}
    assert (await f.client.call("runs.start", request))["run_id"] == run
    card = await pending_approval(f.client, f.ref, run)
    assert card["tool_name"] == "github_publish" and card["arguments"] == f.args
    assert card["digest"] != f.review["digest"] and _TOKEN not in card["arguments_json"]
    assert not f.uploads
    return request, card


async def _read_pr(f, *, destination_only=True):
    args = {**f.destination, "number": 7}
    if destination_only:
        args["purpose"] = "upload_evidence"
    message = "Comprobar destino " + uuid4().hex
    f.model.scoped_calls[message] = [("github_pull_request", args)]
    run = (await f.client.call("runs.start", {**f.ref, "message": message}))["run_id"]
    card = await pending_approval(f.client, f.ref, run)
    assert card["tool_name"] == "github_pull_request" and card["arguments"] == args
    assert not f.reads
    assert (await decide(f.client, f.ref, card))["accepted"]
    [receipt] = (await settle(f.client, f.ref, run))["action_receipts"]
    assert not f.uploads and not f.http.writes
    return card, receipt, message


@pytest.mark.parametrize("limited", [False, True])
async def test_panel_pr_read_cannot_move_to_a_new_credential_before_start(connected, limited):
    f = connected
    args = {"number": 7, "connection_id": f.destination["connection_id"]}
    if limited:
        args["purpose"] = "upload_evidence"
    replacement = (await f.client.call("product.projects", {
        **f.ref, "kind": "github.connect",
        "arguments": {"token": _TOKEN, "owner": "jarvis", "repository": "prueba"},
    }))["result"]
    assert replacement["credential_id"] != args["connection_id"]
    f.reads.clear()
    with pytest.raises(RpcError, match="github_connection_changed"):
        await f.client.call("product.tool.start", {
            **f.ref, "tool": "github_pull_request", "request_id": uuid4().hex, "arguments": args,
        })
    assert not (await f.client.call("approvals.list", f.ref))["approvals"]
    assert not (await f.client.call("runs.list", f.ref))["runs"]
    args["connection_id"] = replacement["credential_id"]
    run = (await f.client.call("product.tool.start", {
        **f.ref, "tool": "github_pull_request", "request_id": uuid4().hex, "arguments": args,
    }))["run_id"]
    card = await pending_approval(f.client, f.ref, run)
    assert card["arguments"] == {**f.destination, **args}
    assert (await f.client.call("approvals.decide", {
        **f.ref, "approval_id": card["approval_id"], "digest": card["digest"], "allow": False,
    }))["accepted"]
    assert (await settle(f.client, f.ref, run))["error"] == "approval_denied"
    assert not f.reads and not f.uploads


async def test_upload_destination_requires_only_the_pr_and_a_separate_upload_approval(connected):
    f = connected
    f.deny_checks = True
    f.review, receipt, message = await _read_pr(f)
    assert receipt["succeeded"] and f.reads == [_PULL, _PULL]
    [reply] = f.model.scoped_outputs[message]
    pr = model_tool_output(reply)
    assert pr["purpose"] == "upload_evidence" and pr["body"] == ""
    assert f.http.pull["body"] not in json.dumps(reply)
    assert pr["files"] == [] and pr["checks"] == []
    assert pr["files_complete"] is False and pr["checks_complete"] is False
    assert pr["view_truncated"] is True and "workspace_review" not in pr
    assert (pr["repository_id"], pr["number"], pr["head_sha"]) == (42, 7, "a" * 40)
    full = pr_management_view(f.http.pull, "jarvis", "prueba", 7)
    assert pr["pr_revision"] == full["pr_revision"]
    f.args = _upload_arguments(f, pr)
    request, card = await _proposal(f)
    assert not (await decide(f.client, f.ref, f.review))["accepted"]
    assert (await decide(f.client, f.ref, card))["accepted"]
    [upload] = (await settle(f.client, f.ref, request["request_id"]))["action_receipts"]
    assert upload["succeeded"] and not upload["verified"]
    assert [data for _, data in f.uploads] == [_PAYLOAD] and not f.http.writes
    assert set(f.reads) == {_PULL, "/user", "/repos/jarvis/prueba"}


async def test_full_pr_review_never_falls_back_to_destination_when_checks_denied(connected):
    f = connected
    f.deny_checks = True
    _, receipt, _ = await _read_pr(f, destination_only=False)
    assert not receipt["succeeded"] and receipt["error"] == "github_request_rejected"
    checks = "/repos/jarvis/prueba/commits/" + "a" * 40 + "/check-runs?per_page=100"
    assert f.reads == [_PULL, checks]


@pytest.mark.parametrize(("change", "error"), [
    ("title", "github_review_changed"),
    ("closed", "github_pr_not_open"),
    ("fork", "github_pr_scope_invalid"),
])
async def test_upload_destination_rejects_unusable_or_changed_pull(connected, change, error):
    f = connected
    if change == "title":
        f.http.change_on_second_read = True
    elif change == "closed":
        f.http.pull["state"] = "closed"
    else:
        f.http.pull["head"]["repo"]["id"] += 1
    _, receipt, _ = await _read_pr(f)
    assert not receipt["succeeded"] and receipt["error"] == error
    assert set(f.reads) == {_PULL}
    if change == "title":
        assert f.reads == [_PULL, _PULL]


def test_upload_destination_cannot_request_a_workspace_review_or_another_purpose():
    tools = ProductTools(None)
    args = {"number": 7, "owner": "jarvis", "repository": "prueba", "login": "jarvis-ci",
            "account_id": 23, "connection_id": "d" * 32, "purpose": "upload_evidence"}
    tools.validate("github_pull_request", args)
    for extra in ({"project_id": "a" * 32}, {"purpose": "edit"}):
        with pytest.raises(ToolError):
            tools.validate("github_pull_request", {**args, **extra})


@pytest.mark.parametrize("origin", ["workspace", "composer"])
async def test_upload_pins_selected_bytes_and_does_not_edit_the_pr(evidence, origin):
    f = evidence
    selected = []
    if origin == "composer":
        row = await imported(f.client, f.ref, _PAYLOAD, _FILE)
        f.args.update(evidence_source=origin, evidence_path=_FILE,
                      attachment_id=row["attachment_id"])
        selected.append(row["attachment_id"])
        f.source.unlink()  # The chat copy must work with no matching worktree file.
    request, card = await _proposal(f, attachments=selected)
    assert not (await decide(f.client, f.ref, f.review))["accepted"]
    assert not (await decide(f.client, await new_session(f.client), card))["accepted"]
    with pytest.raises(RpcError, match="aprobación nueva"):
        await f.client.call("approvals.decide", {
            **f.ref, "approval_id": card["approval_id"], "digest": card["digest"],
            "allow": True, "remember": "session",
        })
    assert (await decide(f.client, f.ref, card))["accepted"]
    run = await settle(f.client, f.ref, request["request_id"])
    [receipt] = run["action_receipts"]
    assert receipt["succeeded"] and not receipt["verified"] and receipt["effect_status"] == "known"
    [reply] = f.model.scoped_outputs[request["message"]]
    result = model_tool_output(reply)
    assert result["status"] == "uploaded" and result["url"] == _URL
    assert result["public_access"] == "unverified" and result["mime"] == "image/png"
    assert result["byte_length"] == len(_PAYLOAD) and result["sha256"] == f.args["sha256"]
    assert _TOKEN not in json.dumps([reply, receipt])
    assert not (await decide(f.client, f.ref, card))["accepted"]
    assert (await f.client.call("runs.start", request))["run_id"] == request["request_id"]
    [(path, body)] = f.uploads
    assert body == _PAYLOAD
    assert parse_qs(urlsplit(path).query) == {
        "name": [_FILE], "repository_id": ["42"], "content_type": ["image/png"],
    }


async def test_rejecting_upload_leaves_no_publication_or_reusable_grant(evidence):
    f = evidence
    request, card = await _proposal(f)
    assert (await f.client.call("approvals.decide", {
        **f.ref, "approval_id": card["approval_id"], "digest": card["digest"], "allow": False,
    }))["accepted"]
    assert (await settle(f.client, f.ref, request["request_id"]))["error"] == "approval_denied"
    assert not (await decide(f.client, f.ref, card))["accepted"]
    assert not f.uploads and not f.backend.publications.unconfirmed()


@pytest.mark.parametrize("change", [
    "other_chat", "unselected", "stale_pr", "replacement", "last_moment", "disconnect",
])
async def test_changed_evidence_or_authority_never_reaches_upload(evidence, change):
    f = evidence
    selected = []
    if change in {"other_chat", "unselected"}:
        origin = await new_session(f.client) if change == "other_chat" else f.ref
        original = await imported(f.client, origin, _PAYLOAD, _FILE)
        # An identical file selected in this chat does not grant the referenced ID.
        same = await imported(f.client, f.ref, _PAYLOAD, _FILE)
        selected.append(same["attachment_id"])
        f.args.update(evidence_source="composer", evidence_path=_FILE,
                      attachment_id=original["attachment_id"])
    request, card = await _proposal(f, attachments=selected)

    def replace():
        f.source.write_bytes(_PAYLOAD[:-1] + bytes([_PAYLOAD[-1] ^ 1]))

    if change == "stale_pr":
        f.http.pull["title"] = "Revisión modificada"
    elif change == "replacement":
        replace()
    elif change == "last_moment":
        f.interrupt = replace
    elif change == "disconnect":
        f.interrupt = f.backend.credentials.revoke
    assert (await decide(f.client, f.ref, card))["accepted"]
    [receipt] = (await settle(f.client, f.ref, request["request_id"]))["action_receipts"]
    assert not receipt["succeeded"] and receipt["effect_status"] == "known"
    assert not f.uploads and not f.backend.publications.unconfirmed()
    if change == "last_moment":
        assert f.source.read_bytes() != _PAYLOAD
    elif change == "disconnect":
        assert not f.backend.credentials.status()["configured"]


async def test_evidence_metadata_reads_large_workspace_file_without_disclosing_bytes(evidence):
    f = evidence
    marker = b"UNIQUE_PRIVATE_FILE_BODY"
    payload = _PAYLOAD + marker * 8000
    f.source.write_bytes(payload)
    message = "Metadatos de archivo"
    f.model.scoped_calls[message] = [
        ("github_publication_files", {"evidence_path": f.args["evidence_path"]}),
    ]
    run = await f.client.call("runs.start", {**f.ref, "message": message})
    status = await settle(f.client, f.ref, run["run_id"])
    [reply] = f.model.scoped_outputs[message]
    assert marker.decode() not in json.dumps([reply, status])
    metadata = model_tool_output(reply)
    assert metadata == {"mime": "image/png", "evidence_path": f.args["evidence_path"],
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "evidence_source": "workspace", "byte_length": len(payload)}
    assert not f.uploads
    f.args.update(sha256=metadata["sha256"], byte_length=metadata["byte_length"])
    request, card = await _proposal(f)
    await decide(f.client, f.ref, card)
    await settle(f.client, f.ref, request["request_id"])
    assert [data for _, data in f.uploads] == [payload]


async def test_other_owner_cannot_review_or_approve_in_shared_chat(evidence, product_connection):
    from test_product_service import coordinate

    from jarvis_core.client_identity import ClientIdentity
    from jarvis_core.protocol import LocalRpcClient

    f = evidence
    service, _, _, _, _, clients = product_connection
    key = ClientIdentity.generate()
    review = await f.client.call("clients.review", {"public_key": key.public_key,
                                                   "scope": "owner", "expected_revision": 1})
    await f.client.call("clients.admit", {k: review[k] for k in ("review_id", "review_digest")})
    other = LocalRpcClient(service.directory, identity=key, max_frame_bytes=1024 * 1024)
    clients.append(other)
    await other.connect()
    await coordinate(f.client, f.ref, "session.member", {
        "member_id": key.client_id, "role": "collaborate", "expected_revision": 1,
    })
    request, card = await _proposal(f)
    assert (await other.call("approvals.list", f.ref))["approvals"] == []
    with pytest.raises(RpcError, match="dueño"):
        await decide(other, f.ref, card)
    assert (await decide(f.client, f.ref, card))["accepted"]
    [receipt] = (await settle(f.client, f.ref, request["request_id"]))["action_receipts"]
    assert receipt["error"] == "github_evidence_private_chat_required"
    assert not f.uploads


async def test_telegram_file_in_same_selection_cannot_be_passed_off_as_composer(
    evidence, product_connection,
):
    from jarvis_core.media_attachments import AttachmentScope

    service = product_connection[0]
    f = evidence
    local = await imported(f.client, f.ref, _PAYLOAD, _FILE)
    workspace_id = local["workspace_id"]
    store = service._media_stores[workspace_id]
    remote = store.ingest_bytes(
        AttachmentScope(f.ref["session_id"], workspace_id), _PAYLOAD, _FILE, "image/png",
        attachment_id=uuid4().hex, guard=lambda: None, source="telegram",
        ingress_run_id=uuid4().hex, source_kind="photo",
    )
    f.args.update(evidence_source="composer", evidence_path=_FILE,
                  attachment_id=remote.attachment_id)
    request, card = await _proposal(f, attachments=[local["attachment_id"], remote.attachment_id])
    await decide(f.client, f.ref, card)
    [receipt] = (await settle(f.client, f.ref, request["request_id"]))["action_receipts"]
    assert receipt["error"] == "github_evidence_not_selected"
    assert not f.uploads
