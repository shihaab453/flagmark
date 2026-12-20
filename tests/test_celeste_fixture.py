"""The public Celeste-RL fixture generator and its newcomer authoring flow."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from runevidence.cli import main

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "make_celeste_fixture.py"


def load_generator():
    spec = importlib.util.spec_from_file_location("make_celeste_fixture_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic_documents() -> dict[str, bytes]:
    clone = {
        "analysis_code_sha256": "d" * 64,
        "evaluation_plan_sha256": "e" * 64,
        "clones": {
            "SD-k0": {"room1": {"retained_share": 0.8078}},
            "SD-k1": {"room1": {"retained_share": 0.7726}},
            "SD-k2": {"room1": {"retained_share": 0.7819}},
            "SD-k3": {"room1": {"retained_share": 0.7232}},
        },
        "decision": {"median_sd_retained_share": 0.7772},
    }
    clone_bytes = (json.dumps(clone, indent=2) + "\n").encode("utf-8")
    ppo = {
        "analysis_code_sha256": "a" * 64,
        "evaluation_plan_sha256": "b" * 64,
        "clone_analysis_sha256": hashlib.sha256(clone_bytes).hexdigest(),
        "evaluation_commit": "c" * 40,
        "runs": {
            "SD-k0": {"donor_seed": 3, "drop_one_unit": 0.9063},
            "SD-k1": {"donor_seed": 4, "drop_one_unit": 0.586},
            "SD-k2": {"donor_seed": 5, "drop_one_unit": 0.8887},
            "SD-k3": {"donor_seed": 6, "drop_one_unit": 0.8531},
        },
        "decision": {"median_drop": 0.8709},
    }
    tiebreak = {
        "analysis_code_sha256": "f" * 64,
        "declaration_sha256": "1" * 64,
        "pilot_result_sha256": "2" * 64,
        "evaluation_plan_sha256": "3" * 64,
        "training_campaign_start_commit": "4" * 40,
        "decision": {
            "median_drop": {"E0": 0.1771, "A1": 0.0617},
            "median_gap_e0_minus_a1": 0.1154,
            "count_gap": 3,
            "e0_runs_above_0.25": 3,
            "a1_runs_above_0.25": 0,
            "carry_forward": "A1",
        },
    }
    return {
        "docs/results/mixed-self-distillation-ppo.json": (json.dumps(ppo, indent=2) + "\n").encode("utf-8"),
        "docs/results/mixed-self-distillation-clone.json": clone_bytes,
        "docs/results/ppo-anchor-tiebreak.json": (json.dumps(tiebreak, indent=2) + "\n").encode("utf-8"),
        "docs/technical-report.md": b"# Synthetic public report for fixture test\n",
        "docs/room1-retention-pilot.md": b"# Synthetic retention report for fixture test\n",
    }


def write_source(root: Path, documents: dict[str, bytes]) -> None:
    for relative, data in documents.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_celeste_fixture_flow_is_clean_and_honest(tmp_path: Path, capsys):
    generator = load_generator()
    documents = synthetic_documents()
    hashes = {rel: hashlib.sha256(data).hexdigest() for rel, data in documents.items()}
    source = tmp_path / "celeste-rl"
    source.mkdir()
    write_source(source, documents)
    out = tmp_path / "fixture"
    generator.write_fixture(source, out, expected_commit=None, expected_hashes=hashes)
    assert (out / "experiment" / "docs" / "results" / "mixed-self-distillation-ppo.json").read_bytes() == documents[
        "docs/results/mixed-self-distillation-ppo.json"
    ]
    batch = json.loads((out / "batch.json").read_text(encoding="utf-8"))
    assert batch["format"] == "runevidence-author-batch-v1"
    assert len(batch["runs"]) == 7
    assert len(batch["results"]) == 17
    assert len(batch["evidence"]) == 3

    experiment = out / "experiment"
    assert main(["init", str(experiment), "--id", "celeste-rl-case-study", "--name", "Celeste-RL FlagMark case study"]) == 0
    capsys.readouterr()
    assert main(["author-batch", str(experiment), "--file", str(out / "batch.json"), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["changed"] == {
        "runs": 7, "artifacts": 0, "results": 17, "evidence": 3, "relationships": 0
    }
    assert result["unchanged"]["artifacts"] == 5
    assert main(["validate", str(experiment), "--strict"]) == 0
    capsys.readouterr()
    assert main(["claim-review", str(experiment), "--json"]) == 0
    review = json.loads(capsys.readouterr().out)
    assert review["claim_review"]["outstanding"] == 0
    assert review["claim_review"]["total_claims"] == 3
    assert review["source_values"]["passed"] is True
    assert review["scientific_validity"] == "not_evaluated"
    assert main(["assurance", str(experiment), "--json"]) == 0
    assurance = json.loads(capsys.readouterr().out)
    assert assurance["summary"]["artifacts_byte_verified"] == 5
    assert assurance["summary"]["results_value_verified"] == 17
    assert assurance["summary"]["analysis_summaries"] == 3
    assert assurance["summary"]["provenance_pins_total"] == 9
    assert assurance["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert assurance["summary"]["provenance_pins_declared_unverified"] == 8
    pins = {pin["name"]: pin for pin in assurance["provenance_pins"]}
    assert pins["clone_analysis"]["status"] == "verified_present_bytes"
    assert pins["analysis_code"]["status"] == "declared_unverified"
    assert assurance["scientific_validity"] == "not_evaluated"


def test_celeste_provenance_pin_resolution_outcomes(tmp_path: Path, capsys):
    generator = load_generator()
    plan_bytes = b'{"campaign": "ppo", "plan": "synthetic local evaluation plan"}\n'
    plan_sha = hashlib.sha256(plan_bytes).hexdigest()
    documents = synthetic_documents()
    ppo_path = "docs/results/mixed-self-distillation-ppo.json"
    ppo = json.loads(documents[ppo_path].decode("utf-8"))
    ppo["evaluation_plan_sha256"] = plan_sha
    documents[ppo_path] = (json.dumps(ppo, indent=2) + "\n").encode("utf-8")

    source = tmp_path / "celeste-rl"
    source.mkdir()
    write_source(source, documents)
    plan_source = source / "config" / "campaign-mixed-self-distillation-ppo-eval.json"
    plan_source.parent.mkdir(parents=True)
    plan_source.write_bytes(plan_bytes)
    hashes = {rel: hashlib.sha256(data).hexdigest() for rel, data in documents.items()}
    out = tmp_path / "fixture"
    generator.write_fixture(source, out, expected_commit=None, expected_hashes=hashes)
    experiment = out / "experiment"
    assert main(["init", str(experiment), "--id", "celeste-rl-case-study", "--name", "Celeste-RL FlagMark case study"]) == 0
    capsys.readouterr()
    assert main(["author-batch", str(experiment), "--file", str(out / "batch.json"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    original_manifest = (experiment / "runevidence.json").read_bytes()
    original_hashes = {
        relative: hashlib.sha256((experiment / relative).read_bytes()).hexdigest()
        for relative in documents
    }

    def read_assurance(root: Path) -> dict:
        capsys.readouterr()
        assert main(["assurance", str(root), "--json"]) == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        return json.loads(captured.out)

    def evaluation_plan_pin(report: dict) -> dict:
        return next(
            pin for pin in report["provenance_pins"]
            if pin["run_id"] == "ppo-control-summary" and pin["name"] == "evaluation_plan"
        )

    def run_ok(argv: list[str]) -> None:
        capsys.readouterr()
        code = main(argv)
        captured = capsys.readouterr()
        assert code == 0, captured.out + captured.err

    def add_plan_artifact(root: Path, experiment_root: Path, data: bytes) -> None:
        upstream = experiment_root / "upstream"
        upstream.mkdir()
        (upstream / "campaign-mixed-self-distillation-ppo-eval.json").write_bytes(data)
        batch = {
            "format": "runevidence-author-batch-v1",
            "artifacts": [{
                "id": "ppo-evaluation-plan",
                "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
                "kind": "config",
            }],
        }
        (root / "add-plan-artifact.json").write_text(
            json.dumps(batch, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        capsys.readouterr()
        assert main([
            "author-batch", str(experiment_root),
            "--file", str(root / "add-plan-artifact.json"), "--json",
        ]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is True
        assert payload["changed"]["artifacts"] == 1

    def bind_pin(root: Path, experiment_root: Path) -> tuple[dict, dict]:
        manifest = json.loads(
            (experiment_root / "runevidence.json").read_text(encoding="utf-8")
        )
        run = next(item for item in manifest["runs"] if item["id"] == "ppo-control-summary")
        metadata_before = json.loads(json.dumps(run["metadata"]))
        metadata = run["metadata"]
        pin = next(
            item for item in metadata["provenance_pins"]
            if item["name"] == "evaluation_plan"
        )
        assert pin["sha256"] == plan_sha
        pin["artifact_id"] = "ppo-evaluation-plan"
        (root / "bind-pin.json").write_text(
            json.dumps({"id": "ppo-control-summary", "metadata": metadata}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return manifest, metadata_before

    # Source absent: a declaration only, no recorded artifact or artifact_id.
    baseline = read_assurance(experiment)
    pin = evaluation_plan_pin(baseline)
    assert pin["declared_sha256"] == plan_sha
    assert pin["artifact_id"] is None
    assert pin["status"] == "declared_unverified"
    assert pin["assurance_level"] == "declared_unverified_provenance_pin"
    assert pin["reason"] == "no present artifact_id names the pinned source"
    assert "recorded_artifact_sha256" not in pin
    assert baseline["summary"]["artifacts_byte_verified"] == 5
    assert baseline["summary"]["provenance_pins_total"] == 9
    assert baseline["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert baseline["summary"]["provenance_pins_declared_unverified"] == 8
    assert baseline["summary"]["provenance_pins_mismatch"] == 0
    assert baseline["scientific_validity"] == "not_evaluated"
    run_ok(["validate", str(experiment), "--strict"])

    # Matching bytes: presence and artifact recording are not verification until the pin is bound.
    match_root = tmp_path / "pin-match"
    shutil.copytree(out, match_root)
    match_experiment = match_root / "experiment"
    add_plan_artifact(match_root, match_experiment, plan_bytes)
    unbound = read_assurance(match_experiment)
    unbound_pin = evaluation_plan_pin(unbound)
    assert unbound_pin["status"] == "declared_unverified"
    assert unbound_pin["artifact_id"] is None
    assert unbound["summary"]["artifacts_byte_verified"] == 6
    assert unbound["summary"]["provenance_pins_verified_present_bytes"] == 1

    manifest_before, metadata_before = bind_pin(match_root, match_experiment)
    run_ok([
        "run", str(match_experiment), "--edit",
        "--file", str(match_root / "bind-pin.json"),
    ])
    updated_manifest = json.loads(
        (match_experiment / "runevidence.json").read_text(encoding="utf-8")
    )
    assert updated_manifest["schema_version"] == manifest_before["schema_version"]
    updated_run = next(
        item for item in updated_manifest["runs"] if item["id"] == "ppo-control-summary"
    )
    assert updated_run["metadata"]["role"] == metadata_before["role"]
    assert updated_run["metadata"]["analysis_summary"] == metadata_before["analysis_summary"]
    assert updated_run["metadata"]["celeste_rl_source"] == metadata_before["celeste_rl_source"]
    for old_pin, new_pin in zip(
        metadata_before["provenance_pins"], updated_run["metadata"]["provenance_pins"]
    ):
        if old_pin["name"] == "evaluation_plan":
            assert new_pin == {**old_pin, "artifact_id": "ppo-evaluation-plan"}
        else:
            assert new_pin == old_pin
    run_ok(["validate", str(match_experiment), "--strict"])
    matched = read_assurance(match_experiment)
    matched_pin = evaluation_plan_pin(matched)
    assert matched_pin["status"] == "verified_present_bytes"
    assert matched_pin["artifact_id"] == "ppo-evaluation-plan"
    assert matched_pin["declared_sha256"] == matched_pin["recorded_artifact_sha256"] == plan_sha
    assert matched_pin["assurance_level"] == "recorded_and_byte_verified_present_artifact"
    assert matched_pin["reason"] is None
    assert matched["summary"]["artifacts_byte_verified"] == 6
    assert matched["summary"]["provenance_pins_verified_present_bytes"] == 2
    assert matched["summary"]["provenance_pins_declared_unverified"] == 7
    assert matched["summary"]["provenance_pins_mismatch"] == 0
    assert matched["scientific_validity"] == "not_evaluated"

    # Mismatch: the artifact is present and byte-verified, but the pin remains unverified.
    mismatch_root = tmp_path / "pin-mismatch"
    shutil.copytree(out, mismatch_root)
    mismatch_experiment = mismatch_root / "experiment"
    mismatched_bytes = plan_bytes + b"\n"
    add_plan_artifact(mismatch_root, mismatch_experiment, mismatched_bytes)
    bind_pin(mismatch_root, mismatch_experiment)
    run_ok([
        "run", str(mismatch_experiment), "--edit",
        "--file", str(mismatch_root / "bind-pin.json"),
    ])
    run_ok(["validate", str(mismatch_experiment), "--strict"])
    mismatch = read_assurance(mismatch_experiment)
    mismatch_pin = evaluation_plan_pin(mismatch)
    assert mismatch_pin["status"] == "declared_mismatch"
    assert mismatch_pin["artifact_id"] == "ppo-evaluation-plan"
    assert mismatch_pin["declared_sha256"] == plan_sha
    assert mismatch_pin["recorded_artifact_sha256"] == hashlib.sha256(mismatched_bytes).hexdigest()
    assert mismatch_pin["recorded_artifact_sha256"] != plan_sha
    assert mismatch_pin["assurance_level"] == "declared_unverified_provenance_pin"
    assert mismatch_pin["mismatch"] is True
    assert mismatch_pin["reason"] == "declared sha256 differs from the verified artifact sha256"
    assert mismatch["summary"]["artifacts_byte_verified"] == 6
    assert mismatch["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert mismatch["summary"]["provenance_pins_declared_unverified"] == 8
    assert mismatch["summary"]["provenance_pins_mismatch"] == 1
    assert mismatch["scientific_validity"] == "not_evaluated"

    # A caller-supplied digest is refused with exit 2 and writes nothing.
    refused_manifest = (mismatch_experiment / "runevidence.json").read_bytes()
    refused = {
        "format": "runevidence-author-batch-v1",
        "artifacts": [{
            "id": "ppo-evaluation-plan-copy",
            "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
            "sha256": plan_sha,
        }],
    }
    (mismatch_root / "refused-batch.json").write_text(
        json.dumps(refused, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    capsys.readouterr()
    assert main([
        "author-batch", str(mismatch_experiment),
        "--file", str(mismatch_root / "refused-batch.json"), "--json",
    ]) == 2
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["format"] == "runevidence-author-batch-v1"
    assert refusal["ok"] is False
    assert refusal["exit_code"] == 2
    assert "sha256" in refusal["error"]
    assert (mismatch_experiment / "runevidence.json").read_bytes() == refused_manifest

    # The clean fixture, its source files and the source plan copy stay unchanged.
    assert (experiment / "runevidence.json").read_bytes() == original_manifest
    for relative, digest in original_hashes.items():
        assert hashlib.sha256((experiment / relative).read_bytes()).hexdigest() == digest
    assert plan_source.read_bytes() == plan_bytes
    final_baseline = read_assurance(experiment)
    assert evaluation_plan_pin(final_baseline)["status"] == "declared_unverified"


def test_celeste_tutorial_documents_provenance_pin_resolution_contract():
    text = (ROOT / "docs" / "tutorial-celeste-rl.md").read_text(encoding="utf-8")
    heading = "## 5. Optional: resolve one declared provenance pin"
    assert heading in text
    section = text.split(heading, 1)[1].split("## 6. What the green result", 1)[0]
    for needle in (
        "never downloads a private or remote file",
        "never changes `/tmp/celeste-rl`",
        "never loads checkpoints or executes the plan",
        "**Declaration**",
        "**Presence**",
        "**Matched digest**",
        "**Scientific validity**: always `not_evaluated`",
        "flagmark experiment author-batch /tmp/flagmark-celeste-pin/experiment",
        "flagmark experiment run /tmp/flagmark-celeste-pin/experiment --edit",
        "flagmark experiment validate /tmp/flagmark-celeste-pin/experiment --strict",
        "flagmark experiment assurance /tmp/flagmark-celeste-pin/experiment --json",
        "flagmark experiment author-batch /tmp/flagmark-celeste-pin-mismatch/experiment",
        "flagmark experiment run /tmp/flagmark-celeste-pin-mismatch/experiment --edit",
        "flagmark experiment validate /tmp/flagmark-celeste-pin-mismatch/experiment --strict",
        "flagmark experiment assurance /tmp/flagmark-celeste-pin-mismatch/experiment --json",
        "`run --edit` replaces the whole top-level",
        "pin status: declared_unverified",
        "pin status: declared_mismatch",
        "pin status: verified_present_bytes",
        "no present artifact_id names the pinned source",
        "declared sha256 differs from the verified artifact sha256",
        "scientific_validity: not_evaluated",
        "Do not rewrite the declared pin's",
        "batch exit: 2",
        "sha256sum -c /tmp/flagmark-pin-source-before.sha256",
    ):
        assert needle in section, needle


def test_celeste_fixture_generator_refuses_tampered_source_and_existing_output(tmp_path: Path, capsys):
    generator = load_generator()
    documents = synthetic_documents()
    hashes = {rel: hashlib.sha256(data).hexdigest() for rel, data in documents.items()}
    source = tmp_path / "source"
    source.mkdir()
    write_source(source, documents)
    (source / "docs" / "technical-report.md").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(generator.FixtureError, match="sha256"):
        generator.write_fixture(source, tmp_path / "out", expected_commit=None, expected_hashes=hashes)
    assert not (tmp_path / "out").exists()
    # Restore bytes, then refuse a pre-existing output directory.
    (source / "docs" / "technical-report.md").write_bytes(documents["docs/technical-report.md"])
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(generator.FixtureError, match="already exists"):
        generator.write_fixture(source, existing, expected_commit=None, expected_hashes=hashes)
    inside = source / "generated"
    with pytest.raises(generator.FixtureError, match="outside the Celeste-RL checkout"):
        generator.write_fixture(source, inside, expected_commit=None, expected_hashes=hashes)
    assert not inside.exists()
    dangling = tmp_path / "dangling"
    target = tmp_path / "not-created"
    dangling.symlink_to(target)
    with pytest.raises(generator.FixtureError, match="already exists"):
        generator.write_fixture(source, dangling, expected_commit=None, expected_hashes=hashes)
    assert not target.exists()
    with pytest.raises(generator.FixtureError, match="cannot read git HEAD"):
        generator.write_fixture(
            source, tmp_path / "commit-check", expected_commit="0" * 40, expected_hashes=hashes
        )
    assert generator.main(["--source", str(source), "--out", str(tmp_path / "cli-out")]) == 2
    assert "cannot read git HEAD" in capsys.readouterr().err
