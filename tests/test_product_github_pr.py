"""PR management uses a synthetic GitHub peer and a real durable mutation ledger."""

import copy
import json

import pytest

from jarvis_core.product_github_pr import pr_management_view
from jarvis_core.product_projects import ProjectError
from jarvis_core.product_projects_github import (
    GitHubCredentialService,
    GitHubProjects,
    GitHubPublicationsStore,
    GitHubResponse,
)

_PREFIX = "/repos/jarvis/prueba"
_PULL = _PREFIX + "/pulls/7"
_URL = "https://github.com/jarvis/prueba/pull/7"
_HEAD = "a" * 40
_BASE = "b" * 40
_NEXT_BASE = "c" * 40
_MERGE = "d" * 40
_BLOB = "e" * 40


class Peer:
    def __init__(self, action):
        self.repo = {"id": 42, "full_name": "jarvis/prueba", "default_branch": "main"}
        self.pull = {
            "id": 71, "node_id": "PR_synthetic-71", "number": 7, "html_url": _URL,
            "head": {"ref": "feature/notes", "sha": _HEAD, "repo": dict(self.repo)},
            "base": {"ref": "main", "sha": _BASE, "repo": dict(self.repo)},
            "title": "Antes", "body": "Texto anterior", "updated_at": "2026-01-01T00:00:00Z",
            "state": "open", "draft": action == "ready", "merged": False, "mergeable": True,
            "requested_reviewers": [], "merge_commit_sha": None,
        }
        self.action = action
        self.writes = []
        self.loss = False
        self.wrong_result = False
        self.reads = 0
        self.change_on_second_read = False

    async def request(self, method, path, headers, body):
        assert headers["Authorization"] == "Bearer jarvis-synthetic-only"
        if method == "GET":
            if path == "/user":
                value = {"id": 23, "login": "jarvis-ci"}
            elif path == _PREFIX:
                value = self.repo
            elif path == _PULL:
                self.reads += 1
                if self.change_on_second_read and self.reads == 2:
                    self.pull["title"] = "Cambio concurrente"
                value = self.pull
            elif path == _PREFIX + "/git/ref/heads/main":
                value = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": _BASE}}
            elif path == _PREFIX + "/git/ref/heads/next/release":
                value = {"ref": "refs/heads/next/release",
                         "object": {"type": "commit", "sha": _NEXT_BASE}}
            elif path == _PREFIX + "/contents/evidencia/nota%20QA.md?ref=" + _HEAD:
                value = {"type": "file", "path": "evidencia/nota QA.md", "sha": _BLOB}
            else:
                pytest.fail(f"GET sintético fuera del contrato: {path}")
            return GitHubResponse(200, json.dumps(value).encode())

        arguments = json.loads(body)
        self.writes.append((method, path, arguments))
        if self.loss:
            raise TimeoutError("respuesta sintética perdida")
        status, value = self.apply(method, path, arguments)
        return GitHubResponse(status, json.dumps(value).encode())

    def apply(self, method, path, arguments):
        action = self.action
        if action == "update_branch":
            assert (method, path) == ("PUT", _PULL + "/update-branch")
            assert arguments == {"expected_head_sha": _HEAD}
            return 202, {"message": "Updating pull request branch."}
        self.pull["updated_at"] = "2026-01-01T00:00:01Z"
        if action == "change_base":
            assert (method, path, arguments) == ("PATCH", _PULL, {"base": "next/release"})
            self.pull["base"].update(ref="next/release", sha=_NEXT_BASE)
        elif action == "edit":
            assert (method, path) == ("PATCH", _PULL)
            assert arguments == {"title": "Título revisado", "body": ""}
            if not self.wrong_result:
                self.pull.update(title="Título revisado", body=None)
        elif action == "request_review":
            assert (method, path) == ("POST", _PULL + "/requested_reviewers")
            assert arguments == {"reviewers": ["peer-one", "peer-two"]}
            self.pull["requested_reviewers"] = [{"login": "Peer-One"}, {"login": "peer-two"}]
            return 201, self.pull
        elif action == "attach_evidence":
            assert (method, path) == ("POST", _PREFIX + "/issues/7/comments")
            expected_url = f"https://github.com/jarvis/prueba/blob/{_HEAD}/evidencia/nota%20QA.md"
            assert arguments == {"body": f"Evidencia revisada en el commit `{_HEAD}`.\n\n"
                                         f"[Archivo fijado](<{expected_url}>)\n\nNota: `QA local`"}
            return 201, {"id": 99, "body": arguments["body"], "user": {"id": 23},
                         "html_url": _URL + "#issuecomment-99"}
        elif action == "ready":
            assert (method, path) == ("POST", "/graphql")
            assert arguments["variables"] == {"id": self.pull["node_id"]}
            assert "markPullRequestReadyForReview" in arguments["query"]
            self.pull["draft"] = False
            return 200, {"data": {"markPullRequestReadyForReview": {
                "pullRequest": {"id": self.pull["node_id"], "isDraft": False},
            }}}
        elif action == "close":
            assert (method, path, arguments) == ("PATCH", _PULL, {"state": "closed"})
            self.pull["state"] = "closed"
        elif action == "merge":
            assert (method, path) == ("PUT", _PULL + "/merge")
            assert arguments == {"sha": _HEAD, "merge_method": "squash"}
            self.pull.update(state="closed", merged=True, merge_commit_sha=_MERGE)
            self.pull["base"]["sha"] = _MERGE
            return 200, {"merged": True, "sha": _MERGE}
        else:
            pytest.fail(f"Acción sintética fuera del contrato: {action}")
        return 200, self.pull


_ACTION_ARGS = {
    "update_branch": {},
    "change_base": {"base": "next/release", "expected_base_sha": _NEXT_BASE},
    "edit": {"title": "Título revisado", "body": ""},
    "request_review": {"reviewers": ["peer-one", "peer-two"]},
    "attach_evidence": {"evidence_path": "evidencia/nota QA.md", "evidence_sha": _BLOB,
                        "note": "QA local"},
    "ready": {}, "close": {}, "merge": {"merge_method": "squash"},
}


def setup(tmp_path, action):
    peer = Peer(action)
    credentials = GitHubCredentialService()
    credentials.install("jarvis-synthetic-only")
    store = GitHubPublicationsStore(tmp_path.resolve() / "private")
    api = GitHubProjects(credentials, store, transport=peer)
    view = pr_management_view(peer.pull, "jarvis", "prueba", 7)
    args = {"action": action, "owner": "jarvis", "repository": "prueba",
            "repository_id": 42, "account_id": 23, "login": "jarvis-ci", "number": 7,
            "expected_head_sha": view["head_sha"], "expected_pr_revision": view["pr_revision"],
            **copy.deepcopy(_ACTION_ARGS[action])}
    return api, peer, store, args


async def act(api, args, authorize=lambda: None):
    return await api.manage_pull_request(args, session_id="synthetic-chat", run_id="synthetic-run",
                                         authorize=authorize, cancellation=None)


@pytest.mark.parametrize("action", _ACTION_ARGS)
async def test_pr_action_dispatches_only_the_reviewed_request_and_records_receipt(tmp_path, action):
    api, peer, store, args = setup(tmp_path, action)
    checks = []
    result = await act(api, args, lambda: checks.append("guard"))
    assert result["succeeded"] and result["effect_status"] == "known"
    assert len(peer.writes) == 1 and len(checks) >= 2
    if action == "update_branch":
        assert result["status"] == "accepted" and not result["branch_update_confirmed"]
        assert not result["verified"]
        with pytest.raises(ProjectError, match="github_branch_update_pending"):
            await act(api, args)
        assert len(peer.writes) == 1
    else:
        assert result["status"] == "confirmed" and result["verified"]
        assert result["pr_revision"] != args["expected_pr_revision"]
    durable = GitHubPublicationsStore(store.document.directory).get(result["operation_id"])
    assert durable["phase"] == "completed"
    assert b"jarvis-synthetic-only" not in store.document.path.read_bytes()


@pytest.mark.parametrize("change", ["head", "metadata", "concurrent", "fork", "repository", "base"])
async def test_pr_action_blocks_changed_destination_or_revision_before_dispatch(tmp_path, change):
    api, peer, store, args = setup(tmp_path, "change_base")
    if change == "head":
        peer.pull["head"]["sha"] = "1" * 40
    elif change == "metadata":
        peer.pull["title"] = "Revisión cambiada"
    elif change == "concurrent":
        peer.change_on_second_read = True
    elif change == "fork":
        peer.pull["head"]["repo"]["id"] = 56
    elif change == "repository":
        peer.repo["id"] = 56
    else:
        args["expected_base_sha"] = "1" * 40
    with pytest.raises(ProjectError, match=r"(review_changed|scope_invalid|destination_changed)"):
        await act(api, args)
    assert not peer.writes and not store.unconfirmed()


async def test_pr_action_denial_never_mutates(tmp_path):
    api, peer, store, args = setup(tmp_path, "edit")

    def deny():
        raise ProjectError("synthetic_revoked")

    with pytest.raises(ProjectError, match="synthetic_revoked"):
        await act(api, args, deny)
    assert not peer.writes and not store.unconfirmed()


@pytest.mark.parametrize("problem", ["loss", "wrong_result"])
async def test_pr_uncertain_write_is_durable_and_cannot_repeat(tmp_path, problem):
    api, peer, store, args = setup(tmp_path, "edit")
    setattr(peer, problem, True)
    result = await act(api, args)
    assert not result["succeeded"] and result["effect_status"] == "unknown"
    durable = GitHubPublicationsStore(store.document.directory).get(result["operation_id"])
    assert durable["phase"] in {"dispatched", "unknown"}
    args["expected_pr_revision"] = pr_management_view(
        peer.pull, "jarvis", "prueba", 7,
    )["pr_revision"]
    with pytest.raises(ProjectError, match="unconfirmed"):
        await act(api, args)
    assert len(peer.writes) == 1


@pytest.mark.parametrize(("action", "change", "reason"), [
    ("ready", {"draft": False}, "not_draft"),
    ("merge", {"draft": True}, "not_mergeable"),
    ("merge", {"mergeable": False}, "not_mergeable"),
    ("edit", {"state": "closed"}, "not_open"),
])
async def test_pr_action_requires_exact_eligible_state(tmp_path, action, change, reason):
    api, peer, _, args = setup(tmp_path, action)
    peer.pull.update(change)
    args["expected_pr_revision"] = pr_management_view(
        peer.pull, "jarvis", "prueba", 7,
    )["pr_revision"]
    with pytest.raises(ProjectError, match=reason):
        await act(api, args)
    assert not peer.writes


@pytest.mark.parametrize("changes", [
    {"evidence_path": "../private.txt"}, {"evidence_path": ".env"},
    {"note": "Texto ` con enlace"}, {"evidence_sha": "1" * 40},
    {"evidence_path": "evidencia/nota QA.md", "url": "https://example.com"},
])
async def test_evidence_requires_safe_path_exact_blob_and_literal_note(tmp_path, changes):
    api, peer, _, args = setup(tmp_path, "attach_evidence")
    with pytest.raises(ProjectError, match=r"(evidence|action)"):
        await act(api, {**args, **changes})
    assert not peer.writes


def test_public_management_snapshot_exposes_revision_and_never_private_pr_content():
    peer = Peer("edit")
    view = pr_management_view(peer.pull, "jarvis", "prueba", 7)
    assert view["repository_id"] == 42 and view["head_ref"] == "feature/notes"
    assert view["base_sha"] == _BASE and view["pr_revision"]
    assert not {"body", "title", "node_id", "updated_at", "pull_id"} & view.keys()
    peer.pull["head"]["repo"]["full_name"] = "fork/prueba"
    assert pr_management_view(peer.pull, "jarvis", "prueba", 7) == {}
