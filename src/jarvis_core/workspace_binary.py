"""Bounded binary splice and independent executable-bit review for workspace_patch."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass

from .runtime import ToolResult
from .tools import ToolError, check_tool_authority
from .workspace import WorkspaceError, _fingerprint, _json, _parts

_TOOL = "workspace_patch"
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_LIMIT = 32000
_MODES = ("100644", "100755")


def git_mode(mode: int) -> str:
    # Git records owner execution only. Binary writes still reject all three bits.
    return "100755" if mode & stat.S_IXUSR else "100644"


def patch_fields(path, digest):
    permissions = {"type": "string", "pattern": "^0[0-7]{3}$"}
    mode = {"type": "string", "enum": list(_MODES)}
    count = {"type": "integer", "minimum": 0, "maximum": _LIMIT}

    def fields(**values):
        return {"type": "object", "properties": values, "required": list(values),
                "additionalProperties": False}

    return {
        "binary": fields(path=path, offset=count, remove_bytes=count,
                         base64={"type": "string", "maxLength": 42668}, result_sha256=digest,
                         expected_permissions={**permissions, "type": ["string", "null"]}),
        "git_mode": fields(path=path, expected_permissions=permissions, old_mode=mode,
                           new_mode=mode),
    }


@dataclass(frozen=True)
class BinaryPatch:
    path: str
    permissions: int | None
    offset: int
    remove_bytes: int
    data: bytes
    result_sha256: str

    def apply(self, original, before, limit):
        if before is not None and stat.S_IMODE(before.st_mode) != self.permissions:
            raise WorkspaceError("workspace_patch_permissions_changed")
        end = self.offset + self.remove_bytes
        if end > len(original):
            raise WorkspaceError("workspace_patch_range_invalid")
        if len(original) - self.remove_bytes + len(self.data) > limit:
            raise WorkspaceError("workspace_file_limit")
        result = original[:self.offset] + self.data + original[end:]
        if hashlib.sha256(result).hexdigest() != self.result_sha256:
            raise WorkspaceError("workspace_patch_result_mismatch")
        return result


@dataclass(frozen=True)
class ModeChange:
    path: str
    permissions: int
    new_mode: str

    @property
    def result_mode(self):
        # Grant only owner execution. Removing execution clears all three x bits.
        return self.permissions | stat.S_IXUSR if self.new_mode == "100755" else (
            self.permissions & ~0o111)


def parse_extended(arguments: Mapping) -> BinaryPatch | ModeChange:
    kind = "binary" if "binary" in arguments else "git_mode"
    value, hashes = arguments.get(kind), arguments.get("expected_sha256")
    required = ({"offset", "remove_bytes", "base64", "result_sha256"} if kind == "binary"
                else {"old_mode", "new_mode"})
    if (set(arguments) != {kind, "expected_sha256"} or not isinstance(value, Mapping)
            or set(value) != required | {"path", "expected_permissions"}):
        raise WorkspaceError("workspace_patch_arguments_invalid")
    path = value["path"]
    _parts(path)
    if (not path.strip() or not path.isprintable()
            or not isinstance(hashes, Mapping) or set(hashes) != {path}):
        raise WorkspaceError("workspace_patch_versions_required")
    digest, expected = hashes[path], value["expected_permissions"]
    if digest is None and kind == "binary" and expected is None:
        permissions = None
    else:
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise WorkspaceError("workspace_patch_versions_required")
        if not isinstance(expected, str) or not re.fullmatch(r"0[0-7]{3}", expected):
            raise WorkspaceError("workspace_patch_permissions_invalid")
        permissions = int(expected, 8)
        if permissions & 0o022 or permissions & 0o600 != 0o600:
            raise WorkspaceError("workspace_patch_permissions_invalid")
    if kind == "git_mode":
        old, new = value["old_mode"], value["new_mode"]
        if old != git_mode(permissions) or new not in _MODES or new == old:
            raise WorkspaceError("workspace_patch_mode_invalid")
        return ModeChange(path, permissions, new)
    if permissions is not None and permissions & 0o111:
        raise WorkspaceError("workspace_patch_executable_forbidden")
    offset, remove = value["offset"], value["remove_bytes"]
    text, result = value["base64"], value["result_sha256"]
    if (any(type(n) is not int or not 0 <= n <= _LIMIT for n in (offset, remove))
            or offset + remove > _LIMIT or (permissions is None and (offset or remove))
            or not isinstance(result, str) or not _HASH.fullmatch(result)
            or not isinstance(text, str) or len(text) > 42668):
        raise WorkspaceError("workspace_patch_arguments_invalid")
    try:
        data = base64.b64decode(text, validate=True)
    except ValueError:
        raise WorkspaceError("workspace_patch_base64_invalid") from None
    if len(data) > _LIMIT or base64.b64encode(data).decode("ascii") != text:
        raise WorkspaceError("workspace_patch_base64_invalid")
    # Even if the entire suffix is removed, the prefix and insertion must fit.
    # The complete result is checked again against the actual file at execution.
    if offset + len(data) > _LIMIT:
        raise WorkspaceError("workspace_file_limit")
    return BinaryPatch(path, permissions, offset, remove, data, result)


def execute_mode(workspace, change, arguments, cancellation):
    changed = False
    try:
        check_tool_authority(_TOOL, arguments)
        if cancellation.is_set():
            raise WorkspaceError("workspace_cancelled")
        parts = _parts(change.path)
        digest = arguments["expected_sha256"][change.path]
        with workspace._parent(parts[:-1]) as parent:
            name = parts[-1]
            workspace._target(parent, name, digest)
            data, before = workspace._read(parent, name)
            if (stat.S_IMODE(before.st_mode) != change.permissions
                    or hashlib.sha256(data).hexdigest() != digest):
                raise WorkspaceError("workspace_patch_permissions_changed")
            # Operate on the reviewed inode, not on a path resolved again by chmod.
            descriptor = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                workspace._same_parent(parts[:-1], parent)
                workspace._read(parent, name, expected=_fingerprint(before))
                pinned = os.fstat(descriptor)
                if (_fingerprint(pinned) != _fingerprint(before)
                        or pinned.st_mode != before.st_mode or pinned.st_nlink != 1):
                    raise WorkspaceError("workspace_version_conflict")
                if cancellation.is_set():
                    raise WorkspaceError("workspace_cancelled")
                check_tool_authority(_TOOL, arguments, commit=True)
                changed = True
                os.fchmod(descriptor, change.result_mode)
                os.fsync(descriptor)
                workspace._same_parent(parts[:-1], parent)
                current, after = workspace._read(parent, name)
                if (current != data or stat.S_IMODE(after.st_mode) != change.result_mode
                        or (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino)):
                    raise WorkspaceError("workspace_patch_verification_failed")
            finally:
                os.close(descriptor)
        return ToolResult(_TOOL, True, True, output=_json({
            "path": change.path, "sha256": digest, "old_mode": git_mode(change.permissions),
            "new_mode": change.new_mode, "previous_permissions": f"{change.permissions:04o}",
            "permissions": f"{change.result_mode:04o}", "permits_replay": False,
        }))
    except (WorkspaceError, ToolError, OSError) as error:
        code = "workspace_unavailable" if isinstance(error, OSError) else str(error)
        return ToolResult(_TOOL, False, False, error=code,
                          effect_status="unknown" if changed or cancellation.is_set() else "known",
                          output=_json({"path": change.path, "permits_replay": False}))
