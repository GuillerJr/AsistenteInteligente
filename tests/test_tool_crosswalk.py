"""Keep each pinned OpenClaw tool linked to a Jarvis disposition and its evidence."""

import json
import re
from collections import Counter
from pathlib import Path

REBUILD = Path(__file__).resolve().parents[1] / "docs/rebuild"
ROW = re.compile(
    r"^\| `([a-z_]+)` \| (.+?) \| (Disponible|Parcial|Decisión|Aplazada) \| (.+) \|$", re.M,
)


def test_tool_crosswalk_covers_every_pinned_id_with_traceable_evidence():
    matrix = json.loads((REBUILD / "OPENCLAW_BASELINE_PARITY.json").read_text())
    coverage = json.loads((REBUILD / "REA_COVERAGE.json").read_text())
    snapshot = matrix["progress_snapshot"]["tool_crosswalk"]
    crosswalk = (REBUILD / Path(snapshot["file"]).name).read_text()
    core, runtime = crosswalk.split("## Siete IDs de runtime\n", 1)
    core_rows, runtime_rows = ROW.findall(core), ROW.findall(runtime)
    catalog = matrix["catalogs"]
    assert [row[0] for row in core_rows] == catalog["core_tool_ids"]["ids"]
    assert [row[0] for row in runtime_rows] == catalog["runtime_only_tool_ids"]["ids"]
    assert len(core_rows) == snapshot["reference_core_ids"] == 67
    assert len(runtime_rows) == snapshot["reference_runtime_ids"] == 7
    rows = core_rows + runtime_rows
    assert len({row[0] for row in rows}) == len(rows)
    assert Counter(row[2] for row in rows) == snapshot["row_status_counts"]
    assert snapshot["reference_runtime_executed"] is False

    batches = {batch["id"]: batch for batch in coverage["completed_static_batches"]}
    source_paths = {
        path for batch in batches.values() for path in batch["source_paths"]
        if Path(path).suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
    }
    rea_snapshot = matrix["progress_snapshot"]["rea"]
    assert list(batches) == rea_snapshot["batch_ids"]
    assert len(batches) == rea_snapshot["static_batches"]
    assert source_paths == set(coverage["rea_parsed_unique_source_paths"])
    assert len(source_paths) == coverage["rea_parsed_unique_source_files"]
    assert len(source_paths) == rea_snapshot["unique_ts_js_paths_in_completed_batches"]
    referenced = {name for row in rows for name in re.findall(r"OC-(?:36|37|38)[A-L]", row[1])}
    assert len(referenced) == 29
    for name in referenced:
        batch = batches[name]
        assert batch["reference_commit"] == coverage["reference"]["revision"]
        assert batch["execution_observed"] is False
        assert re.fullmatch(r"ev_[a-f0-9]{64}", batch["parent_evidence_id"])
        assert re.fullmatch(r"ev_[a-f0-9]{64}", batch["summary_evidence_id"])
        assert [entry["path"] for entry in batch["source_files"]] == batch["source_paths"]
        assert all(
            re.fullmatch(r"[a-f0-9]{64}", entry["sha256"]) for entry in batch["source_files"]
        )
