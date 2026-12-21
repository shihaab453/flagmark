"""Compact end-to-end acceptance matrix over two fixtures.

The positive arm copies committed public files from ``examples/dogfood-sklearn``
into a fresh temporary experiment, authors one analysis-summary run, result,
claim and bound provenance pin through supported CLI commands, and exercises
integrity, impact, rehash, claim review, workspace propagation and restoration.
The negative arm is a tiny synthetic fixture whose values are not public data;
it keeps one deliberately mismatched provenance pin and checks the refusal
and review states around an altered artifact value.

No command in this module writes to the committed example source files.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from runevidence.cli import main
from runevidence.rungraph_cli import main as rungraph_main

REPO = Path(__file__).resolve().parents[1]
PUBLIC_SOURCE = REPO / "examples" / "dogfood-sklearn"
PUBLIC_FILES = ("REPORT.md", "runs/logreg/metrics.json")
MANIFEST = "runevidence.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256_bytes(path.read_bytes())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run_cli(function, argv: list[str], capsys, *, expected: int) -> str:
    capsys.readouterr()
    exit_code = function(argv)
    captured = capsys.readouterr()
    assert exit_code == expected, (
        f"{argv} exited {exit_code}, expected {expected}\n"
        f"stdout:\n{captured.out}\nstderr:\n{captured.err}"
    )
    assert captured.err == "", f"{argv} wrote stderr:\n{captured.err}"
    return captured.out


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def json_out(text: str) -> dict:
    return json.loads(text)


def author_public_experiment(study: Path, capsys) -> tuple[Path, str, str, bytes]:
    """Copy public fixture bytes into a new experiment and author it via CLI."""
    experiment = study / "dogfood-sklearn-logreg"
    for relative in PUBLIC_FILES:
        target = experiment / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PUBLIC_SOURCE / relative, target)

    run_cli(
        main,
        [
            "init",
            str(experiment),
            "--id",
            "dogfood-sklearn-logreg",
            "--name",
            "Dogfood sklearn logistic regression",
        ],
        capsys,
        expected=0,
    )
    document = json_out((experiment / MANIFEST).read_text(encoding="utf-8"))
    metrics_artifact = next(
        artifact["id"]
        for artifact in document["artifacts"]
        if artifact["path"] == "runs/logreg/metrics.json"
    )
    report_artifact = next(
        artifact["id"]
        for artifact in document["artifacts"]
        if artifact["path"] == "REPORT.md"
    )
    metrics_bytes = (experiment / "runs/logreg/metrics.json").read_bytes()

    batch = {
        "format": "runevidence-author-batch-v1",
        "runs": [
            {
                "id": "logreg-summary",
                "name": "Logistic regression copied public summary",
                "role": "analysis-summary",
                "analysis_summary": {
                    "source_artifacts": [metrics_artifact, report_artifact],
                    "contributing_runs": ["run-logreg"],
                    "notes": "Authored from copied public dogfood-sklearn files.",
                },
                "provenance_pins": [
                    {
                        "name": "logreg-metrics-pin",
                        "sha256": sha256_bytes(metrics_bytes),
                        "artifact_id": metrics_artifact,
                        "notes": "Copied public dogfood-sklearn metrics.",
                    }
                ],
            }
        ],
        "results": [
            {
                "id": "logreg-accuracy",
                "run_id": "run-logreg",
                "name": "test_accuracy",
                "value": 0.986,
                "artifact_id": metrics_artifact,
                "locator": "/test/accuracy",
            }
        ],
        "evidence": [
            {
                "id": "claim-logreg-accuracy",
                "claim": "The logistic regression run reports test accuracy 0.986.",
                "supports": ["logreg-accuracy"],
                "contradicts": [],
                "source": "REPORT.md#C1",
            }
        ],
    }
    batch_path = study / "author-batch.json"
    batch_path.write_text(json.dumps(batch, indent=2) + "\n", encoding="utf-8", newline="\n")
    batch_result = json_out(
        run_cli(
            main,
            ["author-batch", str(experiment), "--file", str(batch_path), "--json"],
            capsys,
            expected=0,
        )
    )
    assert batch_result["ok"] is True
    assert batch_result["written"] is True
    assert batch_result["changed"] == {
        "runs": 1,
        "artifacts": 0,
        "results": 1,
        "evidence": 1,
        "relationships": 0,
    }
    return experiment, metrics_artifact, report_artifact, metrics_bytes


def test_public_fixture_rehash_review_restore_and_assurance(tmp_path: Path, capsys):
    source_before = tree_hashes(PUBLIC_SOURCE)
    experiment, metrics_artifact, _, original_bytes = author_public_experiment(
        tmp_path / "study", capsys
    )
    metrics_path = experiment / "runs/logreg/metrics.json"
    assert metrics_path.read_bytes() == original_bytes
    assert sha256_bytes(original_bytes) == source_before["runs/logreg/metrics.json"]

    # Clean authored state verifies and advertises verified bytes and pin.
    validated = run_cli(
        main, ["validate", str(experiment), "--strict"], capsys, expected=0
    )
    assert "OK: 0 errors, 0 warnings (exit 0)" in validated

    impact_data = json_out(
        run_cli(
            main,
            ["impact", str(experiment), "--id", metrics_artifact, "--json"],
            capsys,
            expected=0,
        )
    )
    assert [claim["id"] for claim in impact_data["claims"]] == [
        "claim-logreg-accuracy"
    ]
    assert impact_data["claims"][0]["supports"][0]["path"] == [
        "logreg-accuracy",
        metrics_artifact,
    ]
    assert impact_data["summary"]["impacted_claims"] == 1
    impact_text = run_cli(
        main, ["impact", str(experiment), "--id", "logreg-accuracy"], capsys, expected=0
    )
    assert "claim-logreg-accuracy" in impact_text
    assert "potentially affected" in impact_text.lower()

    review_clean = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert review_clean["integrity"]["passed"] is True
    assert review_clean["source_values"]["passed"] is True
    assert review_clean["claim_review"]["outstanding"] == 0
    assert review_clean["claim_review"]["total_claims"] == 1
    assert review_clean["scientific_validity"] == "not_evaluated"

    assurance_clean = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert assurance_clean["integrity"]["passed"] is True
    assert assurance_clean["integrity"]["exit_code"] == 0
    assert assurance_clean["summary"] == {
        "artifacts_total": 2,
        "artifacts_byte_verified": 2,
        "results_total": 1,
        "results_value_verified": 1,
        "provenance_pins_total": 1,
        "provenance_pins_verified_present_bytes": 1,
        "provenance_pins_declared_unverified": 0,
        "provenance_pins_mismatch": 0,
        "analysis_summaries": 1,
    }
    assert assurance_clean["assurance_levels"] == {
        "recorded_and_byte_verified_present_artifacts": 2,
        "recorded_metric_values_with_verified_locator": 1,
        "declared_unverified_provenance_pins": 0,
        "unsupported_or_unknown_upstream_evidence": 0,
    }
    pin_clean = assurance_clean["provenance_pins"][0]
    assert pin_clean["name"] == "logreg-metrics-pin"
    assert pin_clean["status"] == "verified_present_bytes"
    assert pin_clean["assurance_level"] == (
        "recorded_and_byte_verified_present_artifact"
    )
    assert pin_clean["declared_sha256"] == pin_clean["recorded_artifact_sha256"]
    assert pin_clean["declared_sha256"] == sha256_bytes(original_bytes)
    assert assurance_clean["scientific_validity"] == "not_evaluated"

    before_manifest = tmp_path / "before.json"
    before_manifest.write_bytes((experiment / MANIFEST).read_bytes())

    # Altered evidence fails integrity while structural impact stays read-only.
    altered_bytes = original_bytes.replace(b'"accuracy": 0.986', b'"accuracy": 0.9')
    assert altered_bytes != original_bytes
    metrics_path.write_bytes(altered_bytes)
    altered_validation = run_cli(
        main, ["validate", str(experiment), "--strict"], capsys, expected=1
    )
    assert "hash-mismatch" in altered_validation
    assert "result-value-mismatch" in altered_validation
    assert "claim-at-risk" in altered_validation
    assert "claim-logreg-accuracy" in altered_validation

    altered_impact = json_out(
        run_cli(
            main,
            ["impact", str(experiment), "--id", metrics_artifact, "--json"],
            capsys,
            expected=0,
        )
    )
    assert [claim["id"] for claim in altered_impact["claims"]] == [
        "claim-logreg-accuracy"
    ]
    assert altered_impact["summary"]["impacted_claims"] == 1

    assurance_altered = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert assurance_altered["integrity"]["passed"] is False
    assert assurance_altered["integrity"]["exit_code"] == 1
    assert assurance_altered["integrity"]["errors"] == 3
    assert assurance_altered["summary"]["artifacts_byte_verified"] == 1
    assert assurance_altered["summary"]["results_value_verified"] == 0
    assert assurance_altered["summary"]["provenance_pins_verified_present_bytes"] == 0
    assert assurance_altered["summary"]["provenance_pins_declared_unverified"] == 1
    assert assurance_altered["summary"]["provenance_pins_mismatch"] == 0
    artifact_altered = next(
        row for row in assurance_altered["artifacts"] if row["id"] == metrics_artifact
    )
    assert artifact_altered["status"] == "not_verified"
    assert artifact_altered["byte_verified"] is False
    result_altered = assurance_altered["results"][0]
    assert result_altered["id"] == "logreg-accuracy"
    assert result_altered["status"] == "value_not_verified"
    pin_altered = assurance_altered["provenance_pins"][0]
    assert pin_altered["status"] == "declared_unverified"
    assert pin_altered["reason"] == "named artifact is not byte-verified"
    assert assurance_altered["scientific_validity"] == "not_evaluated"

    review_altered = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert review_altered["integrity"]["passed"] is False
    assert review_altered["source_values"]["passed"] is False
    assert review_altered["claim_review"]["outstanding"] == 1
    altered_claim = review_altered["claims"][0]
    assert altered_claim["id"] == "claim-logreg-accuracy"
    assert altered_claim["reasons"] == ["integrity_claim_at_risk"]
    assert review_altered["scientific_validity"] == "not_evaluated"

    # Rehash accepts the intended value change; the bound pin then mismatches.
    rehash_out = run_cli(
        main,
        ["rehash", str(experiment), f"id:{metrics_artifact}"],
        capsys,
        expected=0,
    )
    assert "runs-logreg-metrics.json: sha256" in rehash_out
    assert "result logreg-accuracy (test_accuracy): 0.986 -> 0.9" in rehash_out
    assert "claim-logreg-accuracy" in rehash_out
    run_cli(main, ["validate", str(experiment), "--strict"], capsys, expected=0)

    assurance_rehashed = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert assurance_rehashed["integrity"]["passed"] is True
    assert assurance_rehashed["integrity"]["exit_code"] == 0
    assert assurance_rehashed["summary"]["artifacts_byte_verified"] == 2
    assert assurance_rehashed["summary"]["results_value_verified"] == 1
    assert assurance_rehashed["summary"]["provenance_pins_verified_present_bytes"] == 0
    assert assurance_rehashed["summary"]["provenance_pins_declared_unverified"] == 1
    assert assurance_rehashed["summary"]["provenance_pins_mismatch"] == 1
    assert assurance_rehashed["assurance_levels"]["declared_unverified_provenance_pins"] == 1
    assert assurance_rehashed["assurance_levels"]["unsupported_or_unknown_upstream_evidence"] == 0
    pin_rehashed = assurance_rehashed["provenance_pins"][0]
    assert pin_rehashed["status"] == "declared_mismatch"
    assert pin_rehashed["mismatch"] is True
    assert pin_rehashed["declared_sha256"] == sha256_bytes(original_bytes)
    assert pin_rehashed["recorded_artifact_sha256"] == sha256_bytes(altered_bytes)
    assert pin_rehashed["recorded_artifact_sha256"] != pin_rehashed["declared_sha256"]
    assert pin_rehashed["assurance_level"] == "declared_unverified_provenance_pin"
    assert assurance_rehashed["scientific_validity"] == "not_evaluated"
    assurance_text = run_cli(
        main, ["assurance", str(experiment)], capsys, expected=0
    )
    assert "Scientific validity: not evaluated" in assurance_text
    assert "declared_mismatch" in assurance_text

    manifest_before_review = (experiment / MANIFEST).read_bytes()
    review_rehashed = json_out(
        run_cli(
            main,
            [
                "claim-review",
                str(experiment),
                "--before",
                str(before_manifest),
                "--json",
            ],
            capsys,
            expected=0,
        )
    )
    assert review_rehashed["mode"] == "before-after-diff"
    assert review_rehashed["integrity"]["passed"] is True
    assert review_rehashed["source_values"]["passed"] is True
    assert review_rehashed["claim_review"]["outstanding"] == 1
    assert review_rehashed["claim_review"]["total_claims"] == 1
    assert review_rehashed["scientific_validity"] == "not_evaluated"
    [changed_claim] = review_rehashed["claims"]
    assert changed_claim["id"] == "claim-logreg-accuracy"
    assert changed_claim["review_required"] is True
    assert changed_claim["reasons"] == ["dependency_changed"]
    [changed_result] = changed_claim["changes"]
    assert changed_result["id"] == "logreg-accuracy"
    assert changed_result["old_value"] == 0.986
    assert changed_result["new_value"] == 0.9
    assert changed_result["artifact_path"] == "runs/logreg/metrics.json"
    assert changed_result["new_locator"] == "/test/accuracy"
    hints = changed_claim["heuristic"]["result_hints"][0]["checks"]
    assert {row["field"]: row["literal_in_claim_text"] for row in hints} == {
        "old_value": True,
        "new_value": False,
    }
    assert (experiment / MANIFEST).read_bytes() == manifest_before_review

    review_gate = run_cli(
        main,
        ["claim-review", str(experiment), "--before", str(before_manifest), "--gate"],
        capsys,
        expected=1,
    )
    assert "needs human text review" in review_gate
    assert "Scientific validity: not evaluated" in review_gate
    assert "no prose was rewritten" in review_gate
    assert (experiment / MANIFEST).read_bytes() == manifest_before_review

    # Restore the public bytes and rehash back to a validated state.
    metrics_path.write_bytes(original_bytes)
    restore_out = run_cli(
        main,
        ["rehash", str(experiment), f"id:{metrics_artifact}"],
        capsys,
        expected=0,
    )
    assert "result logreg-accuracy (test_accuracy): 0.9 -> 0.986" in restore_out
    run_cli(main, ["validate", str(experiment), "--strict"], capsys, expected=0)
    assurance_restored = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert assurance_restored["integrity"]["passed"] is True
    assert assurance_restored["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert assurance_restored["summary"]["provenance_pins_declared_unverified"] == 0
    assert assurance_restored["summary"]["provenance_pins_mismatch"] == 0
    assert assurance_restored["scientific_validity"] == "not_evaluated"
    pin_restored = assurance_restored["provenance_pins"][0]
    assert pin_restored["status"] == "verified_present_bytes"
    assert pin_restored["recorded_artifact_sha256"] == sha256_bytes(original_bytes)
    review_restored = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert review_restored["integrity"]["passed"] is True
    assert review_restored["claim_review"]["outstanding"] == 0
    assert review_restored["scientific_validity"] == "not_evaluated"

    assert metrics_path.read_bytes() == (PUBLIC_SOURCE / "runs/logreg/metrics.json").read_bytes()
    assert tree_hashes(PUBLIC_SOURCE) == source_before


def test_workspace_member_authored_manifest_propagation_and_restore(tmp_path: Path, capsys):
    source_before = tree_hashes(PUBLIC_SOURCE)
    study = tmp_path / "study"
    experiment, metrics_artifact, _, original_bytes = author_public_experiment(
        study, capsys
    )
    document = json_out((experiment / MANIFEST).read_text(encoding="utf-8"))
    assert any(run["id"] == "logreg-summary" for run in document["runs"])
    assert any(result["id"] == "logreg-accuracy" for result in document["results"])
    assert [claim["id"] for claim in document["evidence"]] == ["claim-logreg-accuracy"]

    init_result = json_out(
        run_cli(
            rungraph_main,
            ["init", str(study), "--id", "study", "--name", "Study", "--json"],
            capsys,
            expected=0,
        )
    )
    [member] = init_result["members"]
    assert member["path"] == "dogfood-sklearn-logreg"
    assert member["manifest"] == MANIFEST
    provisional_id = member["id"]

    workspace_path = study / "rungraph.json"
    workspace_before = workspace_path.read_bytes()
    run_cli(
        rungraph_main,
        [
            "member",
            "rename",
            str(study),
            "--id",
            provisional_id,
            "--new-id",
            "public-run",
            "--expected-sha256",
            sha256_bytes(workspace_before),
        ],
        capsys,
        expected=0,
    )
    workspace_doc = json_out(workspace_path.read_text(encoding="utf-8"))
    assert [item["id"] for item in workspace_doc["members"]] == ["public-run"]

    workspace_claim = {
        "id": "workspace-logreg-claim",
        "claim": "The copied public logistic regression summary supports the workspace claim.",
        "supports": [{"member": "public-run", "id": "claim-logreg-accuracy"}],
        "contradicts": [],
        "source": "REPORT.md#C1",
    }
    claim_path = study / "workspace-claim.json"
    claim_path.write_text(
        json.dumps(workspace_claim, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    claim_result = json_out(
        run_cli(
            rungraph_main,
            [
                "claim",
                "add",
                str(study),
                "--file",
                str(claim_path),
                "--expected-sha256",
                sha256_file(workspace_path),
                "--json",
            ],
            capsys,
            expected=0,
        )
    )
    assert claim_result["written"] is True

    clean_validation = json_out(
        run_cli(
            rungraph_main,
            ["validate", str(study), "--strict", "--json"],
            capsys,
            expected=0,
        )
    )
    assert clean_validation["members"][0]["id"] == "public-run"
    assert clean_validation["members"][0]["load_error"] is None
    assert clean_validation["members"][0]["counts"] == {"error": 0, "warning": 0}
    clean_labels = {
        claim["id"]: claim["labels"] for claim in clean_validation["claims"]
    }
    assert clean_labels == {
        "claim-logreg-accuracy": ["supported"],
        "workspace-logreg-claim": ["supported"],
    }
    clean_report = json_out(
        run_cli(rungraph_main, ["report", str(study), "--json"], capsys, expected=0)
    )
    assert clean_report["exit_code"] == 0
    assert {
        claim["id"]: claim["labels"] for claim in clean_report["claims"]
    } == clean_labels
    clean_impact = json_out(
        run_cli(
            rungraph_main,
            [
                "impact",
                str(study),
                "--from",
                f"artifact:public-run#{metrics_artifact}",
            ],
            capsys,
            expected=0,
        )
    )
    assert clean_impact["unresolved"] == []
    assert {
        claim["id"]: claim["labels"] for claim in clean_impact["claims"]
    } == clean_labels

    # Alter the member's real copied artifact: at-risk propagates to both claims.
    metrics_path = experiment / "runs/logreg/metrics.json"
    altered_bytes = original_bytes.replace(b'"accuracy": 0.986', b'"accuracy": 0.9')
    metrics_path.write_bytes(altered_bytes)
    altered_validation = json_out(
        run_cli(
            rungraph_main,
            ["validate", str(study), "--strict", "--json"],
            capsys,
            expected=1,
        )
    )
    member_row = altered_validation["members"][0]
    assert member_row["counts"] == {"error": 3, "warning": 0}
    assert {finding["code"] for finding in member_row["findings"]} == {
        "hash-mismatch",
        "result-value-mismatch",
        "claim-at-risk",
    }
    at_risk_labels = {
        "claim-logreg-accuracy": ["at-risk"],
        "workspace-logreg-claim": ["at-risk"],
    }
    assert {
        claim["id"]: claim["labels"] for claim in altered_validation["claims"]
    } == at_risk_labels
    assert altered_validation["exit_code"] == 1
    responsibility = {
        item["node"]: item["claims"] for item in altered_validation["impact"]
    }
    assert responsibility[f"artifact:public-run#{metrics_artifact}"] == [
        "claim-logreg-accuracy",
        "workspace-logreg-claim",
    ]
    assert responsibility["result:public-run#logreg-accuracy"] == [
        "claim-logreg-accuracy",
        "workspace-logreg-claim",
    ]

    altered_report = json_out(
        run_cli(rungraph_main, ["report", str(study), "--json"], capsys, expected=1)
    )
    assert altered_report["exit_code"] == 1
    assert {
        claim["id"]: claim["labels"] for claim in altered_report["claims"]
    } == at_risk_labels
    assert {
        item["node"]: item["claims"] for item in altered_report["impact"]
    } == responsibility

    altered_impact = json_out(
        run_cli(
            rungraph_main,
            [
                "impact",
                str(study),
                "--from",
                f"artifact:public-run#{metrics_artifact}",
            ],
            capsys,
            expected=0,
        )
    )
    assert altered_impact["unresolved"] == []
    assert {
        claim["id"]: claim["labels"] for claim in altered_impact["claims"]
    } == at_risk_labels

    # Restoring the member's copied bytes restores validated workspace state.
    metrics_path.write_bytes(original_bytes)
    restored_validation = json_out(
        run_cli(
            rungraph_main,
            ["validate", str(study), "--strict", "--json"],
            capsys,
            expected=0,
        )
    )
    assert restored_validation["members"][0]["counts"] == {"error": 0, "warning": 0}
    assert {
        claim["id"]: claim["labels"] for claim in restored_validation["claims"]
    } == clean_labels
    restored_report = json_out(
        run_cli(rungraph_main, ["report", str(study), "--json"], capsys, expected=0)
    )
    assert restored_report["exit_code"] == 0
    assert {
        claim["id"]: claim["labels"] for claim in restored_report["claims"]
    } == clean_labels
    restored_impact = json_out(
        run_cli(
            rungraph_main,
            [
                "impact",
                str(study),
                "--from",
                f"artifact:public-run#{metrics_artifact}",
            ],
            capsys,
            expected=0,
        )
    )
    assert {
        claim["id"]: claim["labels"] for claim in restored_impact["claims"]
    } == clean_labels
    run_cli(main, ["validate", str(experiment), "--strict"], capsys, expected=0)
    assert metrics_path.read_bytes() == (PUBLIC_SOURCE / "runs/logreg/metrics.json").read_bytes()
    assert tree_hashes(PUBLIC_SOURCE) == source_before


def test_tiny_synthetic_negative_fixture_assurance_and_review_state(tmp_path: Path, capsys):
    """Synthetic values only, not public data: mismatched pin plus altered value."""
    experiment = tmp_path / "synthetic-negative"
    experiment.mkdir()
    metrics_path = experiment / "metrics.json"
    original_bytes = b'{"score": 0.5}\n'
    metrics_path.write_bytes(original_bytes)

    run_cli(
        main,
        [
            "init",
            str(experiment),
            "--id",
            "synthetic-negative",
            "--name",
            "Synthetic negative fixture",
        ],
        capsys,
        expected=0,
    )
    batch = {
        "format": "runevidence-author-batch-v1",
        "runs": [
            {
                "id": "synthetic-run",
                "name": "Synthetic negative run",
                "role": "analysis-summary",
                "analysis_summary": {
                    "source_artifacts": ["metrics.json"],
                    "contributing_runs": [],
                },
                "provenance_pins": [
                    {
                        "name": "synthetic-pin",
                        "sha256": "0" * 64,
                        "artifact_id": "metrics.json",
                    }
                ],
            }
        ],
        "results": [
            {
                "id": "synthetic-score",
                "run_id": "synthetic-run",
                "name": "score",
                "value": 0.5,
                "artifact_id": "metrics.json",
                "locator": "/score",
            }
        ],
        "evidence": [
            {
                "id": "claim-synthetic-score",
                "claim": "The synthetic run records score 0.5.",
                "supports": ["synthetic-score"],
                "contradicts": [],
                "source": "synthetic-fixture",
            }
        ],
    }
    batch_path = tmp_path / "synthetic-batch.json"
    batch_path.write_text(
        json.dumps(batch, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    batch_result = json_out(
        run_cli(
            main,
            ["author-batch", str(experiment), "--file", str(batch_path), "--json"],
            capsys,
            expected=0,
        )
    )
    assert batch_result["changed"] == {
        "runs": 1,
        "artifacts": 0,
        "results": 1,
        "evidence": 1,
        "relationships": 0,
    }

    run_cli(main, ["validate", str(experiment), "--strict"], capsys, expected=0)
    clean_assurance = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert clean_assurance["integrity"]["passed"] is True
    assert clean_assurance["summary"]["artifacts_byte_verified"] == 1
    assert clean_assurance["summary"]["results_value_verified"] == 1
    assert clean_assurance["summary"]["provenance_pins_total"] == 1
    assert clean_assurance["summary"]["provenance_pins_verified_present_bytes"] == 0
    assert clean_assurance["summary"]["provenance_pins_declared_unverified"] == 1
    assert clean_assurance["summary"]["provenance_pins_mismatch"] == 1
    assert clean_assurance["scientific_validity"] == "not_evaluated"
    clean_pin = clean_assurance["provenance_pins"][0]
    assert clean_pin["name"] == "synthetic-pin"
    assert clean_pin["status"] == "declared_mismatch"
    assert clean_pin["mismatch"] is True
    assert clean_pin["declared_sha256"] == "0" * 64
    assert clean_pin["recorded_artifact_sha256"] == sha256_bytes(original_bytes)
    clean_review = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert clean_review["integrity"]["passed"] is True
    assert clean_review["source_values"]["passed"] is True
    assert clean_review["claim_review"]["outstanding"] == 0
    assert clean_review["claim_review"]["total_claims"] == 1
    assert clean_review["scientific_validity"] == "not_evaluated"

    # Negative path: change the synthetic recorded value without rehashing.
    altered_bytes = b'{"score": 0.7}\n'
    metrics_path.write_bytes(altered_bytes)
    altered_validation = run_cli(
        main, ["validate", str(experiment), "--strict"], capsys, expected=1
    )
    assert "hash-mismatch" in altered_validation
    assert "result-value-mismatch" in altered_validation
    assert "claim-at-risk" in altered_validation
    assert "claim-synthetic-score" in altered_validation

    artifact_impact = json_out(
        run_cli(
            main,
            ["impact", str(experiment), "--id", "metrics.json", "--json"],
            capsys,
            expected=0,
        )
    )
    assert [claim["id"] for claim in artifact_impact["claims"]] == [
        "claim-synthetic-score"
    ]
    assert artifact_impact["claims"][0]["supports"][0]["path"] == [
        "synthetic-score",
        "metrics.json",
    ]
    result_impact = json_out(
        run_cli(
            main,
            ["impact", str(experiment), "--id", "synthetic-score", "--json"],
            capsys,
            expected=0,
        )
    )
    assert [claim["id"] for claim in result_impact["claims"]] == [
        "claim-synthetic-score"
    ]
    assert result_impact["summary"]["impacted_claims"] == 1

    altered_assurance = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert altered_assurance["integrity"]["passed"] is False
    assert altered_assurance["integrity"]["exit_code"] == 1
    assert altered_assurance["integrity"]["errors"] == 3
    assert altered_assurance["summary"]["artifacts_byte_verified"] == 0
    assert altered_assurance["summary"]["results_value_verified"] == 0
    assert altered_assurance["summary"]["provenance_pins_verified_present_bytes"] == 0
    assert altered_assurance["summary"]["provenance_pins_declared_unverified"] == 1
    assert altered_assurance["summary"]["provenance_pins_mismatch"] == 0
    assert altered_assurance["summary"]["analysis_summaries"] == 1
    assert altered_assurance["assurance_levels"] == {
        "recorded_and_byte_verified_present_artifacts": 0,
        "recorded_metric_values_with_verified_locator": 0,
        "declared_unverified_provenance_pins": 1,
        "unsupported_or_unknown_upstream_evidence": 2,
    }
    altered_artifact = altered_assurance["artifacts"][0]
    assert altered_artifact["id"] == "metrics.json"
    assert altered_artifact["status"] == "not_verified"
    assert altered_artifact["byte_verified"] is False
    altered_result = altered_assurance["results"][0]
    assert altered_result["id"] == "synthetic-score"
    assert altered_result["status"] == "value_not_verified"
    assert altered_result["value_verified"] is False
    altered_pin = altered_assurance["provenance_pins"][0]
    assert altered_pin["status"] == "declared_unverified"
    assert altered_pin["reason"] == "named artifact is not byte-verified"
    assert altered_assurance["scientific_validity"] == "not_evaluated"

    altered_review = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert altered_review["integrity"]["passed"] is False
    assert altered_review["source_values"]["passed"] is False
    assert altered_review["claim_review"]["outstanding"] == 1
    assert altered_review["claim_review"]["total_claims"] == 1
    assert altered_review["scientific_validity"] == "not_evaluated"
    [review_claim] = altered_review["claims"]
    assert review_claim["id"] == "claim-synthetic-score"
    assert review_claim["review_required"] is True
    assert review_claim["reasons"] == ["integrity_claim_at_risk"]
    review_gate = run_cli(
        main, ["claim-review", str(experiment), "--gate"], capsys, expected=1
    )
    assert "needs human text review" in review_gate
    assert "Scientific validity: not evaluated" in review_gate
    assert "claim-synthetic-score" in review_gate

    # Restoring the synthetic bytes clears the integrity failure; the
    # deliberately mismatched pin stays visible as a declaration mismatch.
    metrics_path.write_bytes(original_bytes)
    run_cli(main, ["validate", str(experiment), "--strict"], capsys, expected=0)
    restored_assurance = json_out(
        run_cli(main, ["assurance", str(experiment), "--json"], capsys, expected=0)
    )
    assert restored_assurance["integrity"]["passed"] is True
    assert restored_assurance["summary"]["artifacts_byte_verified"] == 1
    assert restored_assurance["summary"]["results_value_verified"] == 1
    assert restored_assurance["summary"]["provenance_pins_mismatch"] == 1
    assert restored_assurance["scientific_validity"] == "not_evaluated"
    restored_pin = restored_assurance["provenance_pins"][0]
    assert restored_pin["status"] == "declared_mismatch"
    assert restored_pin["mismatch"] is True
    restored_review = json_out(
        run_cli(main, ["claim-review", str(experiment), "--json"], capsys, expected=0)
    )
    assert restored_review["integrity"]["passed"] is True
    assert restored_review["source_values"]["passed"] is True
    assert restored_review["claim_review"]["outstanding"] == 0
    assert restored_review["scientific_validity"] == "not_evaluated"
