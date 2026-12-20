"""Read-only claim review and evidence assurance reporting."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from runevidence.cli import main


def write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def batch_for(root: Path, *, value: float = 0.7772, extra_claim: bool = False) -> dict:
    summary = {
        "decision": {"median": value, "threshold": 0.25},
        "arms": [{"score": 0.8078}, {"score": 0.7726}],
    }
    write_json(root / "docs" / "summary.json", summary)
    (root / "pin-source.txt").write_text("analyzer source bytes\n", encoding="utf-8", newline="\n")
    pin_sha = hashlib.sha256((root / "pin-source.txt").read_bytes()).hexdigest()
    claims = [
        {
            "id": "claim-median",
            "claim": "The median retained share is 0.7772.",
            "supports": ["median"],
            "contradicts": [],
            "source": "docs/summary.json",
        }
    ]
    results = [
        {
            "id": "median",
            "run_id": "summary-run",
            "name": "median",
            "value": value,
            "artifact_id": "summary",
            "locator": "/decision/median",
        }
    ]
    if extra_claim:
        write_json(root / "docs" / "other.json", {"decision": {"threshold": 0.25}})
        results.append({
            "id": "threshold",
            "run_id": "summary-run",
            "name": "threshold",
            "value": 0.25,
            "artifact_id": "other",
            "locator": "/decision/threshold",
        })
        claims.append({
            "id": "claim-other",
            "claim": "The first arm threshold is 0.25.",
            "supports": ["threshold"],
            "contradicts": [],
            "source": "docs/other.json",
        })
    return {
        "format": "runevidence-author-batch-v1",
        "runs": [
            {
                "id": "summary-run",
                "name": "Summary across lineages",
                "role": "analysis-summary",
                "analysis_summary": {
                    "source_artifacts": ["summary", "pin-source"],
                    "contributing_runs": [],
                    "notes": "Derived aggregate.",
                },
                "provenance_pins": [
                    {"name": "analyzer", "sha256": pin_sha, "artifact_id": "pin-source"}
                ],
            }
        ],
        "artifacts": [
            {"id": "summary", "path": "docs/summary.json", "kind": "metrics"},
            {"id": "pin-source", "path": "pin-source.txt", "kind": "source"},
            *(
                [{"id": "other", "path": "docs/other.json", "kind": "metrics"}]
                if extra_claim else []
            ),
        ],
        "results": results,
        "evidence": claims,
        "relationships": [],
    }


def make_experiment(tmp_path: Path, *, extra_claim: bool = False, capsys=None) -> Path:
    root = tmp_path / "exp"
    root.mkdir(parents=True)
    write_json(
        root / "runevidence.json",
        {
            "schema_version": "0.1",
            "project": {"id": "p", "name": "p"},
            "runs": [],
            "artifacts": [],
            "results": [],
            "evidence": [],
        },
    )
    batch = batch_for(root, extra_claim=extra_claim)
    batch_path = tmp_path / "batch.json"
    write_json(batch_path, batch)
    assert main(["author-batch", str(root), "--file", str(batch_path)]) == 0
    if capsys is not None:
        capsys.readouterr()
    return root


def test_claim_review_before_after_shows_old_new_and_heuristic(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    before = tmp_path / "before.json"
    before.write_bytes((root / "runevidence.json").read_bytes())
    old_manifest = (root / "runevidence.json").read_bytes()
    summary = root / "docs" / "summary.json"
    summary.write_text(
        summary.read_text(encoding="utf-8").replace('"median": 0.7772', '"median": 0.7773'),
        encoding="utf-8",
    )
    assert main(["rehash", str(root), "id:summary"]) == 0
    capsys.readouterr()
    changed_manifest = (root / "runevidence.json").read_bytes()
    assert changed_manifest != old_manifest

    assert main(["claim-review", str(root), "--before", str(before), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "runevidence-claim-review-v1"
    assert data["mode"] == "before-after-diff"
    assert data["integrity"]["passed"] is True
    assert data["source_values"]["passed"] is True
    assert data["claim_review"]["outstanding"] == 1
    assert data["scientific_validity"] == "not_evaluated"
    claim = next(c for c in data["claims"] if c["id"] == "claim-median")
    assert claim["claim"] == "The median retained share is 0.7772."
    assert claim["source"] == "docs/summary.json"
    result_change = next(c for c in claim["changes"] if c["kind"] == "result")
    assert result_change["id"] == "median"
    assert result_change["old_value"] == 0.7772
    assert result_change["new_value"] == 0.7773
    assert result_change["artifact_path"] == "docs/summary.json"
    assert result_change["new_locator"] == "/decision/median"
    hint = claim["heuristic"]["result_hints"][0]["checks"]
    assert {row["field"]: row["literal_in_claim_text"] for row in hint} == {
        "old_value": True,
        "new_value": False,
    }
    # The review command is read-only.
    assert (root / "runevidence.json").read_bytes() == changed_manifest

    assert main(["claim-review", str(root), "--before", str(before), "--gate"]) == 1
    text = capsys.readouterr().out
    assert "needs human text review" in text
    assert "Scientific validity: not evaluated" in text
    assert "no prose was rewritten" in text


def test_claim_review_only_affected_claim_and_gate(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, extra_claim=True, capsys=capsys)
    before = tmp_path / "before.json"
    before.write_bytes((root / "runevidence.json").read_bytes())
    summary = root / "docs" / "summary.json"
    summary.write_text(
        summary.read_text(encoding="utf-8").replace('"median": 0.7772', '"median": 0.7773'),
        encoding="utf-8",
    )
    assert main(["rehash", str(root), "id:summary"]) == 0
    capsys.readouterr()

    assert main(["claim-review", str(root), "--before", str(before), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [c["id"] for c in data["claims"]] == ["claim-median"]
    assert data["claim_review"]["outstanding"] == 1
    assert data["claim_review"]["total_claims"] == 2
    assert main(["claim-review", str(root), "--before", str(before), "--gate"]) == 1
    capsys.readouterr()


def test_claim_review_current_heuristic_finds_only_stale_literal(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, extra_claim=True, capsys=capsys)
    summary = root / "docs" / "summary.json"
    summary.write_text(
        summary.read_text(encoding="utf-8").replace('"median": 0.7772', '"median": 0.7773'),
        encoding="utf-8",
    )
    assert main(["rehash", str(root), "id:summary"]) == 0
    capsys.readouterr()

    assert main(["claim-review", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["mode"] == "current-heuristic"
    assert data["integrity"]["passed"] is True
    assert data["source_values"]["passed"] is True
    assert data["scientific_validity"] == "not_evaluated"
    outstanding = [c for c in data["claims"] if c["review_required"]]
    assert [c["id"] for c in outstanding] == ["claim-median"]
    assert outstanding[0]["reasons"] == ["heuristic_near_miss_literal"]
    near = outstanding[0]["near_misses"]
    assert len(near) == 1
    assert near[0]["literal"] == "0.7772"
    assert near[0]["result_id"] == "median"
    assert near[0]["result_value"] == 0.7773
    assert near[0]["artifact_path"] == "docs/summary.json"
    assert near[0]["locator"] == "/decision/median"
    assert "heuristic" in data["note"].lower()
    assert main(["claim-review", str(root), "--gate"]) == 1
    capsys.readouterr()

    # A clean claimed value matching its result does not trigger a candidate.
    clean = make_experiment(tmp_path / "clean", capsys=capsys)
    assert main(["claim-review", str(clean), "--json"]) == 0
    clean_data = json.loads(capsys.readouterr().out)
    assert clean_data["claim_review"]["outstanding"] == 0
    assert main(["claim-review", str(clean), "--gate"]) == 0
    capsys.readouterr()


def test_claim_review_integrity_failure_is_distinct_from_claim_review(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    summary = root / "docs" / "summary.json"
    summary.write_text(summary.read_text(encoding="utf-8").replace("0.7772", "0.5"), encoding="utf-8")
    assert main(["claim-review", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["integrity"]["passed"] is False
    assert data["integrity"]["errors"] > 0
    assert data["source_values"]["passed"] is False
    claim = next(c for c in data["claims"] if c["id"] == "claim-median")
    assert claim["review_required"] is True
    assert "integrity_claim_at_risk" in claim["reasons"]
    assert claim["integrity_findings"]
    assert data["scientific_validity"] == "not_evaluated"
    assert main(["claim-review", str(root), "--gate"]) == 1
    capsys.readouterr()


def test_assurance_present_pins_verified_and_modified_source_mismatch(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    assert main(["assurance", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "runevidence-assurance-v1"
    assert data["integrity"]["passed"] is True
    assert data["scientific_validity"] == "not_evaluated"
    assert data["assurance_levels"]["recorded_and_byte_verified_present_artifacts"] == 2
    assert data["assurance_levels"]["recorded_metric_values_with_verified_locator"] == 1
    assert data["assurance_levels"]["declared_unverified_provenance_pins"] == 0
    assert data["summary"]["analysis_summaries"] == 1
    summary_run = data["analysis_summaries"][0]
    assert summary_run["run_id"] == "summary-run"
    assert summary_run["role"] == "analysis-summary"
    assert {row["id"] for row in summary_run["source_artifacts"]} == {"summary", "pin-source"}
    assert summary_run["results"][0]["id"] == "median"
    assert summary_run["results"][0]["locator"] == "/decision/median"
    assert summary_run["results"][0]["status"] == "value_verified"
    pin = data["provenance_pins"][0]
    assert pin["name"] == "analyzer"
    assert pin["status"] == "verified_present_bytes"
    assert pin["assurance_level"] == "recorded_and_byte_verified_present_artifact"
    assert pin["recorded_artifact_sha256"] == pin["declared_sha256"]
    artifact = next(a for a in data["artifacts"] if a["id"] == "pin-source")
    assert artifact["status"] == "byte_verified" and artifact["byte_verified"] is True

    (root / "pin-source.txt").write_text("modified analyzer source bytes\n", encoding="utf-8")
    assert main(["assurance", str(root), "--json"]) == 0
    broken = json.loads(capsys.readouterr().out)
    assert broken["integrity"]["passed"] is False
    broken_artifact = next(a for a in broken["artifacts"] if a["id"] == "pin-source")
    assert broken_artifact["status"] == "not_verified"
    assert broken_artifact["byte_verified"] is False
    broken_pin = broken["provenance_pins"][0]
    assert broken_pin["status"] == "declared_unverified"
    assert broken_pin["reason"] == "named artifact is not byte-verified"
    assert broken["summary"]["provenance_pins_verified_present_bytes"] == 0
    assert broken["assurance_levels"]["declared_unverified_provenance_pins"] == 1
    assert broken["scientific_validity"] == "not_evaluated"
    assert main(["assurance", str(root)]) == 0
    text = capsys.readouterr().out
    assert "recorded and byte-verified present artifacts" in text
    assert "Scientific validity: not evaluated" in text
    assert "not verified" in text


def test_assurance_declared_mismatch_and_absent_pin_categories(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    run = next(r for r in document["runs"] if r["id"] == "summary-run")
    pin_sha = run["metadata"]["provenance_pins"][0]["sha256"]
    run["metadata"]["provenance_pins"] = [
        {"name": "wrong-digest", "sha256": "0" * 64, "artifact_id": "pin-source"},
        {"name": "no-artifact", "sha256": "1" * 64},
        {"name": "absent-artifact", "sha256": "2" * 64, "artifact_id": "ghost"},
        {"name": "measured", "sha256": pin_sha, "artifact_id": "pin-source"},
    ]
    (root / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    assert main(["assurance", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    pins = {p["name"]: p for p in data["provenance_pins"]}
    assert pins["wrong-digest"]["status"] == "declared_mismatch"
    assert pins["wrong-digest"]["mismatch"] is True
    assert pins["wrong-digest"]["recorded_artifact_sha256"] == pin_sha
    assert pins["no-artifact"]["status"] == "declared_unverified"
    assert pins["no-artifact"]["reason"] == "no present artifact_id names the pinned source"
    assert pins["absent-artifact"]["status"] == "declared_unverified"
    assert pins["absent-artifact"]["reason"] == "artifact_id is not a recorded artifact in the manifest"
    assert pins["measured"]["status"] == "verified_present_bytes"
    assert data["summary"]["provenance_pins_total"] == 4
    assert data["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert data["summary"]["provenance_pins_mismatch"] == 1
    assert data["assurance_levels"]["declared_unverified_provenance_pins"] == 3
    assert data["scientific_validity"] == "not_evaluated"


def test_different_aggregate_layout_is_not_special_cased(tmp_path: Path, capsys):
    root = tmp_path / "other"
    root.mkdir()
    layout = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [],
    }
    write_json(root / "runevidence.json", layout)
    write_json(
        root / "reports" / "nested" / "bigger.json",
        {"arms": [{"metric": 0.41}, {"metric": 0.52}], "decision": {"choice": "second"}},
    )
    batch = {
        "format": "runevidence-author-batch-v1",
        "runs": [
            {
                "id": "other-summary",
                "name": "Different aggregate layout",
                "role": "analysis-summary",
                "analysis_summary": {
                    "source_artifacts": ["nested-summary"],
                    "contributing_runs": [],
                },
            }
        ],
        "artifacts": [{"id": "nested-summary", "path": "reports/nested/bigger.json"}],
        "results": [
            {
                "id": "second-metric",
                "run_id": "other-summary",
                "name": "second_arm_metric",
                "value": 0.52,
                "artifact_id": "nested-summary",
                "locator": "/arms/1/metric",
            },
            {
                "id": "choice",
                "run_id": "other-summary",
                "name": "choice",
                "value": "second",
                "artifact_id": "nested-summary",
                "locator": "/decision/choice",
            },
        ],
        "evidence": [
            {
                "id": "claim-other-layout",
                "claim": "The second arm metric is 0.52 and the choice is second.",
                "supports": ["second-metric", "choice"],
                "contradicts": [],
                "source": "reports/nested/bigger.json",
            }
        ],
        "relationships": [],
    }
    batch_path = write_json(tmp_path / "batch.json", batch)
    assert main(["author-batch", str(root), "--file", str(batch_path)]) == 0
    capsys.readouterr()
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    assurance_data = json.loads(capsys.readouterr().out)
    assert assurance_data["summary"]["analysis_summaries"] == 1
    assert assurance_data["summary"]["results_value_verified"] == 2
    assert assurance_data["analysis_summaries"][0]["source_artifacts"][0]["path"] == "reports/nested/bigger.json"

    before = tmp_path / "before-other.json"
    before.write_bytes((root / "runevidence.json").read_bytes())
    write_json(
        root / "reports" / "nested" / "bigger.json",
        {"arms": [{"metric": 0.41}, {"metric": 0.53}], "decision": {"choice": "second"}},
    )
    assert main(["rehash", str(root), "id:nested-summary"]) == 0
    capsys.readouterr()
    assert main(["claim-review", str(root), "--before", str(before), "--json"]) == 0
    review = json.loads(capsys.readouterr().out)
    assert [c["id"] for c in review["claims"]] == ["claim-other-layout"]
    change = next(c for c in review["claims"][0]["changes"] if c["kind"] == "result")
    assert change["old_value"] == 0.52 and change["new_value"] == 0.53
    assert change["new_locator"] == "/arms/1/metric"

def test_claim_review_does_not_call_missing_or_changed_source_passed(tmp_path: Path, capsys):
    missing = make_experiment(tmp_path / "missing", capsys=capsys)
    (missing / "docs" / "summary.json").unlink()
    assert main(["claim-review", str(missing), "--json"]) == 0
    missing_data = json.loads(capsys.readouterr().out)
    assert missing_data["source_values"]["passed"] is False
    assert missing_data["source_values"]["unverified_results"][0]["id"] == "median"
    assert any(
        row["subject"] == "summary"
        for row in missing_data["source_values"]["findings"]
    )
    assert main(["claim-review", str(missing), "--gate"]) == 1
    text = capsys.readouterr().out
    assert "checked and passed" not in text
    assert "checked with unverified or mismatched values" in text

    changed = make_experiment(tmp_path / "changed", capsys=capsys)
    summary = changed / "docs" / "summary.json"
    summary.write_text(
        summary.read_text(encoding="utf-8").replace("0.7772", "0.5"), encoding="utf-8"
    )
    assert main(["claim-review", str(changed), "--json"]) == 0
    changed_data = json.loads(capsys.readouterr().out)
    assert changed_data["source_values"]["passed"] is False
    codes = {row["code"] for row in changed_data["source_values"]["findings"]}
    assert "hash-mismatch" in codes
    assert any(row["id"] == "median" for row in changed_data["source_values"]["unverified_results"])


def test_claim_review_reports_result_without_locator_as_unchecked(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    document["results"].append({
        "id": "unlocated",
        "run_id": "summary-run",
        "name": "manual",
        "value": 1,
    })
    (root / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert main(["claim-review", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source_values"]["passed"] is False
    row = next(
        item for item in data["source_values"]["unverified_results"]
        if item["id"] == "unlocated"
    )
    assert row["status"] == "no_locator"
    assert "no recorded source locator" in row["reason"]


def test_claim_review_handles_huge_integer_result_value_without_overflow(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    document["results"].append({
        "id": "huge",
        "run_id": "summary-run",
        "name": "huge",
        "value": 10 ** 400,
    })
    document["evidence"].append({
        "id": "claim-huge",
        "claim": "The metric is close to 1.",
        "supports": ["huge"],
        "contradicts": [],
    })
    (root / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert main(["claim-review", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    claim = next(item for item in data["claims"] if item["id"] == "claim-huge")
    assert claim["review_required"] is False


def test_assurance_text_escapes_metadata_strings(tmp_path: Path, capsys):
    root = make_experiment(tmp_path, capsys=capsys)
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    run = next(item for item in document["runs"] if item["id"] == "summary-run")
    run["metadata"]["analysis_summary"]["source_artifacts"] = [
        "bad\x1b[31mSPOOF\nsecond"
    ]
    run["metadata"]["analysis_summary"]["contributing_runs"] = [
        "also\x1b[0mSPOOF\nsecond"
    ]
    (root / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert main(["assurance", str(root)]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "\\u001b" in out
    assert "\nsecond" not in out
    assert "\\nsecond" in out


def test_pin_bind_apply_updates_unbound_pin_to_verified_present_bytes(
    tmp_path: Path, capsys
):
    root = make_experiment(tmp_path, capsys=capsys)
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    run = next(item for item in document["runs"] if item["id"] == "summary-run")
    pin = run["metadata"]["provenance_pins"][0]
    pin.pop("artifact_id", None)
    manifest = root / "runevidence.json"
    manifest.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert main(["assurance", str(root), "--json"]) == 0
    before = json.loads(capsys.readouterr().out)
    assert before["provenance_pins"][0]["status"] == "declared_unverified"
    plan = {
        "format": "runevidence-provenance-pin-binding-plan-v1",
        "run_id": "summary-run",
        "pin_name": "analyzer",
        "artifact_id": "pin-source",
        "expected_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
    }
    plan_path = tmp_path / "bind.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8", newline="\n")
    assert main(
        ["pin-bind", str(root), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    pin_row = data["provenance_pins"][0]
    assert pin_row["status"] == "verified_present_bytes"
    assert pin_row["artifact_id"] == "pin-source"
    assert pin_row["declared_sha256"] == pin_row["recorded_artifact_sha256"]
    assert data["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert data["summary"]["provenance_pins_declared_unverified"] == 0
    assert data["scientific_validity"] == "not_evaluated"


def test_assurance_artifact_refuses_byte_verified_on_any_error_finding(
    tmp_path: Path, monkeypatch
):
    from pathlib import Path

    from runevidence import run_assurance
    from runevidence.checks import Report
    from runevidence.findings import Code, Finding, Severity

    root = make_experiment(tmp_path)
    report = Report(
        manifest_path=root / "runevidence.json",
        findings=[
            Finding(
                code=Code.locator_unreadable,
                severity=Severity.error,
                subject="pin-source",
                message="fixed test finding",
            )
        ],
    )
    monkeypatch.setattr(run_assurance, "run_checks", lambda loaded: report)
    manifest = root / "runevidence.json"
    from runevidence.manifest import load_manifest

    loaded = load_manifest(manifest)
    data = run_assurance.assurance(loaded, manifest_path=str(manifest))
    row = next(item for item in data["artifacts"] if item["id"] == "pin-source")
    assert row["status"] == "not_verified"
    assert row["byte_verified"] is False
    assert row["findings"][0]["code"] == "locator-unreadable"
    pin = data["provenance_pins"][0]
    assert pin["status"] == "declared_unverified"
    assert pin["reason"] == "named artifact is not byte-verified"
    assert data["summary"]["provenance_pins_verified_present_bytes"] == 0
