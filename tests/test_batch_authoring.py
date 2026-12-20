"""Transactional batch authoring, analysis-summary shorthand and refusals."""

from __future__ import annotations

import hashlib
import copy
import json
import os
import re
import sys
from pathlib import Path

import pytest

from runevidence import batch_authoring
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.manifest import dump_raw

MANIFEST = "runevidence.json"
BATCH_FORMAT = "runevidence-author-batch-v1"


def make_root(tmp_path: Path, *, schema: str = "0.1") -> Path:
    root = tmp_path / "exp"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "summary.json").write_text(
        json.dumps({"metrics": {"accuracy": 0.75, "loss": 0.25}, "decision": "A1"}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "docs" / "report.md").write_text("report\n", encoding="utf-8", newline="\n")
    document = {
        "schema_version": schema,
        "project": {"id": "p", "name": "p"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [],
    }
    (root / MANIFEST).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
    return root


def write_batch(root: Path, data: dict | str, name: str = "batch.json") -> str:
    path = root / name
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    return str(path)


def base_batch() -> dict:
    return {
        "format": BATCH_FORMAT,
        "runs": [
            {
                "id": "run-a",
                "name": "training run",
                "params": {"seed": 1},
                "role": "analysis-summary",
                "analysis_summary": {
                    "source_artifacts": ["summary"],
                    "contributing_runs": ["run-a"],
                    "notes": "derived from the summary file",
                },
            }
        ],
        "artifacts": [
            {"id": "summary", "path": "docs/summary.json", "kind": "metrics"},
            {"id": "report", "path": "docs/report.md", "kind": "report"},
        ],
        "results": [
            {
                "id": "accuracy",
                "run_id": "run-a",
                "name": "accuracy",
                "value": 0.75,
                "artifact_id": "summary",
                "locator": "/metrics/accuracy",
            },
            {
                "id": "decision",
                "run_id": "run-a",
                "name": "decision",
                "value": "A1",
                "artifact_id": "summary",
                "locator": "/decision",
            },
        ],
        "evidence": [
            {
                "id": "claim-a",
                "claim": "The summary records accuracy 0.75 and decision A1.",
                "supports": ["accuracy", "decision"],
                "contradicts": [],
                "source": "docs/report.md",
            }
        ],
        "relationships": [
            {"source": "summary", "target": "run-a", "type": "produced_by", "note": "summary"}
        ],
    }


def test_batch_adds_all_entity_kinds_transactionally(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()

    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    out = capsys.readouterr().out
    assert "Added 7 entities" in out
    assert "Saved the previous manifest to" in out
    assert "Next: flagmark experiment validate" in out
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert [run["id"] for run in manifest["runs"]] == ["run-a"]
    assert manifest["runs"][0]["metadata"]["role"] == "analysis-summary"
    assert manifest["runs"][0]["metadata"]["analysis_summary"]["source_artifacts"] == ["summary"]
    assert [a["id"] for a in manifest["artifacts"]] == ["report", "summary"]
    summary = next(a for a in manifest["artifacts"] if a["id"] == "summary")
    assert summary["sha256"] == hashlib.sha256((root / "docs/summary.json").read_bytes()).hexdigest()
    assert [r["id"] for r in manifest["results"]] == ["accuracy", "decision"]
    assert manifest["evidence"][0]["id"] == "claim-a"
    assert manifest["relationships"] == [
        {"source": "summary", "target": "run-a", "type": "produced_by", "note": "summary"}
    ]
    assert (root / (MANIFEST + ".bak")).read_bytes() == before
    assert main(["validate", str(root), "--strict"]) == 0


def test_batch_dry_run_is_nonmutating_and_json_is_stable(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch_path = write_batch(root, base_batch())
    assert main(["author-batch", str(root), "--file", batch_path, "--dry-run", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["format"] == BATCH_FORMAT
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["written"] is False
    assert payload["backup"] is None
    assert payload["changed"] == {
        "runs": 1, "artifacts": 2, "results": 2, "evidence": 1, "relationships": 1
    }
    assert payload["unchanged"] == {
        "runs": 0, "artifacts": 0, "results": 0, "evidence": 0, "relationships": 0
    }
    assert (root / MANIFEST).read_bytes() == before
    assert not (root / (MANIFEST + ".bak")).exists()


def test_batch_rerun_is_noop_and_conflicting_id_is_refused(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    batch_path = write_batch(root, base_batch())
    assert main(["author-batch", str(root), "--file", batch_path]) == 0
    capsys.readouterr()
    before = (root / MANIFEST).read_bytes()
    backup_before = (root / (MANIFEST + ".bak")).read_bytes()

    assert main(["author-batch", str(root), "--file", batch_path]) == 0
    out = capsys.readouterr().out
    assert "already contains the requested state" in out
    assert (root / MANIFEST).read_bytes() == before
    assert (root / (MANIFEST + ".bak")).read_bytes() == backup_before

    conflict = base_batch()
    conflict["results"][0]["value"] = 0.5
    assert main(["author-batch", str(root), "--file", write_batch(root, conflict)]) == 2
    out = capsys.readouterr().out
    assert "already exists with different content" in out
    assert "Nothing was written" in out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_late_invalid_item_writes_nothing(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()
    batch["results"].append({
        "id": "late-bad",
        "run_id": "run-a",
        "name": "late",
        "value": 1.0,
        "artifact_id": "summary",
        "locator": "/metrics/missing",
    })
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    out = capsys.readouterr().out
    assert "locator '/metrics/missing' was not found" in out
    assert "Nothing was written" in out
    assert (root / MANIFEST).read_bytes() == before
    assert not (root / (MANIFEST + ".bak")).exists()


def test_batch_value_mismatch_and_unsupported_locator_are_refused(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()
    batch["results"][0]["value"] = 0.9
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    assert "records 0.9" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before

    batch = base_batch()
    batch["results"][0]["locator"] = {"kind": "jsonl", "line": 1, "pointer": "/metrics/accuracy"}
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    assert "unsupported locator kind" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_refuses_duplicate_ids_missing_refs_and_ownership_mismatch(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    cases = []
    duplicate = base_batch()
    duplicate["results"].append(dict(duplicate["results"][0]))
    cases.append((duplicate, "duplicate ID", "duplicate ID"))
    missing_run = base_batch()
    missing_run["results"][0]["run_id"] = "missing"
    cases.append((missing_run, "run_id 'missing'" if False else "is not in the final manifest", "run_id"))
    missing_artifact = base_batch()
    missing_artifact["results"][0]["artifact_id"] = "missing"
    cases.append((missing_artifact, "is not in the final manifest", "artifact_id"))
    bad_ref = base_batch()
    bad_ref["evidence"][0]["supports"] = ["absent"]
    cases.append((bad_ref, "names 'absent'", "supports"))
    bad_rel = base_batch()
    bad_rel["relationships"][0]["target"] = "absent"
    cases.append((bad_rel, "is not in the manifest", "relationship"))
    ownership = base_batch()
    ownership["artifacts"][0]["run_id"] = "other-run"
    ownership["runs"].append({"id": "other-run", "name": "other"})
    cases.append((ownership, "conflicts", "ownership"))

    for batch, needle, _label in cases:
        assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
        out = capsys.readouterr().out
        assert needle in out
        assert (root / MANIFEST).read_bytes() == before
        assert not (root / (MANIFEST + ".bak")).exists()


def test_batch_refuses_unknown_keys_missing_fields_and_bad_json(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    unknown_top = base_batch()
    unknown_top["extra"] = []
    assert main(["author-batch", str(root), "--file", write_batch(root, unknown_top)]) == 2
    assert "unknown key" in capsys.readouterr().out

    unknown_entry = base_batch()
    unknown_entry["results"][0]["unexpected"] = 1
    assert main(["author-batch", str(root), "--file", write_batch(root, unknown_entry)]) == 2
    assert "unknown key" in capsys.readouterr().out

    missing_field = base_batch()
    del missing_field["results"][0]["name"]
    assert main(["author-batch", str(root), "--file", write_batch(root, missing_field)]) == 2
    assert "non-empty string 'name'" in capsys.readouterr().out

    for bad in ("{", "[]", '{"runs": [], "runs": []}', "\xff"):
        path = root / "bad.json"
        if bad == "\xff":
            path.write_bytes(b"\xff")
        else:
            path.write_text(bad, encoding="utf-8")
        assert main(["author-batch", str(root), "--file", str(path)]) == 2
        out = capsys.readouterr().out
        assert "cannot read" in out or "JSON object" in out
        assert (root / MANIFEST).read_bytes() == before


def test_batch_refuses_unsafe_artifact_paths(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"x": 1}\n', encoding="utf-8")
    before = (root / MANIFEST).read_bytes()
    cases = [
        {"id": "outside", "path": "../outside.json"},
        {"id": "absolute", "path": str(outside)},
        {"id": "own", "path": MANIFEST},
        {"id": "missing", "path": "docs/missing.json"},
        {"id": "folder", "path": "docs"},
    ]
    for entry in cases:
        batch = base_batch()
        batch["artifacts"] = [entry]
        batch["runs"] = []
        batch["results"] = []
        batch["evidence"] = []
        batch["relationships"] = []
        assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
        out = capsys.readouterr().out
        assert "ERROR" in out and "Nothing was written" in out
        assert (root / MANIFEST).read_bytes() == before
        assert not (root / (MANIFEST + ".bak")).exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink shape")
def test_batch_refuses_escaping_symlink_artifact(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"x": 1}\n', encoding="utf-8")
    (root / "docs" / "link.json").symlink_to(outside)
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()
    batch["artifacts"] = [{"id": "link", "path": "docs/link.json"}]
    batch["runs"] = []
    batch["results"] = []
    batch["evidence"] = []
    batch["relationships"] = []
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    out = capsys.readouterr().out
    assert "experiment folder" in out or "escapes" in out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_refuses_over_budget_and_bad_input_shapes(tmp_path: Path, capsys, monkeypatch):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    monkeypatch.setattr(batch_authoring, "MAX_BATCH_FILE_BYTES", 50)
    path = write_batch(root, base_batch())
    assert main(["author-batch", str(root), "--file", path]) == 2
    assert "larger than" in capsys.readouterr().out
    monkeypatch.setattr(batch_authoring, "MAX_BATCH_FILE_BYTES", 4 * 1024 * 1024)
    monkeypatch.setattr(batch_authoring, "MAX_BATCH_ENTRIES", 2)
    assert main(["author-batch", str(root), "--file", path]) == 2
    assert "entry limit" in capsys.readouterr().out
    monkeypatch.setattr(batch_authoring, "MAX_BATCH_ENTRIES", 10_000)
    for payload in ({"runs": {}}, {"runs": ["bad"]}, {"format": "other", "runs": []}):
        assert main(["author-batch", str(root), "--file", write_batch(root, payload)]) == 2
        capsys.readouterr()
        assert (root / MANIFEST).read_bytes() == before


def test_batch_is_order_independent_and_refuses_stale_manifest(tmp_path: Path, capsys, monkeypatch):
    first = make_root(tmp_path / "one")
    second = make_root(tmp_path / "two")
    batch_a = base_batch()
    reordered_runs = list(reversed(base_batch()["runs"]))
    reordered_runs[0]["params"] = {"seed": 1}
    reordered_runs[0]["analysis_summary"] = {
        "notes": "derived from the summary file",
        "contributing_runs": ["run-a"],
        "source_artifacts": ["summary"],
    }
    reordered = {
        "relationships": list(reversed(base_batch()["relationships"])),
        "evidence": list(reversed(base_batch()["evidence"])),
        "results": list(reversed(base_batch()["results"])),
        "artifacts": list(reversed(base_batch()["artifacts"])),
        "runs": reordered_runs,
        "format": BATCH_FORMAT,
    }
    assert main(["author-batch", str(first), "--file", write_batch(first, batch_a)]) == 0
    assert main(["author-batch", str(second), "--file", write_batch(second, reordered)]) == 0
    assert (first / MANIFEST).read_bytes() == (second / MANIFEST).read_bytes()
    capsys.readouterr()

    root = make_root(tmp_path / "stale")
    batch_path = write_batch(root, base_batch())
    original_plan = batch_authoring.plan_batch

    def racing_plan(loaded, raw, payload):
        plan = original_plan(loaded, raw, payload)
        (root / MANIFEST).write_text('{"changed": true}\n', encoding="utf-8")
        return plan

    monkeypatch.setattr(batch_authoring, "plan_batch", racing_plan)
    before = (root / MANIFEST).read_bytes()
    assert main(["author-batch", str(root), "--file", batch_path]) == 2
    out = capsys.readouterr().out
    assert "Manifest changed since it was loaded" in out
    assert (root / MANIFEST).read_bytes() != before
    assert not (root / (MANIFEST + ".bak")).exists()


def test_batch_analysis_summary_shorthand_and_refusals(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    bad_cases = []
    bad_batch = base_batch()
    bad_batch["runs"][0]["analysis_summary"]["source_artifacts"] = ["absent"]
    bad_cases.append(bad_batch)
    bad_batch = base_batch()
    bad_batch["runs"][0]["analysis_summary"]["contributing_runs"] = ["absent"]
    bad_cases.append(bad_batch)
    bad_batch = base_batch()
    bad_batch["runs"][0]["provenance_pins"] = [
        {"name": "analyzer", "sha256": "0" * 64, "artifact_id": "absent"}
    ]
    bad_cases.append(bad_batch)
    bad_batch = base_batch()
    bad_batch["runs"][0]["provenance_pins"] = [{"name": "analyzer", "sha256": "zz"}]
    bad_cases.append(bad_batch)
    bad_batch = base_batch()
    bad_batch["runs"][0]["role"] = ""
    bad_cases.append(bad_batch)
    for batch in bad_cases:
        assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
        capsys.readouterr()
        assert (root / MANIFEST).read_bytes() == before

    pins = [{"name": "report-sha", "sha256": "a" * 64, "artifact_id": "report"}]
    good = base_batch()
    good["runs"][0]["provenance_pins"] = pins
    good["runs"][0]["metadata"] = {"custom": True}
    assert main(["author-batch", str(root), "--file", write_batch(root, good)]) == 0
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    metadata = manifest["runs"][0]["metadata"]
    assert metadata["role"] == "analysis-summary"
    assert metadata["custom"] is True
    assert metadata["provenance_pins"] == pins


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="POSIX folder flock only")
def test_batch_refuses_writer_lock_contention(tmp_path: Path, capsys):
    pytest.importorskip("fcntl")
    from runevidence.directory_publication import builtin_writer_admission_lock

    root = make_root(tmp_path)
    batch_path = write_batch(root, base_batch())
    before = (root / MANIFEST).read_bytes()
    with builtin_writer_admission_lock(root):
        assert main(["author-batch", str(root), "--file", batch_path]) == 2
    out = capsys.readouterr().out
    assert "ERROR (BUSY)" in out
    assert (root / MANIFEST).read_bytes() == before
    assert not (root / (MANIFEST + ".bak")).exists()

def test_batch_refuses_result_on_changed_existing_artifact(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    batch = base_batch()
    batch["runs"] = []
    batch["results"] = []
    batch["evidence"] = []
    batch["relationships"] = []
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    capsys.readouterr()
    (root / "docs" / "summary.json").write_text('{"metrics": {"accuracy": 0.9}}\n', encoding="utf-8")
    before = (root / MANIFEST).read_bytes()
    late = base_batch()
    late["artifacts"] = []
    late["runs"] = []
    late["evidence"] = []
    late["relationships"] = []
    late["results"] = [{
        "id": "late-result",
        "run_id": "run-a",
        "name": "accuracy",
        "value": 0.9,
        "artifact_id": "summary",
        "locator": "/metrics/accuracy",
    }]
    # run-a was never added in this fresh root, so add it in the same batch.
    late["runs"] = [{"id": "run-a", "name": "run a"}]
    assert main(["author-batch", str(root), "--file", write_batch(root, late)]) == 2
    out = capsys.readouterr().out
    assert "bytes do not match its recorded sha256" in out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_locator_reads_use_one_bytearray_buffer(tmp_path: Path, capsys, monkeypatch):
    """New and existing batch artifact locators parse the buffer without copying."""
    root = make_root(tmp_path)
    seen = []
    real = batch_authoring.parse_json_document

    def capture(data):
        seen.append(type(data))
        return real(data)

    monkeypatch.setattr(batch_authoring, "parse_json_document", capture)
    assert main(["author-batch", str(root), "--file", write_batch(root, base_batch())]) == 0
    capsys.readouterr()
    existing = {
        "format": BATCH_FORMAT,
        "results": [{
            "id": "accuracy-late",
            "run_id": "run-a",
            "name": "accuracy2",
            "value": 0.75,
            "artifact_id": "summary",
            "locator": "/metrics/accuracy",
        }],
    }
    assert main(["author-batch", str(root), "--file", write_batch(root, existing, "existing.json")]) == 0

    assert len(seen) >= 2
    assert all(kind is bytearray for kind in seen)


def test_batch_refuses_oversized_artifact(tmp_path: Path, capsys, monkeypatch):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    monkeypatch.setattr(batch_authoring, "MAX_JSON_BYTES", 10)
    batch = base_batch()
    batch["runs"] = []
    batch["results"] = []
    batch["evidence"] = []
    batch["relationships"] = []
    batch["artifacts"] = [{"id": "summary", "path": "docs/summary.json"}]
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    assert "exceeds the 50 MiB batch artifact limit" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_refuses_project_and_cross_section_id_clashes(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    for batch, needle in (
        ({"runs": [{"id": "p", "name": "collides with project"}]}, "already used by project"),
        ({"results": [{"id": "p", "run_id": "p", "name": "x", "value": 1}]}, "already used by project"),
    ):
        assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
        assert needle in capsys.readouterr().out
        assert (root / MANIFEST).read_bytes() == before

def test_batch_refuses_absolute_inside_root_nonfinite_and_self_tracking(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()
    batch["artifacts"] = [{"id": "summary", "path": str(root / "docs" / "summary.json")}]
    batch["runs"] = []
    batch["results"] = []
    batch["evidence"] = []
    batch["relationships"] = []
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    assert "safe manifest-relative path" in capsys.readouterr().out

    for bad_value in ("NaN", "Infinity", "-Infinity", "1e400"):
        raw = json.dumps(base_batch(), indent=2).replace('"seed": 1', f'"seed": {bad_value}')
        assert main(["author-batch", str(root), "--file", write_batch(root, raw)]) == 2
        assert "non-finite" in capsys.readouterr().out
        assert (root / MANIFEST).read_bytes() == before

    custom = root / "custom.json"
    custom.write_bytes(before)
    self_batch = {"artifacts": [{"id": "self", "path": "custom.json"}]}
    assert main(["author-batch", str(custom), "--file", write_batch(root, self_batch)]) == 2
    assert "own manifest" in capsys.readouterr().out
    assert custom.read_bytes() == before


def test_batch_refuses_locator_on_artifact_without_digest_schema_0_3(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.3")
    document = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    document["runs"] = [{"id": "run-a", "name": "run"}]
    document["artifacts"] = [{"id": "summary", "path": "docs/summary.json"}]
    (root / MANIFEST).write_text(dump_raw(document), encoding="utf-8")
    before = (root / MANIFEST).read_bytes()
    batch = base_batch()
    batch["runs"] = []
    batch["artifacts"] = []
    batch["evidence"] = []
    batch["relationships"] = []
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 2
    assert "has no recorded sha256" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before

def test_batch_locatorless_result_on_new_batch_artifact(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    batch = base_batch()
    batch["results"] = [{
        "id": "summary-value",
        "run_id": "run-a",
        "name": "summary",
        "value": 1,
        "artifact_id": "summary",
    }]
    batch["evidence"] = [{
        "id": "claim-summary",
        "claim": "The summary value is recorded.",
        "supports": ["summary-value"],
        "contradicts": [],
    }]
    assert main(["author-batch", str(root), "--file", write_batch(root, batch), "--dry-run"]) == 0
    assert "Would add" in capsys.readouterr().out
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    capsys.readouterr()
    assert main(["validate", str(root), "--strict"]) == 0
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    result = next(r for r in manifest["results"] if r["id"] == "summary-value")
    assert result["artifact_id"] == "summary"
    assert "locator" not in result

def test_batch_strict_equality_refuses_boolean_for_numeric_result(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "docs" / "summary.json").write_text(
        '{"metrics": {"accuracy": 1}, "decision": "A1"}\n', encoding="utf-8"
    )
    batch = base_batch()
    batch["results"] = [{
        "id": "accuracy",
        "run_id": "run-a",
        "name": "accuracy",
        "value": 1,
        "artifact_id": "summary",
        "locator": "/metrics/accuracy",
    }]
    batch["evidence"] = [{
        "id": "claim-accuracy",
        "claim": "Accuracy is 1.",
        "supports": ["accuracy"],
        "contradicts": [],
    }]
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    capsys.readouterr()
    before = (root / MANIFEST).read_bytes()
    bool_batch = copy.deepcopy(batch)
    bool_batch["results"][0]["value"] = True
    assert main(["author-batch", str(root), "--file", write_batch(root, bool_batch)]) == 2
    assert "already exists with different content" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before


def test_batch_rechecks_unchanged_result_locator_against_current_source(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    batch = base_batch()
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    capsys.readouterr()
    before = (root / MANIFEST).read_bytes()
    (root / "docs" / "summary.json").write_text(
        '{"metrics": {"accuracy": 0.99}}\n', encoding="utf-8"
    )
    resubmit = {
        "format": BATCH_FORMAT,
        "results": copy.deepcopy(base_batch()["results"]),
        "evidence": [{
            "id": "claim-accuracy-late",
            "claim": "Accuracy is still 0.9.",
            "supports": ["accuracy"],
            "contradicts": [],
        }],
    }
    assert main(["author-batch", str(root), "--file", write_batch(root, resubmit)]) == 2
    out = capsys.readouterr().out
    assert "bytes do not match its recorded sha256" in out
    assert (root / MANIFEST).read_bytes() == before

def test_batch_rechecks_unchanged_locatorless_result_artifact(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    batch = base_batch()
    batch["results"].append({
        "id": "report-note",
        "run_id": "run-a",
        "name": "report_note",
        "value": 1,
        "artifact_id": "report",
    })
    assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
    capsys.readouterr()
    before = (root / MANIFEST).read_bytes()
    resubmit = {
        "format": BATCH_FORMAT,
        "results": [{
            "id": "report-note",
            "run_id": "run-a",
            "name": "report_note",
            "value": 1,
            "artifact_id": "report",
        }],
        "evidence": [{
            "id": "claim-report-late",
            "claim": "The report note is recorded.",
            "supports": ["report-note"],
            "contradicts": [],
        }],
    }
    report = root / "docs" / "report.md"
    report.write_text("changed report\n", encoding="utf-8")
    assert main(["author-batch", str(root), "--file", write_batch(root, resubmit)]) == 2
    assert "bytes do not match its recorded sha256" in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before
    report.write_text("report\n", encoding="utf-8")
    report.unlink()
    assert main(["author-batch", str(root), "--file", write_batch(root, resubmit)]) == 2
    out = capsys.readouterr().out
    assert "does not exist" in out or "missing" in out
    assert (root / MANIFEST).read_bytes() == before

def test_batch_refuses_deeply_nested_metadata_without_traceback(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    nested = []
    for _ in range(700):
        nested = [nested]
    batch = {"runs": [{"id": "deep", "name": "deep", "metadata": {"nested": nested}}]}
    assert main(["author-batch", str(root), "--file", write_batch(root, batch), "--dry-run", "--json"]) == 2
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert data["ok"] is False
    assert "nested too deeply" in data["error"]
    assert "Traceback" not in out.out and "Traceback" not in out.err
    assert (root / MANIFEST).read_bytes() == before

def test_batch_relationship_sort_distinguishes_null_and_empty_note(tmp_path: Path, capsys):
    rels = [
        {"source": "summary", "target": "run-a", "type": "produced_by", "note": None},
        {"source": "summary", "target": "run-a", "type": "produced_by", "note": ""},
    ]
    outputs = []
    for index, ordered in enumerate((rels, list(reversed(rels)))):
        root = make_root(tmp_path / f"order-{index}")
        batch = base_batch()
        batch["relationships"] = ordered
        batch_path = write_batch(root, batch)
        assert main(["author-batch", str(root), "--file", batch_path]) == 0
        capsys.readouterr()
        outputs.append((root / MANIFEST).read_bytes())
    assert outputs[0] == outputs[1]
    assert b'"note": null' in outputs[0]
    assert b'"note": ""' in outputs[0]

def test_batch_refuses_unencodable_surrogate_before_backup(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = {"runs": [{"id": "new", "name": "new", "metadata": {"text": "\ud800"}}]}
    path = write_batch(root, batch)
    for extra in (["--dry-run", "--json"], ["--json"]):
        assert main(["author-batch", str(root), "--file", path, *extra]) == 2
        data = json.loads(capsys.readouterr().out)
        assert data["ok"] is False
        assert "UTF-8" in data["error"]
        assert (root / MANIFEST).read_bytes() == before
        assert not (root / (MANIFEST + ".bak")).exists()

def test_batch_refuses_surrogate_artifact_path_cleanly(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = {"artifacts": [{"id": "bad", "path": "bad\ud800.json"}]}
    path = write_batch(root, batch)
    assert main(["author-batch", str(root), "--file", path, "--dry-run", "--json"]) == 2
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["ok"] is False
    assert "UTF-8" in data["error"]
    assert "Traceback" not in out
    assert (root / MANIFEST).read_bytes() == before
    assert not (root / (MANIFEST + ".bak")).exists()


def test_batch_object_result_value_key_order_is_canonical(tmp_path: Path, capsys):
    value_a = {
        "kind": "histogram",
        "min": 0.0,
        "max": 1.0,
        "num": 2.0,
        "sum": 0.5,
        "sum_squares": 0.25,
        "bucket_limit": [0.5],
        "bucket": [2.0],
    }
    value_b = {key: value_a[key] for key in reversed(list(value_a))}
    outputs = []
    for index, value in enumerate((value_a, value_b)):
        root = make_root(tmp_path / f"hist-{index}", schema="0.7")
        batch = {
            "runs": [{"id": "run-a", "name": "run a"}],
            "results": [{
                "id": "histogram-result",
                "run_id": "run-a",
                "name": "histogram result",
                "value": value,
            }],
        }
        assert main(["author-batch", str(root), "--file", write_batch(root, batch)]) == 0
        capsys.readouterr()
        outputs.append((root / MANIFEST).read_bytes())
    assert outputs[0] == outputs[1]


def test_batch_refuses_workspace_document_artifact_path(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "rungraph.json").write_text('{"format": "rungraph-workspace"}\n', encoding="utf-8")
    before = (root / MANIFEST).read_bytes()
    for path in ("rungraph.json", "rungraph.json.bak", "rungraph.json.bak.2"):
        batch = {"artifacts": [{"id": "workspace", "path": path}]}
        assert main(["author-batch", str(root), "--file", write_batch(root, batch), "--dry-run", "--json"]) == 2
        out = capsys.readouterr().out
        assert "workspace document" in out
        assert (root / MANIFEST).read_bytes() == before


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _run_main(main_fn, argv, capsys):
    capsys.readouterr()
    code = main_fn(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _assert_routes_same(argv, capsys):
    legacy = _run_main(main, argv, capsys)
    wrapped = _run_main(flagmark_main, ["experiment", *argv], capsys)
    assert legacy[0] == wrapped[0]
    assert legacy[1].encode("utf-8") == wrapped[1].encode("utf-8")
    assert legacy[2].encode("utf-8") == wrapped[2].encode("utf-8")
    return legacy


def _assert_batch_refusal(argv, message, root, capsys, *, forbidden=()):
    before = _snapshot(root)
    outputs = {}
    for extra in ((), ("--json",)):
        code, out, err = _assert_routes_same([*argv, *extra], capsys)
        assert (code, err) == (2, "")
        outputs[extra] = out
        for token in forbidden:
            assert token not in out
        assert "pydantic.dev" not in out
        assert "pydantic" not in out.lower()
        assert "input_value" not in out
        assert "Traceback" not in out
        assert _snapshot(root) == before
    assert outputs[()] == f"ERROR: {message}\nNothing was written.\n"
    document = json.loads(outputs[("--json",)])
    assert set(document) == {"format", "ok", "error", "exit_code"}
    assert document == {
        "format": BATCH_FORMAT,
        "ok": False,
        "error": message,
        "exit_code": 2,
    }
    assert outputs[()] == f"ERROR: {document['error']}\nNothing was written.\n"
    return outputs


def test_batch_structured_locator_refusal_names_locator_and_remediation(
    tmp_path: Path, capsys
):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    root = make_root(parent)
    batch = base_batch()
    batch["results"].append({
        "id": "structured",
        "run_id": "run-a",
        "name": "structured",
        "value": 0.75,
        "artifact_id": "summary",
        "locator": {
            "kind": "jsonl",
            "line": 1,
            "pointer": "/metrics/accuracy",
            "canary": "CANARY_Q04_LOCATOR_9f",
        },
    })
    batch_path = write_batch(root, batch)
    message = (
        "results[2].locator uses an unsupported locator kind; batch authoring "
        "accepts only a JSON-pointer string locator or null. Use a JSON-pointer "
        "string locator, or add this result separately with 'result add' after "
        "migrating to the schema version that supports the locator kind (0.3 for "
        "jsonl, 0.4 for csv-cell)."
    )

    _assert_batch_refusal(
        ["author-batch", str(root), "--file", batch_path],
        message,
        root,
        capsys,
        forbidden=(
            str(root),
            str(parent),
            "Q04-CANARY-PATH-9f",
            "CANARY_Q04_LOCATOR_9f",
        ),
    )


@pytest.mark.parametrize("key", ["supports", "contradicts"])
def test_batch_missing_claim_reference_adds_remediation(tmp_path: Path, capsys, key):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    root = make_root(parent)
    evidence = {"id": "claim-a", "claim": "A claim.", "supports": [], "contradicts": []}
    evidence[key] = ["missing-target"]
    batch_path = write_batch(root, {"format": BATCH_FORMAT, "evidence": [evidence]})
    message = (
        f"claim 'claim-a' {key} names 'missing-target', which is not in the "
        "manifest. Add the missing target in this batch or add it first, then "
        "rerun the batch."
    )

    _assert_batch_refusal(
        ["author-batch", str(root), "--file", batch_path],
        message,
        root,
        capsys,
        forbidden=(str(root), str(parent), "Q04-CANARY-PATH-9f"),
    )


_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")


def _display_id(value: str) -> str:
    if (
        isinstance(value, str)
        and len(value) <= 64
        and _SAFE_ID_RE.fullmatch(value) is not None
        and "/" not in value
    ):
        return repr(value)
    return "'<redacted-id>'"


BOUNDED_ID_CASES = [
    pytest.param("claim.v1:a_b-c", "target.v1:a_b-c", id="safe-punctuation"),
    pytest.param("c" * 64, "d" * 64, id="max-64"),
    pytest.param("c" * 65, "ok-target", id="claim-65"),
    pytest.param("ok-claim", "d" * 65, id="target-65"),
    pytest.param("c" * 5000, "ok-target", id="claim-5000"),
    pytest.param("ok-claim", "t" * 5000, id="target-5000"),
    pytest.param("/etc/Q04-CANARY", "../Q04-CANARY", id="path-both"),
    pytest.param("../Q04-CANARY", "ok-target", id="path-claim"),
    pytest.param("ok-claim", "/etc/Q04-CANARY", id="path-target"),
    pytest.param("a/b/Q04-CANARY", "ok-target", id="slash-claim"),
    pytest.param("ok-claim", "a/b/Q04-CANARY", id="slash-target"),
    pytest.param("bad id\t", "bad\nid", id="whitespace-control"),
]


@pytest.mark.parametrize("key", ["supports", "contradicts"])
@pytest.mark.parametrize(
    "claim_id,target_id",
    BOUNDED_ID_CASES,
)
def test_batch_claim_reference_ids_are_bounded_and_safe(
    tmp_path: Path, capsys, key, claim_id, target_id
):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    root = make_root(parent)
    evidence = {
        "id": claim_id,
        "claim": "A claim.",
        "supports": [],
        "contradicts": [],
    }
    evidence[key] = [target_id]
    batch_path = write_batch(root, {"format": BATCH_FORMAT, "evidence": [evidence]})
    message = (
        f"claim {_display_id(claim_id)} {key} names {_display_id(target_id)}, "
        "which is not in the manifest. Add the missing target in this batch or "
        "add it first, then rerun the batch."
    )

    outputs = _assert_batch_refusal(
        ["author-batch", str(root), "--file", batch_path],
        message,
        root,
        capsys,
        forbidden=(str(root), str(parent), "Q04-CANARY-PATH-9f"),
    )
    for out in outputs.values():
        assert len(out.encode("utf-8")) < 512
        assert "Q04-CANARY" not in out
    for value in (claim_id, target_id):
        if _display_id(value) == "'<redacted-id>'":
            for out in outputs.values():
                assert value not in out


def test_batch_result_object_value_leak_is_sanitized(tmp_path: Path, capsys):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    root = make_root(parent)
    batch = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "run-a", "name": "run"}],
        "results": [
            {
                "id": "bad",
                "run_id": "run-a",
                "name": "bad",
                "value": {"CANARY_BATCH_VALUE_9f": [1, 2, 3]},
            }
        ],
    }
    batch_path = write_batch(root, batch)

    outputs = _assert_batch_refusal(
        ["author-batch", str(root), "--file", batch_path],
        "the batch would produce an invalid manifest",
        root,
        capsys,
        forbidden=(
            str(root),
            str(parent),
            "Q04-CANARY-PATH-9f",
            "CANARY_BATCH_VALUE_9f",
        ),
    )
    for out in outputs.values():
        assert "http" not in out.lower()


def test_batch_invalid_artifact_id_leak_is_sanitized(tmp_path: Path, capsys):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    root = make_root(parent)
    (root / "docs" / "other.json").write_text('{"x": 1}\n', encoding="utf-8")
    batch = {
        "format": BATCH_FORMAT,
        "artifacts": [{"id": "_CANARY_BATCH_ARTIFACT_9f", "path": "docs/other.json"}],
    }
    batch_path = write_batch(root, batch)
    message = (
        "the batch artifact is invalid: the artifact ID must match "
        "'^[A-Za-z0-9][A-Za-z0-9._:/-]*$'"
    )

    outputs = _assert_batch_refusal(
        ["author-batch", str(root), "--file", batch_path],
        message,
        root,
        capsys,
        forbidden=(
            "_CANARY_BATCH_ARTIFACT_9f",
            str(root),
            str(parent),
            "Q04-CANARY-PATH-9f",
        ),
    )
    for out in outputs.values():
        assert "http" not in out.lower()

    valid_batch = {
        "format": BATCH_FORMAT,
        "artifacts": [{"id": "other", "path": "docs/other.json"}],
    }
    valid_path = write_batch(root, valid_batch, "valid.json")
    code, out, err = _run_main(
        main, ["author-batch", str(root), "--file", valid_path], capsys
    )
    assert (code, err) == (0, "")
    assert "Added 1 entities" in out
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["artifacts"][0]["id"] == "other"


def test_batch_duplicate_id_and_missing_locator_refusals_are_preserved(
    tmp_path: Path, capsys
):
    duplicate_entries = base_batch()
    duplicate_entries["results"].append(copy.deepcopy(duplicate_entries["results"][0]))
    duplicate_sections = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "dup", "name": "dup"}],
        "artifacts": [{"id": "dup", "path": "docs/summary.json"}],
    }
    missing_artifact_id = base_batch()
    missing_artifact_id["results"][0].pop("artifact_id")
    missing_pointer = base_batch()
    missing_pointer["results"][0]["locator"] = "/metrics/missing"
    cases = [
        (duplicate_entries, "duplicate ID"),
        (duplicate_sections, "duplicate ID"),
        (missing_artifact_id, "has a locator but no artifact_id"),
        (missing_pointer, "locator '/metrics/missing' was not found"),
    ]

    for index, (batch, needle) in enumerate(cases):
        root = make_root(tmp_path / f"Q04-guard-{index}")
        batch_path = write_batch(root, batch)
        before = _snapshot(root)
        code, out, err = _assert_routes_same(
            ["author-batch", str(root), "--file", batch_path], capsys
        )
        assert (code, err) == (2, "")
        assert needle in out
        assert "Nothing was written" in out
        assert _snapshot(root) == before
