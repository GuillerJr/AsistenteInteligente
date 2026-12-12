"""A registered local checkout, a synthetic GitHub peer and separate signed approvals."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_product_github_pr import Peer
from test_product_projects import ReadRunner, repository
from test_product_projects import real_git as real_git
from test_product_service import (
    coordinate,
    decide,
    initialize,
    new_session,
    pending_approval,
    settle,
)
from test_product_service import product_connection as product_connection

from jarvis_core.product_github_pr import pr_management_view
from jarvis_core.product_github_workspace import (
    _checkout,
    adopt_workspace,
    linked_target,
    preview_workspace,
)
from jarvis_core.product_projects import (
    BoundedGitRunner,
    GitOutput,
    ProjectError,
    ProjectsBackend,
    ProjectsStore,
    RepositoryPin,
)
from jarvis_core.product_projects_github import (
    GitHubCredentialService,
    GitHubHTTPS,
    GitHubProjects,
    GitHubResponse,
)
from jarvis_core.state import SessionRef


class Checkout(ReadRunner):
    wrong_origin = False
    promisor = False
    branch = "feature/notes"

    async def run(self, pin, arguments, **options):
        if arguments[0] != "--no-replace-objects":
            return await super().run(pin, arguments, **options)
        options["authorize"]()
        if arguments[2] == "config":
            assert arguments[3:6] == ("--no-includes", "--name-only", "--get-regexp")
            if "partialclone" in arguments[6]:
                return GitOutput(0 if self.promisor else 1, b"", b"")
            if len(arguments) == 8:
                assert "jarvis/prueba" in arguments[7]
                if self.wrong_origin:
                    return GitOutput(1, b"", b"")
            return GitOutput(0, b"remote.origin.url\n", b"")
        if arguments[2] == "symbolic-ref":
            return GitOutput(0, f"refs/heads/{self.branch}\n".encode(), b"")
        assert arguments[2] == "for-each-ref"
        return GitOutput(0, b"", b"")


@pytest.fixture
def linked_fixture(tmp_path):
    root = repository(tmp_path)
    worktrees = tmp_path.resolve() / "worktrees"
    worktrees.mkdir(mode=0o700)
    store = ProjectsStore(tmp_path.resolve() / "private")
    projects = ProjectsBackend(store, worktrees, runner=Checkout())
    row = store.register("Proyecto", RepositoryPin.capture(root))
    link = {"workspace_id": "current", "owner_id": "host", "security_generation": 1,
            "parent_session_id": None, "members": []}
    workspace = {"path": str(root), "owner_id": "host", "workspace_id": "current",
                 "identity": row["pin"]["root_identity"]}
    coordination = SimpleNamespace(list_workspaces=lambda *a, **kw: [workspace])
    product = SimpleNamespace(projects=projects, binding=lambda *a: link, coordination=coordination)
    credentials = GitHubCredentialService()
    credentials.install("jarvis-synthetic-only")
    peer = Peer("edit")
    backend = GitHubProjects(credentials, transport=peer)
    ref = SessionRef(uuid4().hex, False)
    pull = {"owner": "jarvis", "repository": "prueba", "number": 7,
            **pr_management_view(peer.pull, "jarvis", "prueba", 7)}

    async def prepare():
        return await preview_workspace(product, backend, "host", ref, row["project_id"], pull,
                                       lambda: None)

    async def adopt(proposal, *, selected=ref, guard=lambda: None):
        return await adopt_workspace(product, backend, "host", selected, {
            **proposal, "owner": "jarvis", "repository": "prueba", "account_id": 23,
            "login": "jarvis-ci"}, guard)

    return SimpleNamespace(product=product, root=root, projects=projects, store=store, peer=peer,
                           link=link, backend=backend, ref=ref, prepare=prepare, adopt=adopt)


async def test_adopt_once_only_in_original_private_chat_and_survive_restart(linked_fixture):
    f = linked_fixture
    proposal = await f.prepare()
    concurrent = await f.prepare()
    assert f.store.binding(f.ref.session_id) is None
    with pytest.raises(ProjectError, match="workspace_review_changed"):
        await f.adopt(proposal, selected=SessionRef(uuid4().hex, False))
    receipt = await f.adopt(proposal)
    assert receipt["local_only"] and receipt["revision"] == 1
    assert not receipt["remote_write"] and not f.peer.writes
    with pytest.raises(ProjectError, match="workspace_review_changed"):
        await f.adopt(proposal)
    with pytest.raises(ProjectError, match="revision_conflict"):
        await f.adopt(concurrent)
    f.projects.store = ProjectsStore(f.store.document.directory)
    saved = linked_target(f.product, "host", f.ref)
    assert saved["head"] == "feature/notes" and saved["number"] == 7
    assert "jarvis-synthetic-only" not in f.store.document.path.read_text()
    f.link["security_generation"] += 1
    assert linked_target(f.product, "host", f.ref) is None


@pytest.mark.parametrize(("change", "reason"), [
    ("pr", "github_branch_pr_changed"),
    ("fork", "github_branch_pr_changed"),
    ("origin", "github_workspace_origin_mismatch"),
    ("dirty", "github_workspace_checkout_changed"),
    ("promisor", "github_workspace_config_unsupported"),
    ("branch", "github_workspace_branch_mismatch"),
    ("owner", "github_workspace_not_owned"),
    ("workspace", "github_workspace_review_changed"),
    ("expired", "github_workspace_review_changed"),
    ("tamper", "github_workspace_review_changed"),
    ("revoked", "github_credential_required"),
])
async def test_recheck_before_binding_without_git_or_remote_write(linked_fixture, change, reason):
    f = linked_fixture
    proposal = await f.prepare()
    if change == "pr":
        f.peer.pull["title"] = "Cambió"
    elif change == "fork":
        f.peer.pull["head"]["repo"]["id"] = 88
    elif change == "origin":
        f.projects.runner.wrong_origin = True
    elif change == "dirty":
        (f.root / "nota.txt").write_bytes(b"nuevo")
    elif change == "promisor":
        f.projects.runner.promisor = True
    elif change == "branch":
        f.projects.runner.branch = "main"
    elif change == "owner":
        f.link["members"] = ["otro"]
    elif change == "workspace":
        f.link["security_generation"] += 1
    elif change == "expired":
        f.backend.clock = lambda: float("inf")
    elif change == "tamper":
        proposal["head"] = "main"
    elif change == "revoked":
        f.backend.credentials.revoke()
    with pytest.raises(ProjectError, match=reason):
        await f.adopt(proposal)
    assert not f.peer.writes and f.store.binding(f.ref.session_id) is None


async def test_temporary_adoption_is_only_in_memory(linked_fixture):
    f = linked_fixture
    await f.adopt(await f.prepare())
    durable = f.store.binding(f.ref.session_id)
    previous = f.store.document.path.read_bytes()
    temporary_id = uuid4().hex
    transient = f.store.bind_session(temporary_id, durable["project_id"], temporary=True,
                                     pull_request=durable["pull_request"])
    transient["pull_request"]["head"] = "otro"
    assert f.store.binding(temporary_id, temporary=True)["pull_request"]["head"] == "feature/notes"
    assert f.store.document.path.read_bytes() == previous
    assert ProjectsStore(f.store.document.directory).binding(temporary_id, temporary=True) is None


async def test_git_checks_only_key_names_and_refuses_credential_urls(real_git):
    root, git = real_git
    runner = BoundedGitRunner()
    try:
        pin = RepositoryPin.capture(root)
        backend = ProjectsBackend(ProjectsStore(), root, runner=runner)
        target = {"owner": "jarvis", "repository": "prueba", "head": "main"}
        git("remote", "add", "origin", "https://github.com/jarvis/prueba.git")
        await _checkout(backend, pin, target, lambda: None)
        git("remote", "set-url", "origin", "https://example@github.com/jarvis/prueba.git")
        with pytest.raises(ProjectError, match="github_workspace_origin_mismatch"):
            await _checkout(backend, pin, target, lambda: None)
    finally:
        await runner.aclose()


async def test_review_and_adoption_have_separate_host_approvals(product_connection, monkeypatch):
    service, client, _, root, _, _ = product_connection
    http = Peer("edit")

    async def transport(_self, method, path, headers, body, *, before_dispatch):
        before_dispatch()
        if path.endswith("/check-runs?per_page=100"):
            return GitHubResponse(200, b'{"total_count":0,"check_runs":[]}')
        if path.endswith("/pulls/7/files?per_page=100"):
            return GitHubResponse(200, b"[]")
        return await http.request(method, path, headers, body)

    monkeypatch.setattr(GitHubHTTPS, "request", transport)
    await initialize(client)
    owner = await new_session(client)
    repo = repository(root)
    workspace = await coordinate(client, owner, "workspace.register", {
        "path": str(repo), "name": "Carpeta elegida"})
    ref = await new_session(client, workspace_id=workspace["workspace_id"])
    projects = service.product.projects
    monkeypatch.setattr(projects.runner, "run", Checkout().run)
    project = await projects.register(repo, "Proyecto")
    await client.call("product.projects", {**ref, "kind": "github.connect", "arguments": {
        "token": "jarvis-synthetic-only", "owner": "jarvis", "repository": "prueba",
    }})

    async def start(tool, args):
        run = (await client.call("product.tool.start", {**ref, "tool": tool,
            "request_id": uuid4().hex, "arguments": args}))["run_id"]
        return run, await pending_approval(client, ref, run)

    read, approval = await start("github_pull_request", {
        "number": 7, "project_id": project["project_id"]})
    await decide(client, ref, approval)
    await settle(client, ref, read)
    payload = (await client.call("product.tool.result", {**ref, "run_id": read}))["payload"]
    proposal = payload["workspace_review"]
    denied, reject = await start("github_publish", proposal)
    assert reject["digest"] != approval["digest"]
    await client.call("approvals.decide", {**ref, "approval_id": reject["approval_id"],
                                          "digest": reject["digest"], "allow": False})
    await settle(client, ref, denied)
    assert projects.store.binding(ref["session_id"]) is None
    run, grant = await start("github_publish", proposal)
    assert grant["digest"] != reject["digest"]
    assert "jarvis-synthetic-only" not in json.dumps(grant)
    await decide(client, ref, grant)
    [receipt] = (await settle(client, ref, run))["action_receipts"]
    assert receipt["succeeded"]
    assert projects.store.binding(ref["session_id"])["pull_request"]["number"] == 7
    assert not http.writes
