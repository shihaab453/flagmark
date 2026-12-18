#!/usr/bin/env python3
"""Create a self-contained public Celeste-RL fixture for the FlagMark tutorial.

The generator reads only five public aggregate/report files from a Celeste-RL
checkout at the pinned public commit, verifies their SHA-256 digests, copies
them under ``OUT/experiment`` and writes one ``OUT/batch.json`` file for
``flagmark experiment author-batch``. It never creates or edits anything in the
Celeste-RL checkout, does not copy game assets or private files, and does not
train, load models, deserialise checkpoints or run the game.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

PINNED_COMMIT = "750a166dff1cc4fd796c3e328dd26dd77d2e76eb"

PPO_PATH = "docs/results/mixed-self-distillation-ppo.json"
CLONE_PATH = "docs/results/mixed-self-distillation-clone.json"
TIEBREAK_PATH = "docs/results/ppo-anchor-tiebreak.json"
TECH_REPORT_PATH = "docs/technical-report.md"
RETENTION_PATH = "docs/room1-retention-pilot.md"

PINNED_FILES = {
    PPO_PATH: "6375fe199f1c7206f5aefcdc8f46b41fa05db2d707d815f12d4b90de09f6f552",
    CLONE_PATH: "5ed82271f9f115f55bc39efd20303a684044f751ab14f6a6a5a768af0c6d122c",
    TIEBREAK_PATH: "f905dc89b8807d6ffb138d50a1527f28a2a8b444a25fecb5d431ff13356e8636",
    TECH_REPORT_PATH: "69c0d89b6786fb4b39ae997cb4521c424042c3f7c27886db854fae9ae037ac97",
    RETENTION_PATH: "6b809f19ee4e628f4278824731a3adfb81986d012d33f93cfbc50b33c94fc84e",
}

PPO_ID = "docs-results-mixed-self-distillation-ppo.json"
CLONE_ID = "docs-results-mixed-self-distillation-clone.json"
TIEBREAK_ID = "docs-results-ppo-anchor-tiebreak.json"
TECH_REPORT_ID = "docs-technical-report.md"
RETENTION_ID = "docs-room1-retention-pilot.md"

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


class FixtureError(ValueError):
    """The fixture cannot be created safely from the requested source."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _value(document: dict[str, Any], parts: tuple[str, ...], label: str) -> Any:
    current: Any = document
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise FixtureError(f"public Celeste-RL JSON is missing {label} field {'/'.join(parts)}")
    return current


def _pin(name: str, value: Any, label: str, artifact_id: str | None = None, notes: str = "") -> dict[str, Any]:
    if not isinstance(value, str) or _HEX64.fullmatch(value) is None:
        raise FixtureError(f"public Celeste-RL JSON field {label} is not a 64-hex sha256")
    pin: dict[str, Any] = {"name": name, "sha256": value.lower()}
    if artifact_id is not None:
        pin["artifact_id"] = artifact_id
    if notes:
        pin["notes"] = notes
    return pin


def build_batch(documents: dict[str, bytes]) -> dict[str, Any]:
    """Build the tutorial batch from the five verified public files."""
    try:
        ppo = json.loads(documents[PPO_PATH].decode("utf-8"))
        clone = json.loads(documents[CLONE_PATH].decode("utf-8"))
        tiebreak = json.loads(documents[TIEBREAK_PATH].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError(f"cannot parse one of the public Celeste-RL JSON files: {exc}") from None
    if not all(isinstance(doc, dict) for doc in (ppo, clone, tiebreak)):
        raise FixtureError("public Celeste-RL aggregate files must contain JSON objects")

    ppo_commit = _value(ppo, ("evaluation_commit",), "ppo")
    tiebreak_campaign = tiebreak.get("training_campaign_start_commit")
    lineage_runs = []
    for ident in ("SD-k0", "SD-k1", "SD-k2", "SD-k3"):
        seed = _value(ppo, ("runs", ident, "donor_seed"), "ppo")
        lineage_runs.append({
            "id": ident,
            "name": f"Mixed self-distillation lineage {ident} (donor seed {seed})",
            "params": {"donor_seed": seed},
            "metadata": {
                "celeste_rl_source": PPO_PATH,
                "evaluation_commit": ppo_commit,
            },
        })

    ppo_pins = [
        _pin(
            "analysis_code",
            _value(ppo, ("analysis_code_sha256",), "ppo"),
            "ppo.analysis_code_sha256",
            notes="declared in the public aggregate JSON; analyzer source is not copied into this fixture",
        ),
        _pin(
            "evaluation_plan",
            _value(ppo, ("evaluation_plan_sha256",), "ppo"),
            "ppo.evaluation_plan_sha256",
            notes="declared in the public aggregate JSON; plan file is not copied into this fixture",
        ),
        _pin(
            "clone_analysis",
            _value(ppo, ("clone_analysis_sha256",), "ppo"),
            "ppo.clone_analysis_sha256",
            artifact_id=CLONE_ID,
            notes="declared in the PPO JSON and matches the copied clone aggregate JSON bytes",
        ),
    ]
    clone_pins = [
        _pin(
            "analysis_code",
            _value(clone, ("analysis_code_sha256",), "clone"),
            "clone.analysis_code_sha256",
            notes="declared in the public aggregate JSON; analyzer source is not copied into this fixture",
        ),
        _pin(
            "evaluation_plan",
            _value(clone, ("evaluation_plan_sha256",), "clone"),
            "clone.evaluation_plan_sha256",
            notes="declared in the public aggregate JSON; plan file is not copied into this fixture",
        ),
    ]
    tiebreak_pins = [
        _pin(
            "analysis_code",
            _value(tiebreak, ("analysis_code_sha256",), "tiebreak"),
            "tiebreak.analysis_code_sha256",
            notes="declared in the public aggregate JSON; analyzer source is not copied into this fixture",
        ),
        _pin(
            "declaration",
            _value(tiebreak, ("declaration_sha256",), "tiebreak"),
            "tiebreak.declaration_sha256",
            notes="declared in the public aggregate JSON; declaration file is not copied into this fixture",
        ),
        _pin(
            "pilot_result",
            _value(tiebreak, ("pilot_result_sha256",), "tiebreak"),
            "tiebreak.pilot_result_sha256",
            notes="declared in the public aggregate JSON; pilot result file is not copied into this fixture",
        ),
        _pin(
            "evaluation_plan",
            _value(tiebreak, ("evaluation_plan_sha256",), "tiebreak"),
            "tiebreak.evaluation_plan_sha256",
            notes="declared in the public aggregate JSON; plan file is not copied into this fixture",
        ),
    ]

    runs = lineage_runs + [
        {
            "id": "clone-summary",
            "name": "Mixed self-distillation copy-stage summary (four lineages)",
            "role": "analysis-summary",
            "analysis_summary": {
                "source_artifacts": [CLONE_ID],
                "contributing_runs": ["SD-k0", "SD-k1", "SD-k2", "SD-k3"],
                "notes": "Aggregate summary read from the copied public JSON; raw training logs and checkpoints are not part of this fixture.",
            },
            "provenance_pins": clone_pins,
            "metadata": {"celeste_rl_source": CLONE_PATH},
        },
        {
            "id": "ppo-control-summary",
            "name": "Standard PPO control recipe summary (four lineages)",
            "role": "analysis-summary",
            "analysis_summary": {
                "source_artifacts": [PPO_ID],
                "contributing_runs": ["SD-k0", "SD-k1", "SD-k2", "SD-k3"],
                "notes": "Aggregate summary read from the copied public JSON; raw training logs and checkpoints are not part of this fixture.",
            },
            "provenance_pins": ppo_pins,
            "metadata": {"celeste_rl_source": PPO_PATH},
        },
        {
            "id": "tiebreak-decision",
            "name": "PPO anchor tie-break decision (E0 vs A1)",
            "role": "analysis-summary",
            "analysis_summary": {
                "source_artifacts": [TIEBREAK_ID],
                "contributing_runs": [],
                "notes": "Decision summary read from the copied public JSON; the raw arm runs and checkpoints are not part of this fixture.",
            },
            "provenance_pins": tiebreak_pins,
            "metadata": {
                "celeste_rl_source": TIEBREAK_PATH,
                **(
                    {"training_campaign_start_commit": tiebreak_campaign}
                    if isinstance(tiebreak_campaign, str) and tiebreak_campaign
                    else {}
                ),
            },
        },
    ]

    artifacts = [
        {"id": CLONE_ID, "path": CLONE_PATH},
        {"id": PPO_ID, "path": PPO_PATH},
        {"id": TIEBREAK_ID, "path": TIEBREAK_PATH},
        {"id": TECH_REPORT_ID, "path": TECH_REPORT_PATH},
        {"id": RETENTION_ID, "path": RETENTION_PATH},
    ]

    def result(ident: str, run_id: str, name: str, value: Any, artifact_id: str, locator: str) -> dict[str, Any]:
        return {
            "id": ident,
            "run_id": run_id,
            "name": name,
            "value": value,
            "artifact_id": artifact_id,
            "locator": locator,
        }

    results: list[dict[str, Any]] = []
    for ident in ("SD-k0", "SD-k1", "SD-k2", "SD-k3"):
        results.append(result(
            f"control-ppo-loss-{ident[-2:]}",
            ident,
            "drop_one_unit",
            _value(ppo, ("runs", ident, "drop_one_unit"), "ppo"),
            PPO_ID,
            f"/runs/{ident}/drop_one_unit",
        ))
    results.append(result(
        "control-ppo-loss-median",
        "ppo-control-summary",
        "median_drop",
        _value(ppo, ("decision", "median_drop"), "ppo"),
        PPO_ID,
        "/decision/median_drop",
    ))
    for ident in ("SD-k0", "SD-k1", "SD-k2", "SD-k3"):
        results.append(result(
            f"clone-retained-share-{ident[-2:]}",
            ident,
            "retained_share",
            _value(clone, ("clones", ident, "room1", "retained_share"), "clone"),
            CLONE_ID,
            f"/clones/{ident}/room1/retained_share",
        ))
    results.append(result(
        "clone-retained-share-median",
        "clone-summary",
        "median_sd_retained_share",
        _value(clone, ("decision", "median_sd_retained_share"), "clone"),
        CLONE_ID,
        "/decision/median_sd_retained_share",
    ))
    tiebreak_results = [
        ("tiebreak-e0-median", "median_drop_e0", "/decision/median_drop/E0"),
        ("tiebreak-a1-median", "median_drop_a1", "/decision/median_drop/A1"),
        ("tiebreak-median-gap", "median_gap", "/decision/median_gap_e0_minus_a1"),
        ("tiebreak-count-gap", "count_gap", "/decision/count_gap"),
        ("tiebreak-e0-runs-above-025", "e0_runs_above_0.25", "/decision/e0_runs_above_0.25"),
        ("tiebreak-a1-runs-above-025", "a1_runs_above_0.25", "/decision/a1_runs_above_0.25"),
        ("tiebreak-carry-forward", "carry_forward", "/decision/carry_forward"),
    ]
    for ident, name, pointer in tiebreak_results:
        results.append(result(
            ident,
            "tiebreak-decision",
            name,
            _value(tiebreak, ("decision", *pointer.split("/")[2:]), "tiebreak"),
            TIEBREAK_ID,
            pointer,
        ))

    evidence = [
        {
            "id": "claim-control-ppo-loss",
            "claim": "The standard PPO control recipe recorded Room 1 PPO-stage losses of 0.9063, 0.586, 0.8887 and 0.8531 across its four lineages (median 0.8709), in units of donor margin over the clone reference-family mean.",
            "supports": [
                "control-ppo-loss-k0",
                "control-ppo-loss-k1",
                "control-ppo-loss-k2",
                "control-ppo-loss-k3",
                "control-ppo-loss-median",
            ],
            "contradicts": [],
            "source": f"{PPO_PATH}; {TECH_REPORT_PATH}; {RETENTION_PATH}",
        },
        {
            "id": "claim-mixed-copy-retention",
            "claim": "The mixed self-distillation copy stage recorded per-lineage Room 1 retained shares of 0.8078, 0.7726, 0.7819 and 0.7232, with a median retained share of 0.7772.",
            "supports": [
                "clone-retained-share-k0",
                "clone-retained-share-k1",
                "clone-retained-share-k2",
                "clone-retained-share-k3",
                "clone-retained-share-median",
            ],
            "contradicts": [],
            "source": f"{CLONE_PATH}; {TECH_REPORT_PATH}; {RETENTION_PATH}",
        },
        {
            "id": "claim-tiebreak-carried-a1",
            "claim": "The predeclared PPO anchor tie-break carried A1 forward: E0 recorded a median drop of 0.1771 against A1's 0.0617 (gap 0.1154), and E0 had 3 runs above 0.25 against A1's 0.",
            "supports": [
                "tiebreak-e0-median",
                "tiebreak-a1-median",
                "tiebreak-median-gap",
                "tiebreak-count-gap",
                "tiebreak-e0-runs-above-025",
                "tiebreak-a1-runs-above-025",
                "tiebreak-carry-forward",
            ],
            "contradicts": [],
            "source": f"{TIEBREAK_PATH}; {RETENTION_PATH}",
        },
    ]

    return {
        "format": "runevidence-author-batch-v1",
        "runs": sorted(runs, key=lambda item: item["id"]),
        "artifacts": sorted(artifacts, key=lambda item: item["id"]),
        "results": sorted(results, key=lambda item: item["id"]),
        "evidence": sorted(evidence, key=lambda item: item["id"]),
        "relationships": [],
    }


def verify_git_commit(source: Path, expected_commit: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    if completed.returncode != 0:
        raise FixtureError(
            f"cannot read git HEAD from {source}: {completed.stderr.strip() or 'git failed'}"
        )
    commit = completed.stdout.strip()
    if commit != expected_commit:
        raise FixtureError(
            f"Celeste-RL checkout is at {commit}, expected the pinned commit {expected_commit}"
        )
    return commit


def write_fixture(
    source: Path,
    out: Path,
    *,
    expected_commit: str | None = PINNED_COMMIT,
    expected_hashes: dict[str, str] = PINNED_FILES,
) -> Path:
    source = source.resolve()
    if not source.is_dir():
        raise FixtureError(f"Celeste-RL checkout not found: {source}")
    if expected_commit is not None:
        verify_git_commit(source, expected_commit)
    if os.path.lexists(out):
        raise FixtureError(f"output path already exists: {out}")
    resolved_out = out.resolve()
    if resolved_out == source or source in resolved_out.parents:
        raise FixtureError(
            f"output path must be outside the Celeste-RL checkout: {resolved_out}"
        )
    out = resolved_out

    documents: dict[str, bytes] = {}
    for relative, expected in expected_hashes.items():
        rel_path = Path(relative)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise FixtureError(f"refusing unsafe public file path {relative!r}")
        try:
            resolved = (source / rel_path).resolve(strict=True)
            resolved.relative_to(source)
        except (OSError, ValueError):
            raise FixtureError(f"public file is missing or escapes the source checkout: {relative}") from None
        if not resolved.is_file():
            raise FixtureError(f"public file is not a regular file: {relative}")
        try:
            data = resolved.read_bytes()
        except OSError as exc:
            raise FixtureError(f"cannot read {relative}: {exc}") from None
        actual = _sha256(data)
        if actual != expected.lower():
            raise FixtureError(
                f"{relative} sha256 is {actual}, expected {expected.lower()} for the pinned public file"
            )
        documents[relative] = data

    batch = build_batch(documents)
    experiment = out / "experiment"
    try:
        out.mkdir(parents=True, exist_ok=False)
        for relative, data in documents.items():
            target = experiment / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (out / "batch.json").write_text(
            json.dumps(batch, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except FileExistsError:
        raise FixtureError(f"output path already exists: {out}") from None
    except OSError as exc:
        raise FixtureError(f"cannot write fixture under {out}: {exc}") from None
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Copy five pinned public Celeste-RL aggregate/report files into a new "
            "experiment folder and write one FlagMark author-batch JSON file."
        )
    )
    parser.add_argument("--source", type=Path, required=True, help="read-only Celeste-RL git checkout at the pinned commit")
    parser.add_argument("--out", type=Path, required=True, help="new output directory to create")
    args = parser.parse_args(argv)
    try:
        out = write_fixture(args.source, args.out)
    except FixtureError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    experiment = out / "experiment"
    print(f"Copied {len(PINNED_FILES)} public Celeste-RL files at commit {PINNED_COMMIT} into {experiment}")
    print(f"Wrote {out / 'batch.json'}")
    print("Next:")
    print(f'  flagmark experiment init "{experiment}" --id celeste-rl-case-study --name "Celeste-RL FlagMark case study"')
    print(f'  flagmark experiment author-batch "{experiment}" --file "{out / "batch.json"}"')
    print(f'  flagmark experiment validate "{experiment}" --strict')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
