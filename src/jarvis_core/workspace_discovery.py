"""Read-only discovery confined to the selected workspace."""

from __future__ import annotations

import asyncio
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import translate
from typing import TYPE_CHECKING

from .runtime import ToolDefinition, ToolResult
from .tools import ToolSpec
from .workspace import WorkspaceError, _fingerprint, _json, _parts

if TYPE_CHECKING:
    from .workspace import WorkspaceTools


_NAMES = ("workspace_glob", "workspace_grep")
_MAX_DEPTH = 12
_MAX_DIRECTORIES = 256
_MAX_ENTRIES = 4096
_MAX_FILES = 128
_MAX_RESULTS = 64
_MAX_PATTERN = 256
_MAX_QUERY = 160
_MAX_EXCERPT = 240


@dataclass
class _Scan:
    entries: int = 0
    directories: int = 0
    read_attempts: int = 0
    skipped_files: int = 0
    truncated: bool = False


def _path_matches(path: tuple[str, ...], pattern: tuple[re.Pattern | None, ...]) -> bool:
    if len(pattern) == 1:
        return pattern[0] is None or pattern[0].fullmatch(path[-1]) is not None
    positions = {0}
    for segment in pattern:
        if segment is None:  # ** can consume zero or more whole components.
            positions = set(range(min(positions), len(path) + 1))
        else:
            positions = {index + 1 for index in positions
                         if index < len(path) and segment.fullmatch(path[index]) is not None}
        if not positions:
            return False
    return len(path) in positions


def _excerpt(line: str, match: re.Match) -> str:
    start = max(0, match.start() - 32)
    end = min(len(line), start + _MAX_EXCERPT - 2)
    return ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")


class WorkspaceDiscovery:
    def __init__(self, workspace: WorkspaceTools) -> None:
        self._workspace = workspace

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(ToolDefinition(
            name, lambda arguments, name=name: self._validate(name, arguments),
            lambda arguments, cancellation, name=name: self._execute(name, arguments, cancellation),
            requires_confirmation=False,
        ) for name in _NAMES)

    @staticmethod
    def specs() -> tuple[ToolSpec, ...]:
        common = {
            "path": {"type": "string", "maxLength": 2048},
            "pattern": {"type": "string", "minLength": 1, "maxLength": _MAX_PATTERN},
            "limit": {"type": "integer", "minimum": 1, "maximum": _MAX_RESULTS},
        }
        return (
            ToolSpec("workspace_glob", "Busca nombres dentro de la carpeta de trabajo. "
                     "Un patrón sin barras busca por nombre en subcarpetas. Las rutas se comparan "
                     "desde path; ** abarca niveles. path vacío indica la raíz.", {
                         "type": "object", "properties": {**common, "kind": {
                             "enum": ["file", "directory", "any"], "type": "string",
                         }}, "required": ["pattern"], "additionalProperties": False,
                     }),
            ToolSpec("workspace_grep", "Busca texto literal en archivos UTF-8. Devuelve ruta, "
                     "línea y un fragmento. Admite path y filtro pattern.", {
                         "type": "object", "properties": {**common,
                             "query": {"type": "string", "minLength": 1,
                                       "maxLength": _MAX_QUERY},
                             "case_sensitive": {"type": "boolean"},
                         }, "required": ["query"], "additionalProperties": False,
                     }),
        )

    @staticmethod
    def _validate(name, arguments):
        shared = {"path", "pattern", "limit"}
        grep = name == "workspace_grep"
        required = "query" if grep else "pattern"
        allowed = shared | ({"query", "case_sensitive"} if grep else {"kind"})
        if (not isinstance(arguments, Mapping) or set(arguments) - allowed
                or required not in arguments):
            raise WorkspaceError("invalid_workspace_arguments")
        parts = _parts(arguments.get("path", ""), root_allowed=True)
        if len(parts) > 32:
            raise WorkspaceError("invalid_workspace_arguments")
        if "pattern" in arguments:
            pattern = arguments["pattern"]
            if (not isinstance(pattern, str) or len(pattern.encode()) > _MAX_PATTERN
                    or "\\" in pattern or any(ord(char) < 32 for char in pattern)
                    or any(part in {"", ".", ".."} for part in pattern.split("/"))):
                raise WorkspaceError("invalid_workspace_arguments")
        limit = arguments.get("limit", _MAX_RESULTS)
        if type(limit) is not int or not 1 <= limit <= _MAX_RESULTS:
            raise WorkspaceError("invalid_workspace_arguments")
        if grep:
            query = arguments["query"]
            if (not isinstance(query, str) or not 1 <= len(query) <= _MAX_QUERY
                    or any(char in query for char in ("\0", "\r", "\n"))
                    or type(arguments.get("case_sensitive", True)) is not bool):
                raise WorkspaceError("invalid_workspace_arguments")
        elif arguments.get("kind", "file") not in ("file", "directory", "any"):
            raise WorkspaceError("invalid_workspace_arguments")

    def _kind(self, info):
        if info.st_uid != os.getuid() or info.st_dev != self._workspace.identity[0]:
            return None
        if stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o022:
            return "directory"
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return "file"
        return None

    def _children(self, parts, expected, scan):
        children = []
        with self._workspace._parent(parts) as parent:
            opened = os.fstat(parent)
            if self._kind(opened) != "directory":
                raise WorkspaceError("unsafe_workspace_permissions")
            if expected != (opened.st_dev, opened.st_ino):
                raise WorkspaceError("workspace_parent_changed")
            with os.scandir(parent) as directory:
                for entry in directory:
                    if scan.entries == _MAX_ENTRIES:
                        scan.truncated = True
                        break
                    scan.entries += 1
                    try:
                        child = (*parts, *_parts(entry.name))
                    except (WorkspaceError, UnicodeError):
                        continue
                    if len("/".join(child).encode()) > 2048:
                        scan.truncated = True
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        scan.truncated = True
                        continue
                    kind = self._kind(info)
                    if kind:
                        children.append((child, kind, info))
            self._workspace._same_parent(parts, parent)
        return sorted(children, key=lambda child: child[0][-1])

    def _starting_kind(self, parts):
        if not parts:
            return "directory", None
        with self._workspace._parent(parts[:-1]) as parent:
            info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            self._workspace._same_parent(parts[:-1], parent)
        kind = self._kind(info)
        if kind is None:
            raise WorkspaceError("workspace_unsafe_file")
        return kind, info

    async def _walk(self, start, expected, scan, cancellation):
        pending = [(start, expected, 0)]
        while pending:
            if scan.directories == _MAX_DIRECTORIES or scan.entries == _MAX_ENTRIES:
                scan.truncated = True
                break
            parts, identity, depth = pending.pop()
            await asyncio.sleep(0)
            if cancellation.is_set():
                return
            scan.directories += 1
            children = self._children(parts, identity, scan)
            directories = []
            for child, kind, info in children:
                yield child, kind, info
                if kind == "directory":
                    if depth < _MAX_DEPTH:
                        directories.append((child, (info.st_dev, info.st_ino), depth + 1))
                    else:
                        scan.truncated = True
            pending.extend(reversed(directories))

    async def _entries(self, start, kind, info, scan, cancellation):
        if kind == "file":
            scan.entries = 1
            yield start, kind, info
        else:
            expected = self._workspace.identity if info is None else (info.st_dev, info.st_ino)
            async for entry in self._walk(start, expected, scan, cancellation):
                yield entry

    def _matches(self, path, info, query, scan):
        if info.st_size > self._workspace.max_file_bytes:
            scan.skipped_files += 1
            scan.truncated = True
            return
        scan.read_attempts += 1
        with self._workspace._parent(path[:-1]) as parent:
            data, _ = self._workspace._read(parent, path[-1], expected=_fingerprint(info))
            self._workspace._same_parent(path[:-1], parent)
        if b"\0" in data:
            scan.skipped_files += 1
            return
        try:
            lines = data.decode("utf-8").split("\n")
        except UnicodeError:
            scan.skipped_files += 1
            return
        for number, line in enumerate(lines, 1):
            line = line.removesuffix("\r")
            match = query.search(line)
            if match:
                yield {"path": "/".join(path), "line": number, "text": _excerpt(line, match)}

    async def _scan(self, name, arguments, cancellation):
        start = _parts(arguments.get("path", ""), root_allowed=True)
        start_kind, start_info = self._starting_kind(start)
        relative_to = len(start) - 1 if start_kind == "file" else len(start)
        limit = arguments.get("limit", _MAX_RESULTS)
        pattern = tuple(None if part == "**" else re.compile(translate(part))
                        for part in arguments.get("pattern", "*").split("/"))
        requested_kind = arguments.get("kind", "file")
        query = (re.compile(re.escape(arguments["query"]),
                            0 if arguments.get("case_sensitive", True) else re.IGNORECASE)
                 if name == "workspace_grep" else None)
        scan, results = _Scan(), []
        entries = self._entries(start, start_kind, start_info, scan, cancellation)
        async for path, kind, info in entries:
            if cancellation.is_set():
                break
            if (requested_kind not in (kind, "any")
                    or not _path_matches(path[relative_to:], pattern)):
                continue
            if query is not None:
                if scan.read_attempts == _MAX_FILES:
                    scan.truncated = True
                    break
                await asyncio.sleep(0)
                if cancellation.is_set():
                    break
                rows = self._matches(path, info, query, scan)
            else:
                rows = ({"path": "/".join(path), "type": kind},)
            # Peek at most one row beyond the limit to distinguish a complete page.
            for row in rows:
                if len(results) == limit:
                    scan.truncated = True
                    break
                results.append(row)
            else:
                continue
            break
        if cancellation.is_set():
            return ""
        with self._workspace._parent(()):
            pass
        data = {"matches": results, "truncated": scan.truncated,
                "entries_examined": scan.entries}
        if query is not None:
            data["files_skipped"] = scan.skipped_files
        while True:
            try:
                return _json(data)
            except WorkspaceError:
                results.pop()
                data["truncated"] = True

    async def _execute(self, name, arguments, cancellation):
        try:
            self._validate(name, arguments)
            if cancellation.is_set():
                return ToolResult(name, False, False, error="workspace_cancelled",
                                  effect_status="unknown")
            output = await self._scan(name, arguments, cancellation)
            if cancellation.is_set():
                return ToolResult(name, False, False, error="workspace_cancelled",
                                  effect_status="unknown")
            return ToolResult(name, True, True, output=output)
        except WorkspaceError as error:
            return ToolResult(name, False, False, error=str(error))
        except (OSError, UnicodeError):
            return ToolResult(name, False, False, error="workspace_unavailable")
