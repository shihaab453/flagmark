"""The public Celeste-RL fixture generator and its newcomer authoring flow."""

from __future__ import annotations

import hashlib
import importlib.util
import json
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
