"""Exact reviewed actions on an existing pull request in the selected repository."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from .product_github_evidence import UPLOAD_FIELDS, EvidenceUpload, validate_evidence
from .product_projects import ProjectError, _hash, _text
from .workspace import WorkspaceError, _parts

_OID = re.compile(r"[a-f0-9]{40}")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
_OBSERVED_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(?:\[bot\])?")
_NODE_ID = re.compile(r"[A-Za-z0-9_+=/\-]{1,256}")
_COMMON = {"action", "owner", "repository", "repository_id", "account_id", "login",
           "number", "expected_head_sha", "expected_pr_revision"}
_FIELDS = {
    "update_branch": (set(), set()),
    "change_base": ({"base", "expected_base_sha"}, set()),
    "edit": (set(), {"title", "body"}),
    "request_review": ({"reviewers"}, set()),
    "attach_evidence": ({"evidence_path", "evidence_sha"}, {"note"}),
    "upload_evidence": (UPLOAD_FIELDS, {"attachment_id"}),
    "ready": (set(), set()),
    "close": (set(), set()),
    "merge": ({"merge_method"}, set()),
}
_MARK_READY = ("mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
               "{ pullRequest { id isDraft } } }")


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _branch(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,254}", value)
            or ".." in value or "//" in value or value.endswith(("/", ".", ".lock"))
            or any(part.startswith(".") for part in value.split("/"))):
        raise ProjectError("github_branch_invalid")
    return value


def _positive_id(value):
    return type(value) is int and 0 < value < 2**63


def _string(value, maximum, *, empty=False):
    if empty and value == "":
        return ""
    return _text(value, maximum)


def _evidence_path(value):
    try:
        parts = _parts(value)
    except (WorkspaceError, UnicodeError):
        raise ProjectError("github_pr_evidence_invalid") from None
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ProjectError("github_pr_evidence_invalid")
    return quote("/".join(parts), safe="/")


def _arguments(args):
    if type(args) is not dict or type(args.get("action")) is not str:
        raise ProjectError("github_pr_action_invalid")
    fields = _FIELDS.get(args["action"])
    if fields is None:
        raise ProjectError("github_pr_action_invalid")
    required, optional = fields
    if (not _COMMON | required <= args.keys() or args.keys() - _COMMON - required - optional
            or not _positive_id(args["repository_id"]) or not _positive_id(args["account_id"])
            or type(args["number"]) is not int or not 1 <= args["number"] < 2**31
            or not _matches(_OID, args["expected_head_sha"])
            or not _matches(_DIGEST, args["expected_pr_revision"])):
        raise ProjectError("github_pr_action_invalid")
    action = args["action"]
    if action == "change_base":
        _branch(args["base"])
        if not _matches(_OID, args["expected_base_sha"]):
            raise ProjectError("github_pr_action_invalid")
    elif action == "edit":
        if not args.keys() & optional:
            raise ProjectError("github_pr_action_invalid")
        if "title" in args:
            _string(args["title"], 256)
        if "body" in args:
            _string(args["body"], 16384, empty=True)
    elif action == "request_review":
        reviewers = args["reviewers"]
        if (type(reviewers) is not list or not 1 <= len(reviewers) <= 10
                or not all(_matches(_LOGIN, value) for value in reviewers)
                or len({value.casefold() for value in reviewers}) != len(reviewers)):
            raise ProjectError("github_pr_reviewers_invalid")
    elif action == "upload_evidence":
        validate_evidence(args)
    elif action == "attach_evidence":
        _evidence_path(args["evidence_path"])
        if not _matches(_OID, args["evidence_sha"]):
            raise ProjectError("github_pr_evidence_invalid")
        if "note" in args:
            note = _string(args["note"], 512)
            if "`" in note or any(ord(char) < 32 or ord(char) == 127 for char in note):
                raise ProjectError("github_pr_evidence_invalid")
    elif action == "merge" and args["merge_method"] not in ("merge", "squash", "rebase"):
        raise ProjectError("github_pr_action_invalid")


@dataclass(frozen=True)
class _Pull:
    repository_id: int
    number: int
    node_id: str
    pull_id: int
    url: str
    head_ref: str
    head_sha: str
    base_ref: str
    base_sha: str
    title: str
    body: str | None
    updated_at: str
    state: str
    draft: bool
    merged: bool
    mergeable: bool
    merge_commit_sha: str | None
    requested_reviewers: frozenset[str]

    @property
    def revision(self):
        return _hash({"repository_id": self.repository_id, "number": self.number,
                      "node_id": self.node_id, "pull_id": self.pull_id,
                      "head_ref": self.head_ref, "head_sha": self.head_sha,
                      "base_ref": self.base_ref, "base_sha": self.base_sha,
                      "title": self.title, "body": self.body, "updated_at": self.updated_at,
                      "state": self.state, "draft": self.draft, "merged": self.merged,
                      "reviewers": sorted(self.requested_reviewers)})

    def public(self):
        return {"repository_id": self.repository_id, "head_ref": self.head_ref,
                "head_sha": self.head_sha, "base_ref": self.base_ref, "base_sha": self.base_sha,
                "state": self.state, "draft": self.draft, "merged": self.merged,
                "pr_revision": self.revision}


def _pull(row, owner, repository, number):
    if (not isinstance(row, dict)
            or not all(isinstance(row.get(key), dict) for key in ("head", "base"))):
        raise ProjectError("github_pr_scope_invalid")
    head, base = row["head"], row["base"]
    head_repo, base_repo = head.get("repo"), base.get("repo")
    expected_name = (owner + "/" + repository).casefold()
    expected_url = f"https://github.com/{owner}/{repository}/pull/{number}"
    if (not isinstance(head_repo, dict) or not isinstance(base_repo, dict)
            or any(type(repo.get("full_name")) is not str
                   or repo["full_name"].casefold() != expected_name
                   or not _positive_id(repo.get("id")) for repo in (head_repo, base_repo))
            or head_repo["id"] != base_repo["id"]
            or type(row.get("number")) is not int or row["number"] != number
            or not _positive_id(row.get("id")) or not _matches(_NODE_ID, row.get("node_id"))
            or type(row.get("html_url")) is not str
            or not row["html_url"].startswith("https://github.com/")
            or not row["html_url"].endswith(f"/pull/{number}")
            or row["html_url"].casefold() != expected_url.casefold()
            or not _matches(_OID, head.get("sha")) or not _matches(_OID, base.get("sha"))
            or row.get("state") not in ("open", "closed")
            or type(row.get("draft")) is not bool or type(row.get("merged")) is not bool
            or type(row.get("title")) is not str
            or (row.get("body") is not None and type(row["body"]) is not str)
            or type(row.get("updated_at")) is not str or not 1 <= len(row["updated_at"]) <= 64):
        raise ProjectError("github_pr_scope_invalid")
    reviewers = row.get("requested_reviewers", [])
    if (type(reviewers) is not list or len(reviewers) > 100
            or not all(isinstance(user, dict) and _matches(_OBSERVED_LOGIN, user.get("login"))
                       for user in reviewers)):
        raise ProjectError("github_pr_scope_invalid")
    merge_sha = row.get("merge_commit_sha")
    if merge_sha is not None and not _matches(_OID, merge_sha):
        raise ProjectError("github_pr_scope_invalid")
    return _Pull(base_repo["id"], number, row["node_id"], row["id"], row["html_url"],
                 _branch(head.get("ref")), head["sha"], _branch(base.get("ref")), base["sha"],
                 row["title"], row.get("body"), row["updated_at"], row["state"], row["draft"],
                 row["merged"], row.get("mergeable") is True, merge_sha,
                 frozenset(user["login"].casefold() for user in reviewers))


def pr_management_view(row, owner, repository, number):
    """Add exact action preconditions only for a supported same-repository PR."""
    try:
        return _pull(row, owner, repository, number).public()
    except ProjectError:
        return {}


def _require_action(pull, action):
    if pull.state != "open" or pull.merged:
        raise ProjectError("github_pr_not_open")
    if action == "ready" and not pull.draft:
        raise ProjectError("github_pr_not_draft")
    if action == "merge" and (pull.draft or not pull.mergeable):
        raise ProjectError("github_pr_not_mergeable")


def attachment_target(row, owner, repository, number):
    """Validate the same preconditions used immediately before an attachment upload."""
    pull = _pull(row, owner, repository, number)
    _require_action(pull, "upload_evidence")
    return pull


class GitHubPullRequestManagement:
    """Share the official transport, volatile authority and durable mutation ledger."""

    async def manage_pull_request(self, args, *, session_id, run_id, authorize, cancellation=None,
                                  evidence_reader=None):
        _arguments(args)
        if args["action"] == "upload_evidence" and not self.attachment_upload_allowed:
            raise ProjectError("github_upload_origin_not_authorized")
        _text(session_id, 128)
        _text(run_id, 128)
        async with self._lock:
            credential = self.credentials.current()
            prefix, _repository_row = await self._mutation_identity(args, credential)
            action, number = args["action"], args["number"]
            endpoint = prefix + f"/pulls/{number}"

            async def read():
                raw = await self._request("GET", endpoint, credential)
                pull = _pull(raw, args["owner"], args["repository"], number)
                if pull.repository_id != args["repository_id"]:
                    raise ProjectError("github_destination_changed")
                return pull

            before = await read()
            if (before.revision != args["expected_pr_revision"]
                    or before.head_sha != args["expected_head_sha"]):
                raise ProjectError("github_review_changed")
            _require_action(before, action)
            if action == "upload_evidence":
                if not callable(authorize):
                    raise ProjectError("github_authority_required")
                authorize()
                request = EvidenceUpload.prepare(args, evidence_reader)
                await self._mutation_identity(args, credential)
            else:
                request, evidence = await self._pr_request(
                    args, before, prefix, endpoint, credential)
            current = await read()
            if current.revision != before.revision:
                raise ProjectError("github_review_changed")
            _require_action(current, action)

            async def confirm(response):
                if action == "upload_evidence":
                    return {"status": "uploaded", "url": response, "public_access": "unverified",
                            "pr_revision": before.revision, "pr_modified": False}
                if action == "update_branch":
                    return {"status": "accepted", "accepted": True,
                            "branch_update_confirmed": False, "url": before.url}
                after = await read()
                return self._confirm_pr_action(args, before, after, response, evidence)

            return await self._commit_mutation(
                credential=credential, action=action,
                state={**before.public(), "number": number, "branch": before.head_ref},
                arguments=args, session_id=session_id, run_id=run_id, authorize=authorize,
                cancellation=cancellation, request=request, confirm=confirm,
            )

    async def _pr_request(self, args, before, prefix, endpoint, credential):
        action = args["action"]
        if action in {"update_branch", "change_base"}:
            branch = args["base"] if action == "change_base" else before.base_ref
            sha = args["expected_base_sha"] if action == "change_base" else before.base_sha
            if action == "change_base" and branch in {before.base_ref, before.head_ref}:
                raise ProjectError("github_pr_base_unchanged_or_head")
            reference = await self._request(
                "GET", prefix + "/git/ref/heads/" + quote(branch, safe="/"), credential,
            )
            if (not isinstance(reference, dict) or reference.get("ref") != "refs/heads/" + branch
                    or not isinstance(reference.get("object"), dict)
                    or reference["object"].get("type") != "commit"
                    or reference["object"].get("sha") != sha):
                raise ProjectError("github_review_changed")
            if action == "update_branch":
                return ("PUT", endpoint + "/update-branch", {"expected_head_sha": before.head_sha},
                        (202,)), None
            return ("PATCH", endpoint, {"base": branch}, (200,)), None
        if action == "edit":
            body = {key: args[key] for key in ("title", "body") if key in args}
            return ("PATCH", endpoint, body, (200,)), None
        if action == "request_review":
            if {value.casefold() for value in args["reviewers"]} <= before.requested_reviewers:
                raise ProjectError("github_pr_review_already_requested")
            return ("POST", endpoint + "/requested_reviewers", {"reviewers": args["reviewers"]},
                    (201,)), None
        if action == "attach_evidence":
            path = _evidence_path(args["evidence_path"])
            value = await self._request("GET", prefix + "/contents/" + path + "?ref="
                                        + before.head_sha, credential)
            if (not isinstance(value, dict) or value.get("type") != "file"
                    or value.get("path") != args["evidence_path"]
                    or value.get("sha") != args["evidence_sha"]
                    or value.get("submodule_git_url") is not None
                    or value.get("target") is not None):
                raise ProjectError("github_pr_evidence_changed")
            url = f"{before.url.rsplit('/pull/', 1)[0]}/blob/{before.head_sha}/{path}"
            body = (f"Evidencia revisada en el commit `{before.head_sha}`.\n\n"
                    f"[Archivo fijado](<{url}>)")
            if "note" in args:
                body += "\n\nNota: `" + args["note"] + "`"
            return ("POST", prefix + f"/issues/{before.number}/comments", {"body": body},
                    (201,)), {"url": url, "body": body}
        if action == "ready":
            return ("POST", "/graphql", {"query": _MARK_READY, "variables": {"id": before.node_id}},
                    (200,)), None
        if action == "close":
            return ("PATCH", endpoint, {"state": "closed"}, (200,)), None
        return ("PUT", endpoint + "/merge", {"sha": before.head_sha,
                "merge_method": args["merge_method"]}, (200,)), None

    @staticmethod
    def _confirm_pr_action(args, before, after, response, evidence):
        action = args["action"]
        expected_base = args["base"] if action == "change_base" else before.base_ref
        expected_base_sha = (args["expected_base_sha"] if action == "change_base"
                             else before.base_sha)
        expected_state = "closed" if action in {"close", "merge"} else "open"
        expected_body = args.get("body", before.body)
        body_matches = (after.body == expected_body
                        or (args.get("body") == "" and after.body is None))
        if (not isinstance(response, dict) or before.node_id != after.node_id
                or before.pull_id != after.pull_id or before.head_ref != after.head_ref
                or before.head_sha != after.head_sha or after.base_ref != expected_base
                or (action != "merge" and after.base_sha != expected_base_sha)
                or after.state != expected_state or after.merged != (action == "merge")
                or after.draft != (False if action == "ready" else before.draft)
                or after.title != args.get("title", before.title)
                or not body_matches):
            raise ProjectError("github_pr_effect_unconfirmed")
        result = {**after.public(), "url": after.url, "status": "confirmed"}
        if action == "request_review":
            requested = {reviewer.casefold() for reviewer in args["reviewers"]}
            if (not requested <= after.requested_reviewers
                    or response.get("number") != before.number):
                raise ProjectError("github_pr_effect_unconfirmed")
            result["requested_reviewers"] = args["reviewers"]
        elif action == "attach_evidence":
            identity, user = response.get("id"), response.get("user")
            comment_url = after.url + f"#issuecomment-{identity}"
            if (not _positive_id(identity) or not isinstance(user, dict)
                    or user.get("id") != args["account_id"]
                    or response.get("body") != evidence["body"]
                    or response.get("html_url") != comment_url):
                raise ProjectError("github_pr_effect_unconfirmed")
            result.update(evidence_url=evidence["url"], comment_url=comment_url,
                          evidence_sha=args["evidence_sha"])
        elif action == "ready":
            data = response.get("data")
            mark = data.get("markPullRequestReadyForReview") if isinstance(data, dict) else None
            row = mark.get("pullRequest") if isinstance(mark, dict) else None
            if (response.get("errors") or not isinstance(row, dict)
                    or row.get("id") != before.node_id or row.get("isDraft") is not False):
                raise ProjectError("github_pr_effect_unconfirmed")
        elif action == "merge":
            if (response.get("merged") is not True or not _matches(_OID, response.get("sha"))
                    or response["sha"] != after.merge_commit_sha):
                raise ProjectError("github_pr_effect_unconfirmed")
            result["merge_commit_sha"] = response["sha"]
        elif (response.get("number") != before.number or response.get("node_id") != before.node_id):
            raise ProjectError("github_pr_effect_unconfirmed")
        return result
