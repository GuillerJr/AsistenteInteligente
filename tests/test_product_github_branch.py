"""Review and commit selected changes through a synthetic GitHub peer."""

import hashlib
import json

import pytest
from test_product_projects import real_git as real_git
from test_product_projects import repository

from jarvis_core.product_github_branch import publication_file_manifest
from jarvis_core.product_github_pr import pr_management_view
from jarvis_core.product_projects import GitOutput, ProjectError, ProjectsBackend, ProjectsStore
from jarvis_core.product_projects_github import (
    GitHubCredentialService,
    GitHubProjects,
    GitHubResponse,
)

_HEAD = "a" * 40
_COMMIT = "b" * 40
_PARENT = "c" * 40
_BRANCH = "trabajo/revisado"
_PREFIX = "/repos/jarvis/fixture"


class LocalReadPeer:
    def __init__(self):
        self.head = _HEAD
        self.tracked = {"nota.txt": self.blob(b"uno\n"), "borrar.txt": self.blob(b"antes\n")}
        self.index = dict(self.tracked)
        self.ignored = set()
        self.promisor = False

    @staticmethod
    def blob(raw):
        return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()

    async def run(self, pin, args, **options):
        if options.get("authorize") is not None:
            options["authorize"]()
        pin.assert_current()
        if args == ("rev-parse", "--is-inside-work-tree"):
            return GitOutput(0, b"true\n", b"")
        if args[:2] == ("--no-replace-objects", "check-ignore"):
            assert args[2:5] == ("--quiet", "--no-index", "--") and args[5].startswith("./")
            return GitOutput(0 if args[5][2:] in self.ignored else 1, b"", b"")
        assert args[:2] == ("--no-replace-objects", "--literal-pathspecs")
        command = args[2]
        if command == "config":
            return GitOutput(0 if self.promisor else 1, b"", b"")
        if command == "rev-parse":
            return GitOutput(0, (self.head + "\n").encode(), b"")
        paths = args[args.index("--") + 1:]
        if command == "ls-tree":
            raw = [f"100644 blob {self.tracked[path]}\t{path}\0" for path in paths
                   if path in self.tracked]
        else:
            assert command == "ls-files"
            raw = [f"100644 {self.index[path]} 0\t{path}\0" for path in paths if path in self.index]
        return GitOutput(0, "".join(raw).encode(), b"")


class GitHubPeer:
    def __init__(self):
        self.refs = {"main": _PARENT, _BRANCH: _HEAD}
        self.posts = []
        self.change_head_at_dispatch = False
        self.repo = {"id": 7, "full_name": "jarvis/fixture", "default_branch": "main",
                     "node_id": "R_7"}
        self.pr = {"number": 4, "id": 100, "node_id": "PR_4", "state": "open",
                   "html_url": "https://github.com/jarvis/fixture/pull/4",
                   "title": "Trabajo original", "body": None, "draft": False, "merged": False,
                   "updated_at": "2026-11-09T00:00:00Z",
                   "head": {"ref": _BRANCH, "sha": _HEAD, "repo": self.repo},
                   "base": {"ref": "main", "sha": _PARENT, "repo": self.repo}}

    def ref(self, branch):
        return {"ref": "refs/heads/" + branch, "node_id": "REF_" + branch,
                "object": {"type": "commit", "sha": self.refs[branch]}}

    def graph_ref(self, branch):
        return {"id": "REF_" + branch, "name": branch, "prefix": "refs/heads/",
                "target": {"oid": self.refs[branch]}}

    async def request(self, method, path, headers, body):
        assert headers["Authorization"] == "Bearer fixture-credential"
        if method == "GET":
            assert not body
            if path == _PREFIX:
                row = self.repo
            elif path == "/user":
                row = {"id": 9, "login": "fixture"}
            elif path.startswith(_PREFIX + "/git/matching-refs/heads/"):
                branch = path.split("/heads/", 1)[1]
                row = [self.ref(name) for name in self.refs if name.startswith(branch)]
            elif path == _PREFIX + "/pulls/4":
                row = self.pr
            else:
                assert path.startswith(_PREFIX + "/git/ref/heads/")
                row = self.ref(path.split("/heads/", 1)[1])
        else:
            assert method == "POST" and path == "/graphql"
            request = json.loads(body)
            self.posts.append(request)
            fields = request["variables"]["input"]
            if "createRef" in request["query"]:
                assert fields["repositoryId"] == "R_7"
                branch = fields["name"].removeprefix("refs/heads/")
                assert branch not in self.refs
                self.refs[branch] = fields["oid"]
                row = {"data": {"createRef": {"ref": self.graph_ref(branch)}}}
            else:
                assert fields["branch"] == {"id": "REF_" + _BRANCH}
                if self.change_head_at_dispatch:
                    self.refs[_BRANCH] = _PARENT
                if fields["expectedHeadOid"] != self.refs[_BRANCH]:
                    row = {"errors": [{"type": "STALE_DATA"}]}
                else:
                    self.refs[_BRANCH] = _COMMIT
                    row = {"data": {"createCommitOnBranch": {
                        "ref": self.graph_ref(_BRANCH), "commit": {
                            "oid": _COMMIT, "parents": {"nodes": [{"oid": _HEAD}]},
                        },
                    }}}
        return GitHubResponse(200, json.dumps(row).encode())


@pytest.fixture
def branch_fixture(tmp_path):
    root = repository(tmp_path)
    worktrees = tmp_path.resolve() / "worktrees"
    worktrees.mkdir(mode=0o700)
    projects = ProjectsBackend(ProjectsStore(), worktrees, runner=LocalReadPeer())
    credentials = GitHubCredentialService()
    credentials.install("fixture-credential")
    peer = GitHubPeer()
    github = GitHubProjects(credentials, transport=peer)
    return root, projects, peer, github


_CONNECTION = {"owner": "jarvis", "repository": "fixture", "repository_id": 7,
               "account_id": 9, "login": "fixture"}


async def publish(github, projects, arguments, *, authorize=lambda: None):
    return await github.publish_branch_action(
        {**_CONNECTION, **arguments}, projects=projects, session_id="sesion", run_id="run",
        authorize=authorize,
    )


async def publication(branch_fixture, *, paths=None):
    root, projects, _, _ = branch_fixture
    project = await projects.register(root, "Proyecto sintético")
    (root / "nota.txt").write_bytes(b"dos\n")
    selector = await publication_file_manifest(
        projects, project["project_id"], paths or ["nota.txt"])
    return {"action": "publish_branch", "head": _BRANCH, "expected_head_sha": selector["head_sha"],
            "title": "Cambios revisados", "project_id": selector["project_id"],
            "files": selector["files"]}


async def test_create_branch_uses_repository_id_and_exact_base(branch_fixture):
    _, projects, peer, github = branch_fixture
    args = {"action": "create_branch", "head": "otra/rama", "base": "main",
            "expected_base_sha": _PARENT}
    result = await publish(github, projects, args)
    assert result["branch_created"] and result["head_sha"] == _PARENT
    assert peer.refs["otra/rama"] == _PARENT
    assert peer.posts[0]["variables"]["input"] == {
        "repositoryId": "R_7", "name": "refs/heads/otra/rama", "oid": _PARENT,
    }
    with pytest.raises(ProjectError, match="branch_already_exists"):
        await publish(github, projects, args)
    with pytest.raises(ProjectError, match="branch_revision_changed"):
        await publish(github, projects, {**args, "head": "revision-anterior",
                                        "expected_base_sha": _HEAD})
    assert len(peer.posts) == 1


async def test_selected_add_modify_delete_extends_exact_existing_pr_branch(branch_fixture):
    root, projects, peer, github = branch_fixture
    (root / "binario.dat").write_bytes(b"\0\xff")
    args = await publication(branch_fixture, paths=["nota.txt", "binario.dat", "borrar.txt"])
    view = pr_management_view(peer.pr, "jarvis", "fixture", 4)
    assert view
    args.update(number=4, expected_pr_revision=view["pr_revision"])
    before_index = dict(projects.runner.index)
    with pytest.raises(ProjectError, match="pr_changed"):
        await publish(github, projects, {**args, "expected_pr_revision": "0" * 64})
    assert not peer.posts
    result = await publish(github, projects, args)
    assert result["verified"] and result["number"] == 4 and result["head_sha"] == _COMMIT
    assert peer.posts[0]["variables"]["input"] == {
        "branch": {"id": "REF_" + _BRANCH}, "expectedHeadOid": _HEAD,
        "message": {"headline": "Cambios revisados"}, "fileChanges": {
            "additions": [{"path": "nota.txt", "contents": "ZG9zCg=="},
                          {"path": "binario.dat", "contents": "AP8="}],
            "deletions": [{"path": "borrar.txt"}],
        },
    }
    assert projects.runner.index == before_index and projects.runner.head == _HEAD
    assert (root / "nota.txt").read_bytes() == b"dos\n" and not (root / "borrar.txt").exists()


async def test_manifest_cannot_publish_changed_bytes_or_bypass_authority(branch_fixture):
    root, projects, peer, github = branch_fixture
    args = await publication(branch_fixture)

    def denied():
        raise ProjectError("synthetic_denial")

    with pytest.raises(ProjectError, match="synthetic_denial"):
        await publish(github, projects, args, authorize=denied)
    (root / "nota.txt").write_bytes(b"tres")
    with pytest.raises(ProjectError, match="source_changed"):
        await publish(github, projects, args)
    projects.runner.head = _PARENT
    with pytest.raises(ProjectError, match="local_head_changed"):
        await publish(github, projects, args)
    assert not peer.posts and not github.publications.unconfirmed()


async def test_branch_cas_conflict_never_replays_uncertain_effect(branch_fixture):
    _, projects, peer, github = branch_fixture
    args = await publication(branch_fixture)
    peer.change_head_at_dispatch = True
    result = await publish(github, projects, args)
    assert not result["verified"] and result["effect_status"] == "unknown"
    peer.refs[_BRANCH] = _HEAD
    with pytest.raises(ProjectError, match="previous_publication_unconfirmed"):
        await publish(github, projects, args)
    assert len(peer.posts) == 1


async def test_branch_manifest_rejects_unsafe_sources(branch_fixture):
    root, projects, _, _ = branch_fixture
    args = await publication(branch_fixture)
    project = args["project_id"]
    for path in (".env", "./nota.txt", "auth.json", ".github/workflows/ci.yml"):
        with pytest.raises(ProjectError, match="path_invalid"):
            await publication_file_manifest(projects, project, [path])
    with pytest.raises(ProjectError, match="path_invalid"):
        await publication_file_manifest(projects, project, ["nota.txt", "NOTA.txt"])
    projects.runner.ignored.add("nota.txt")
    with pytest.raises(ProjectError, match="ignored_or_unreadable_file"):
        await publication_file_manifest(projects, project, ["nota.txt"])
    projects.runner.ignored.clear()
    (root / "link").symlink_to(root / "nota.txt")
    with pytest.raises(ProjectError, match="source_unsafe"):
        await publication_file_manifest(projects, project, ["link"])
    for permissions in (0o700, 0o641, 0o650):
        (root / "nota.txt").chmod(permissions)
        with pytest.raises(ProjectError, match="file_mode_unsupported"):
            await publication_file_manifest(projects, project, ["nota.txt"])
    (root / "nota.txt").chmod(0o600)
    projects.runner.index["nota.txt"] = projects.runner.blob(b"staged only")
    with pytest.raises(ProjectError, match="split_index_unsupported"):
        await publication_file_manifest(projects, project, ["nota.txt"])
    projects.runner.promisor = True
    with pytest.raises(ProjectError, match="partial_clone_unsupported"):
        await publication_file_manifest(projects, project, ["nota.txt"])


async def test_real_git_branch_manifest_preserves_index_and_head(real_git, tmp_path):
    root, git = real_git
    worktrees = tmp_path.resolve() / "worktrees"
    worktrees.mkdir(mode=0o700)
    projects = ProjectsBackend(ProjectsStore(), worktrees)
    try:
        row = await projects.register(root, "Proyecto sintético")
        file = root / "nota.txt"
        file.write_text("Cambio observado\n")
        index = (root / ".git" / "index").read_bytes()
        head = git("rev-parse", "HEAD")
        manifest = await publication_file_manifest(projects, row["project_id"], ["nota.txt"])
        assert manifest["head_sha"] == head == git("rev-parse", "HEAD")
        assert manifest["files"] == [{"path": "nota.txt", "bytes": len(file.read_bytes()),
                                      "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}]
        (root / ".gitignore").write_text("blocked.txt\n")
        (root / "blocked.txt").write_text("No se publica\n")
        with pytest.raises(ProjectError, match="github_branch_ignored_or_unreadable_file"):
            await publication_file_manifest(projects, row["project_id"], ["blocked.txt"])
        assert (root / ".git" / "index").read_bytes() == index
        assert git("diff", "--cached", "--name-only") == ""
    finally:
        await projects.aclose()
