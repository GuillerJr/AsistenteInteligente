"""Search through the real workspace catalogue using only disposable files."""

import asyncio
import json
import os

import pytest

from jarvis_core import workspace_discovery as discovery
from jarvis_core.tools import ApprovalAuthority, ToolCatalog
from jarvis_core.workspace import WorkspaceTools


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path.resolve() / "workspace"
    root.mkdir(mode=0o700)
    tools = WorkspaceTools(root)
    catalog = ToolCatalog(tools.definitions(), tools.specs(), authority=ApprovalAuthority(ttl=1))
    return root, tools, catalog


async def invoke(workspace, name, arguments, **options):
    return await workspace[2].execute(name, arguments, session_id="s", run_id="r", **options)


async def test_glob_selects_recursive_names_and_directories(workspace):
    root, _, _ = workspace
    package = root / "package"
    nested = package / "deep"
    nested.mkdir(parents=True)
    for path in [root / "outer.py", package / "a.py", nested / "b.py", nested / "b.txt"]:
        path.touch()

    results = await invoke(workspace, "workspace_glob", {"pattern": "package/**/[ab].py"})
    assert results.succeeded and results.verified
    assert json.loads(results.output) == {
        "matches": [{"path": "package/a.py", "type": "file"},
                    {"path": "package/deep/b.py", "type": "file"}],
        "truncated": False, "entries_examined": 6,
    }
    results = await invoke(workspace, "workspace_glob", {
        "path": "package", "pattern": "d?ep", "kind": "directory",
    })
    assert json.loads(results.output)["matches"] == [{"path": "package/deep", "type": "directory"}]


async def test_grep_literal_case_and_file_scope_with_bounded_excerpt(workspace):
    root, _, _ = workspace
    (root / "doc.txt").write_text("other\n" + "a" * 300 + "É.[x]" + "b" * 300, encoding="utf-8")
    (root / "excluded.log").write_text("é.[x]", encoding="utf-8")
    (root / "other.txt").write_text("éQx", encoding="utf-8")
    matched = await invoke(workspace, "workspace_grep", {
        "query": "é.[x]", "case_sensitive": False, "pattern": "*.txt",
    })
    data = json.loads(matched.output)
    assert matched.verified and not data["truncated"] and data["files_skipped"] == 0
    assert len(data["matches"]) == 1
    row = data["matches"][0]
    assert row["path"] == "doc.txt" and row["line"] == 2
    assert len(row["text"]) <= 240 and "É.[x]" in row["text"]
    exact = await invoke(workspace, "workspace_grep", {"query": "é.[x]", "path": "excluded.log"})
    assert json.loads(exact.output)["matches"] == [
        {"path": "excluded.log", "line": 1, "text": "é.[x]"},
    ]


async def test_never_scans_private_links_special_files_or_unsafe_directories(workspace, tmp_path):
    root, _, _ = workspace
    target = tmp_path / "outside"
    target.mkdir()
    (target / "out.txt").write_text("SECRET", encoding="utf-8")
    (root / "outside-link").symlink_to(target, target_is_directory=True)
    (root / "file-link").symlink_to(target / "out.txt")
    os.link(target / "out.txt", root / "hardlink")
    os.mkfifo(root / "fifo")
    for name in [".git", "history", "unsafe"]:
        private = root / name
        private.mkdir()
        (private / "inside.txt").write_text("SECRET", encoding="utf-8")
    (root / "unsafe").chmod(0o777)
    (root / "auth.json").write_text("SECRET", encoding="utf-8")
    (root / ".env.local").write_text("SECRET", encoding="utf-8")
    (root / "ordinary.txt").write_text("public", encoding="utf-8")

    matches = await invoke(workspace, "workspace_grep", {"query": "SECRET"})
    assert matches.succeeded and json.loads(matches.output)["matches"] == []
    names = await invoke(workspace, "workspace_glob", {"pattern": "*", "kind": "any"})
    assert json.loads(names.output)["matches"] == [{"path": "ordinary.txt", "type": "file"}]
    for path in ["auth.json", "outside-link", "file-link", "hardlink", "fifo", "unsafe", "../"]:
        denied = await invoke(workspace, "workspace_grep", {"path": path, "query": "SECRET"})
        assert not denied.succeeded and denied.output == ""


@pytest.mark.parametrize("pattern", ["", "../*", "src/../*", "/tmp/*", "a//b", "a\\b", "\0"])
async def test_malformed_glob_patterns_are_rejected(workspace, pattern):
    result = await invoke(workspace, "workspace_glob", {"pattern": pattern})
    assert result.error == "invalid_tool_arguments"


async def test_discovery_reports_row_scan_and_file_limits(workspace, monkeypatch):
    root, _, _ = workspace
    for index in range(6):
        (root / f"f{index:02d}").write_text("MATCH", encoding="utf-8")
    limited = await invoke(workspace, "workspace_glob", {"pattern": "*", "limit": 2})
    data = json.loads(limited.output)
    assert data["truncated"] and len(data["matches"]) == 2
    exact = await invoke(workspace, "workspace_glob", {"pattern": "f[0-9]1", "limit": 1})
    assert not json.loads(exact.output)["truncated"]

    monkeypatch.setattr(discovery, "_MAX_FILES", 2)
    limited = await invoke(workspace, "workspace_grep", {"query": "MATCH"})
    data = json.loads(limited.output)
    assert data["truncated"] and len(data["matches"]) == 2
    monkeypatch.setattr(discovery, "_MAX_ENTRIES", 3)
    limited = await invoke(workspace, "workspace_glob", {"pattern": "*"})
    data = json.loads(limited.output)
    assert data["truncated"] and data["entries_examined"] == len(data["matches"]) == 3


async def test_discovery_bounds_text_and_marks_unscanned_large_files(workspace):
    root, tools, _ = workspace
    (root / "binary").write_bytes(b"MATCH\0\xff")
    (root / "oversize").write_bytes(b"MATCH" * tools.max_file_bytes)
    (root / "valid").write_text("MATCH", encoding="utf-8")
    matched = await invoke(workspace, "workspace_grep", {"query": "MATCH"})
    data = json.loads(matched.output)
    assert data["truncated"] and data["files_skipped"] == 2
    assert data["matches"] == [{"path": "valid", "line": 1, "text": "MATCH"}]


async def test_changed_file_is_never_reported_from_stale_directory_scan(workspace, monkeypatch):
    root, tools, _ = workspace
    path = root / "document"
    path.write_text("MARKER BEFORE", encoding="utf-8")
    read = tools._read

    def replace_before_open(parent, name, **options):
        replacement = root / "replacement"
        replacement.write_text("MARKER AFTER", encoding="utf-8")
        replacement.replace(path)
        return read(parent, name, **options)

    monkeypatch.setattr(tools, "_read", replace_before_open)
    result = await invoke(workspace, "workspace_grep", {"query": "MARKER"})
    assert result.error == "workspace_file_changed" and result.output == ""


async def test_substituted_directory_aborts_search_without_exposing_names(workspace, monkeypatch):
    root, tools, _ = workspace
    folder = root / "folder"
    folder.mkdir()
    children = tools._discovery._children

    def replace_after_listing(parts, expected, scan):
        snapshot = children(parts, expected, scan)
        if not parts:
            folder.rename(root / "retired")
            folder.mkdir()
            (folder / "surprise.txt").touch()
        return snapshot

    monkeypatch.setattr(tools._discovery, "_children", replace_after_listing)
    result = await invoke(workspace, "workspace_glob", {"pattern": "*.txt"})
    assert result.error == "workspace_parent_changed" and result.output == ""


async def test_cancellation_discards_partial_search(workspace, monkeypatch):
    root, tools, _ = workspace
    (root / "text").write_text("MATCH", encoding="utf-8")
    cancellation = asyncio.Event()
    read = tools._read

    def cancel_after_read(parent, name, **options):
        result = read(parent, name, **options)
        cancellation.set()
        return result

    monkeypatch.setattr(tools, "_read", cancel_after_read)
    result = await invoke(
        workspace, "workspace_grep", {"query": "MATCH"}, cancellation=cancellation,
    )
    assert not result.succeeded and result.error == "workspace_cancelled" and result.output == ""
