"""Bind a reviewed PR to this chat's existing checkout. Never switch directories or refs."""

from __future__ import annotations

import re
from uuid import uuid4

from .product_github_branch import _GIT_OPTIONS
from .product_projects import ProjectError, RepositoryPin, _hash, _id, _text
from .product_projects_github import _branch, _repository

_TARGET = {"owner", "repository", "repository_id", "number", "head", "expected_head_sha",
           "expected_pr_revision"}
_SCOPE = {"owner_id", "workspace_id", "security_generation"}


def validate_binding(data):
    if (not isinstance(data, dict) or set(data) != _TARGET | _SCOPE
            or any(type(data[key]) is not int or data[key] < 1 for key in (
                "repository_id", "number"))
            or type(data["security_generation"]) is not int or data["security_generation"] < 0
            or not re.fullmatch("[a-f0-9]{40}", _text(data["expected_head_sha"]))
            or not re.fullmatch("[a-f0-9]{64}", _text(data["expected_pr_revision"]))):
        raise ProjectError("project_binding_invalid")
    _text(data["owner_id"], 128)
    _text(data["workspace_id"], 128)
    _repository(data["owner"], data["repository"])
    _branch(data["head"])


def _owned_workspace(product, identity, ref, project_id):
    binding = product.binding(identity, ref)
    workspaces = product.coordination.list_workspaces(identity, temporary=ref.temporary)
    workspace = next((row for row in workspaces
                      if row["workspace_id"] == binding["workspace_id"]), None)
    project = product.projects.store.get(project_id)
    pin = RepositoryPin.from_json(project["pin"])
    if (not workspace or workspace["owner_id"] != identity or binding["owner_id"] != identity
            or binding["parent_session_id"] or binding["members"]
            or project["temporary"] != ref.temporary or project["archived"]
            or workspace["path"] != pin.root or tuple(workspace["identity"]) != pin.root_identity
            or any(op["phase"] != "completed" for op in product.projects.store.operations(
                project_id))):
        raise ProjectError("github_workspace_not_owned")
    pin.assert_current()
    return binding, workspace, pin


def linked_target(product, identity, ref):
    """Read an advisory snapshot, never a grant or a fresh assertion about GitHub."""
    link = product.projects.store.binding(ref.session_id, temporary=ref.temporary)
    if not link or "pull_request" not in link:
        return None
    try:
        binding, _, _ = _owned_workspace(product, identity, ref, link["project_id"])
    except (OSError, ProjectError):
        return None
    pull = link["pull_request"]
    if any(binding[key] != pull[key] for key in _SCOPE):
        return None
    return {"project_id": link["project_id"], "revision": link["revision"],
            **{key: pull[key] for key in _TARGET}}


async def _checkout(projects, pin, target, authorize):
    """Ask Git only for key names. A URL containing credentials never enters the result."""
    name = target["owner"] + "/" + target["repository"].replace(".", "[.]")
    origin = r"^(https://github[.]com/|git@github[.]com:|ssh://git@github[.]com/)"
    config = (*_GIT_OPTIONS, "config", "--no-includes", "--name-only", "--get-regexp")
    forbidden = (r"^(extensions\.(partialclone|worktreeconfig)|remote\..*\.promisor|"
                 r"remote\.origin\.pushurl|url\..*\.(push)?insteadof)$")
    report = await projects.runner.run(pin, (*config, forbidden), authorize=authorize)
    if report.returncode != 1:
        raise ProjectError("github_workspace_config_unsupported")
    for pattern in ((), (origin + name + "([.]git)?$",)):
        result = await projects.runner.run(
            pin, (*config, r"^remote\.origin\.url$", *pattern), authorize=authorize)
        if result.returncode or result.stdout != b"remote.origin.url\n":
            raise ProjectError("github_workspace_origin_mismatch")
    branch = await projects._git(pin, *_GIT_OPTIONS, "symbolic-ref", "HEAD", authorize=authorize)
    if branch != ("refs/heads/" + target["head"] + "\n").encode():
        raise ProjectError("github_workspace_branch_mismatch")
    if await projects._git(pin, *_GIT_OPTIONS, "for-each-ref", "--count=1", "refs/replace",
                           authorize=authorize):
        raise ProjectError("github_workspace_config_unsupported")


async def _snapshot(product, identity, ref, target, authorize):
    authorize()
    projects = product.projects
    selected = _owned_workspace(product, identity, ref, target["project_id"])
    binding, workspace, pin = selected
    metadata = projects._metadata(pin)
    await _checkout(projects, pin, target, authorize)
    state = await projects.inspect(target["project_id"])
    if (state["head"] != target["expected_head_sha"] or state["has_changes"]
            or state["excluded_private_paths"]):
        raise ProjectError("github_workspace_checkout_changed")
    authorize()
    if (metadata != projects._metadata(pin)
            or _owned_workspace(product, identity, ref, target["project_id"]) != selected):
        raise ProjectError("github_workspace_review_changed")
    return _hash([binding, workspace, metadata, state["state_digest"]]), binding


async def preview_workspace(product, backend, identity, ref, project_id, pull, authorize):
    if (not pull.get("pr_revision") or pull["state"] != "open" or pull["merged"]
            or pull["head_ref"] == pull["base_ref"]):
        raise ProjectError("github_workspace_pr_unavailable")
    previous = product.projects.store.binding(ref.session_id, temporary=ref.temporary)
    proposal = {"action": "adopt_workspace", "project_id": project_id,
                "workspace_review_id": uuid4().hex,
                "expected_binding_revision": previous["revision"] if previous else 0,
                "repository_id": pull["repository_id"], "number": pull["number"],
                "head": pull["head_ref"], "expected_head_sha": pull["head_sha"],
                "expected_pr_revision": pull["pr_revision"]}
    snapshot, _ = await _snapshot(
        product, identity, ref, {**pull, **proposal}, authorize)
    now = backend.clock()
    backend.workspace_reviews = {key: row for key, row in backend.workspace_reviews.items()
                                 if row["expires"] > now}
    if len(backend.workspace_reviews) >= 32:
        raise ProjectError("github_review_limit")
    backend.workspace_reviews[proposal["workspace_review_id"]] = {
        "proposal": dict(proposal), "ref": ref, "snapshot": snapshot, "expires": now + 120,
        "account": backend.credentials.current().credential_id, "identity": identity,
        "destination": (pull["owner"], pull["repository"])}
    return proposal


async def adopt_workspace(product, backend, identity, ref, arguments, authorize):
    """Use fresh tool authority. The earlier read grants no permission to mutate."""
    async with backend._lock, product.projects._lock:
        review = backend.workspace_reviews.get(_id(arguments["workspace_review_id"]))
        credential = backend.credentials.current()

        def guard():
            authorize()
            backend.credentials.assert_current(credential)
            if (not review or review["expires"] <= backend.clock() or review["ref"] != ref
                    or review["identity"] != identity
                    or review["account"] != credential.credential_id
                    or review["destination"] != (arguments["owner"], arguments["repository"])
                    or any(arguments.get(k) != v for k, v in review["proposal"].items())):
                raise ProjectError("github_workspace_review_changed")

        guard()
        del backend.workspace_reviews[arguments["workspace_review_id"]]
        prefix, _ = await backend._mutation_identity(arguments, credential)
        guard()
        backend._check_unconfirmed_target({
            **arguments, "branch": arguments["head"], "head_sha": arguments["expected_head_sha"]})
        await backend._publication_pr(
            arguments, prefix, arguments["head"], arguments["expected_head_sha"], credential)
        snapshot, binding = await _snapshot(product, identity, ref, arguments, guard)
        if snapshot != review["snapshot"]:
            raise ProjectError("github_workspace_review_changed")
        target = {key: arguments[key] for key in _TARGET}
        guard()
        link = product.projects.store.bind_session(
            ref.session_id, arguments["project_id"], temporary=ref.temporary,
            expected_revision=arguments["expected_binding_revision"],
            pull_request={**target, **{key: binding[key] for key in _SCOPE}})
        return {**target, "action": "adopt_workspace", "project_id": link["project_id"],
                "revision": link["revision"], "workspace_id": binding["workspace_id"],
                "local_only": True, "remote_write": False}
