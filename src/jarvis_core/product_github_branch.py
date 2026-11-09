"""Publish explicitly selected literal worktree changes to one GitHub branch."""

from __future__ import annotations

import base64
import hashlib
import re
from urllib.parse import quote

from jarvis_core.product_projects import ProjectError, RepositoryPin, _read_at, _text
from jarvis_core.workspace import WorkspaceError, _parts

_HEAD = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_GIT_OPTIONS = ("--no-replace-objects", "--literal-pathspecs")
_REF_FIELDS = "id name prefix target { oid }"
_CREATE_REF = (
    "mutation JarvisCreateBranch($input: CreateRefInput!) { "
    "createRef(input: $input) { ref { " + _REF_FIELDS + " } } }"
)
_CREATE_COMMIT = (
    "mutation JarvisPublishBranch($input: CreateCommitOnBranchInput!) { "
    "createCommitOnBranch(input: $input) { ref { " + _REF_FIELDS + " } "
    "commit { oid parents(first: 2) { nodes { oid } } } } }"
)
MAX_BRANCH_FILES = 12
MAX_BRANCH_BYTES = 32_000
MAX_BRANCH_PATH_BYTES = 512


def _oid(value):
    if not isinstance(value, str) or _HEAD.fullmatch(value) is None:
        raise ProjectError("github_branch_revision_invalid")
    return value


def _node_id(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 256
            or not value.isascii() or not value.isprintable() or " " in value):
        raise ProjectError("github_branch_reference_invalid")
    return value


def _file_paths(paths):
    if type(paths) is not list or not 1 <= len(paths) <= MAX_BRANCH_FILES:
        raise ProjectError("github_branch_manifest_invalid")
    seen = set()
    for path in paths:
        try:
            parts = _parts(path)
            if len(path.encode()) > MAX_BRANCH_PATH_BYTES or not path.isprintable():
                raise WorkspaceError("github_branch_path_invalid")
        except (WorkspaceError, UnicodeError):
            raise ProjectError("github_branch_path_invalid") from None
        canonical = tuple(part.casefold() for part in parts)
        if (canonical[:2] == (".github", "workflows")
                or any(canonical[:len(other)] == other or other[:len(canonical)] == canonical
                       for other in seen)):
            raise ProjectError("github_branch_path_invalid")
        seen.add(canonical)


def _manifest(files):
    if type(files) is not list or not 1 <= len(files) <= MAX_BRANCH_FILES:
        raise ProjectError("github_branch_manifest_invalid")
    total = 0
    for row in files:
        if (type(row) is not dict or set(row) != {"path", "sha256", "bytes"}
                or type(row["bytes"]) is not int or not 0 <= row["bytes"] <= MAX_BRANCH_BYTES):
            raise ProjectError("github_branch_manifest_invalid")
        sha = row["sha256"]
        if sha is None:
            if row["bytes"] != 0:
                raise ProjectError("github_branch_manifest_invalid")
        elif not isinstance(sha, str) or _SHA256.fullmatch(sha) is None:
            raise ProjectError("github_branch_manifest_invalid")
        total += row["bytes"]
    if total > MAX_BRANCH_BYTES:
        raise ProjectError("github_branch_manifest_limit")
    paths = [file["path"] for file in files]
    _file_paths(paths)
    return paths


def _git_entries(raw, *, index=False):
    entries = {}
    try:
        for record in raw.split(b"\0"):
            if not record:
                continue
            metadata, name = record.split(b"\t", 1)
            mode, second, third = metadata.decode("ascii").split()
            oid, discriminator = (second, third) if index else (third, second)
            path = name.decode("utf-8")
            if (mode != "100644" or discriminator != ("0" if index else "blob")
                    or path in entries):
                raise ProjectError("github_branch_file_mode_unsupported")
            entries[path] = _oid(oid)
    except (ValueError, UnicodeError) as error:
        if isinstance(error, ProjectError):
            raise
        raise ProjectError("github_branch_git_metadata_invalid") from None
    return entries


async def _capture_changes(projects, project_id, paths, *, expected_head=None,
                           expected_files=None, authorize=None, cancellation=None):
    row = projects.store.get(project_id)
    if row["archived"]:
        raise ProjectError("github_branch_project_unavailable")
    pin = RepositoryPin.from_json(row["pin"])
    options = {"authorize": authorize, "cancellation": cancellation}
    # A partial-clone promisor can fetch objects implicitly even during reads.
    promisor = await projects.runner.run(pin, (
        *_GIT_OPTIONS, "config", "--no-includes", "--name-only", "--get-regexp",
        r"^(extensions\.partialclone|remote\..*\.promisor)$",
    ), **options)
    if promisor.returncode != 1:
        raise ProjectError("github_branch_partial_clone_unsupported")

    async def read_head():
        current = await projects._git(pin, *_GIT_OPTIONS, "rev-parse", "--verify", "HEAD",
                                      **options)
        try:
            return _oid(current.decode("ascii").strip())
        except UnicodeError:
            raise ProjectError("github_branch_revision_invalid") from None

    head = await read_head()
    if expected_head is not None and expected_head != head:
        raise ProjectError("github_branch_local_head_changed")
    baseline = _git_entries(await projects._git(
        pin, *_GIT_OPTIONS, "ls-tree", "-z", "--full-tree", head, "--", *paths, **options))
    staged = _git_entries(await projects._git(
        pin, *_GIT_OPTIONS, "ls-files", "--stage", "-z", "--", *paths, **options), index=True)
    if (baseline.keys() | staged.keys()) - set(paths):
        raise ProjectError("github_branch_path_invalid")
    manifest, additions, deletions = [], [], []
    remaining = MAX_BRANCH_BYTES
    for path in paths:
        # check-ignore rejects pathspec magic, including --literal-pathspecs.
        # The relative prefix keeps a filename beginning with ':' literal.
        ignored = await projects.runner.run(pin, (
            "--no-replace-objects", "check-ignore", "--quiet", "--no-index", "--", "./" + path,
        ), **options)
        if ignored.returncode != 1:
            raise ProjectError("github_branch_ignored_or_unreadable_file")
        try:
            with projects._parent(pin, path) as (parent, name):
                raw, mode = _read_at(parent, name, limit=remaining)
        except FileNotFoundError:
            raw = None
        except OSError:
            raise ProjectError("github_branch_source_unsafe") from None
        original, index_oid = baseline.get(path), staged.get(path)
        if raw is None:
            if original is None:
                raise ProjectError("github_branch_source_changed")
            oid = None
            deletions.append({"path": path})
            manifest.append({"path": path, "sha256": None, "bytes": 0})
        else:
            if mode & 0o111:
                raise ProjectError("github_branch_file_mode_unsupported")
            oid = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw,
                               usedforsecurity=False).hexdigest()
            additions.append({"path": path, "contents": base64.b64encode(raw).decode("ascii")})
            manifest.append({"path": path, "sha256": hashlib.sha256(raw).hexdigest(),
                             "bytes": len(raw)})
            remaining -= len(raw)
        if oid == original:
            raise ProjectError("github_branch_no_change")
        if index_oid not in (original, oid):
            raise ProjectError("github_branch_split_index_unsupported")
    if expected_files is not None and manifest != expected_files:
        raise ProjectError("github_branch_source_changed")
    if await read_head() != head:
        raise ProjectError("github_branch_local_head_changed")
    pin.assert_current()
    if projects.store.get(project_id) != row:
        raise ProjectError("github_branch_project_changed")
    return head, manifest, {"additions": additions, "deletions": deletions}


async def publication_file_manifest(projects, project_id, paths):
    """Describe only explicitly selected, publishable bytes in the pinned checkout."""
    _file_paths(paths)
    head, files, _ = await _capture_changes(projects, project_id, paths)
    return {"project_id": project_id, "head_sha": head, "files": files}


def _graphql_ref(response, field, branch):
    if not isinstance(response, dict) or response.get("errors"):
        raise ProjectError("github_branch_effect_unconfirmed")
    data = response.get("data")
    mutation = data.get(field) if isinstance(data, dict) else None
    ref = mutation.get("ref") if isinstance(mutation, dict) else None
    target = ref.get("target") if isinstance(ref, dict) else None
    if (not isinstance(target, dict) or ref.get("name") != branch
            or ref.get("prefix") != "refs/heads/"):
        raise ProjectError("github_branch_effect_unconfirmed")
    return mutation, _node_id(ref.get("id")), _oid(target.get("oid"))


class GitHubBranchPublication:
    async def _branch_reference(self, prefix, branch, credential):
        from jarvis_core.product_projects_github import _reference_head

        ref = await self._request("GET", prefix + "/git/ref/heads/" + quote(branch, safe="/"),
                                  credential)
        return _reference_head(ref, "refs/heads/" + branch), _node_id(ref.get("node_id"))

    async def _publication_pr(self, args, prefix, branch, head, credential):
        from jarvis_core.product_github_pr import pr_management_view

        number, revision = args.get("number"), args.get("expected_pr_revision")
        if (type(number) is not int or not 1 <= number < 2**31
                or not isinstance(revision, str) or _SHA256.fullmatch(revision) is None):
            raise ProjectError("github_branch_pr_invalid")
        row = await self._request("GET", prefix + f"/pulls/{number}", credential)
        view = pr_management_view(row, args["owner"], args["repository"], number)
        if (view.get("pr_revision") != revision or view.get("head_ref") != branch
                or view.get("head_sha") != head or view.get("state") != "open"
                or view.get("merged") is not False
                or view.get("repository_id") != args["repository_id"]):
            raise ProjectError("github_branch_pr_changed")
        return {"number": number, "pr_revision": revision}

    async def publish_branch_action(self, args, *, projects, session_id, run_id, authorize,
                                    cancellation=None):
        from jarvis_core.product_projects_github import _branch

        action = args.get("action")
        if action not in ("create_branch", "publish_branch"):
            raise ProjectError("github_branch_action_invalid")
        branch = _branch(args["head"])
        if not callable(authorize):
            raise ProjectError("github_authority_required")
        pr_fields = {"number", "expected_pr_revision"} & args.keys()
        if pr_fields and (action != "publish_branch" or len(pr_fields) != 2):
            raise ProjectError("github_branch_pr_invalid")
        async with self._lock:
            credential = self.credentials.current()
            prefix, repository = await self._mutation_identity(args, credential)

            def guard():
                if cancellation is not None and cancellation.is_set():
                    raise ProjectError("github_publication_cancelled")
                authorize()
                self.credentials.assert_current(credential)

            pr_state = {}
            if action == "create_branch":
                base = _branch(args["base"])
                expected = _oid(args["expected_base_sha"])
                if base == branch:
                    raise ProjectError("github_branch_already_exists")
                base_ref = await self._branch_reference(prefix, base, credential)
                refs = await self._request("GET", prefix + "/git/matching-refs/heads/"
                                           + quote(branch, safe="/"), credential)
                if not isinstance(refs, list) or any(not isinstance(item, dict) for item in refs):
                    raise ProjectError("github_branch_reference_invalid")
                ref_name = "refs/heads/" + branch
                if any(item.get("ref") == ref_name for item in refs):
                    raise ProjectError("github_branch_already_exists")
                if (base_ref[0] != expected
                        or await self._branch_reference(prefix, base, credential) != base_ref):
                    raise ProjectError("github_branch_revision_changed")
                field, query = "createRef", _CREATE_REF
                variables = {"repositoryId": _node_id(repository.get("node_id")),
                             "name": ref_name, "oid": expected}
                branch_id = None
            else:
                expected = _oid(args["expected_head_sha"])
                title = _text(args["title"], 256)
                if "\n" in title or "\r" in title:
                    raise ProjectError("github_branch_title_invalid")
                paths = _manifest(args["files"])
                current, branch_id = await self._branch_reference(prefix, branch, credential)
                if current != expected:
                    raise ProjectError("github_branch_revision_changed")
                _, _, changes = await _capture_changes(
                    projects, args["project_id"], paths, expected_head=expected,
                    expected_files=args["files"], authorize=guard, cancellation=cancellation)
                if pr_fields:
                    pr_state = await self._publication_pr(
                        args, prefix, branch, expected, credential)
                field, query = "createCommitOnBranch", _CREATE_COMMIT
                variables = {"branch": {"id": branch_id}, "expectedHeadOid": expected,
                             "message": {"headline": title}, "fileChanges": changes}

            async def confirm(response):
                mutation, ref_id, head = _graphql_ref(response, field, branch)
                if action == "create_branch":
                    if head != expected:
                        raise ProjectError("github_branch_effect_unconfirmed")
                else:
                    commit = mutation.get("commit")
                    if (ref_id != branch_id or head == expected or not isinstance(commit, dict)
                            or commit.get("oid") != head
                            or commit.get("parents") != {"nodes": [{"oid": expected}]}):
                        raise ProjectError("github_branch_effect_unconfirmed")
                if await self._branch_reference(prefix, branch, credential) != (head, ref_id):
                    raise ProjectError("github_branch_effect_unconfirmed")
                return {"head_sha": head, "previous_head_sha": expected,
                        "branch_created": action == "create_branch"}

            body = {"query": query, "variables": {"input": variables}}
            return await self._commit_mutation(
                credential=credential, action=action,
                state={"repository_id": args["repository_id"], "head_sha": expected,
                       "branch": branch, **pr_state},
                arguments=args, session_id=session_id, run_id=run_id, authorize=guard,
                cancellation=cancellation, request=("POST", "/graphql", body, (200,)),
                confirm=confirm)
