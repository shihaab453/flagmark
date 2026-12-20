"""Opt-in read-only assurance policy gate over existing assurance categories."""

from __future__ import annotations

import builtins
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence import cli, run_assurance, run_assurance_gate
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.manifest import dump_manifest
from runevidence.models import Manifest

REPO = Path(__file__).resolve().parents[1]
MLFLOW_EXAMPLE = REPO / "examples" / "mlflow-file-store"
ASSURANCE_ERROR_MESSAGE = "assurance-gate could not build the assurance report safely"


def write_manifest(
    root: Path,
    *,
    schema: str = "0.1",
    runs: list[dict] | None = None,
    artifacts: list[dict] | None = None,
    results: list[dict] | None = None,
    evidence: list[dict] | None = None,
    relationships: list[dict] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": schema,
        "project": {"id": "p", "name": "p"},
        "runs": runs or [],
        "artifacts": artifacts or [],
        "results": results or [],
        "evidence": evidence or [],
        "relationships": relationships or [],
    }
    path = root / "runevidence.json"
    path.write_text(
        dump_manifest(Manifest.model_validate(document)),
        encoding="utf-8",
        newline="\n",
    )
    return path


def write_file(root: Path, relative: str, data: bytes) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def artifact_doc(
    ident: str,
    relative: str,
    data: bytes,
    *,
    run_id: str | None = None,
    volatile: bool = False,
    digest: str | None = None,
) -> dict:
    document = {
        "id": ident,
        "path": relative,
        "sha256": digest if digest is not None else hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
    }
    if run_id is not None:
        document["run_id"] = run_id
    if volatile:
        document["volatile"] = True
    return document


def make_base(root: Path) -> Path:
    """Verified results/artifacts plus one verified and one declared-only pin."""
    root.mkdir(parents=True, exist_ok=True)
    one = b'{"acc": 0.9}\n'
    two = b'{"acc": 0.8}\n'
    pin_data = b"source bytes\n"
    one_sha = write_file(root, "metrics/one.json", one)
    two_sha = write_file(root, "metrics/two.json", two)
    pin_sha = write_file(root, "pin-source.txt", pin_data)
    write_manifest(
        root,
        runs=[
            {"id": "r1", "name": "one"},
            {"id": "r2", "name": "two"},
            {"id": "empty", "name": "empty"},
            {
                "id": "summary",
                "name": "Summary",
                "metadata": {
                    "role": "analysis-summary",
                    "provenance_pins": [
                        {"name": "pin-ok", "sha256": pin_sha, "artifact_id": "pinart"},
                        {"name": "pin-declared", "sha256": "b" * 64},
                    ],
                },
            },
        ],
        artifacts=[
            artifact_doc("a1", "metrics/one.json", one, run_id="r1", digest=one_sha),
            artifact_doc("a2", "metrics/two.json", two, run_id="r2", digest=two_sha),
            artifact_doc("pinart", "pin-source.txt", pin_data, run_id="summary", digest=pin_sha),
        ],
        results=[
            {
                "id": "res1", "run_id": "r1", "name": "acc", "value": 0.9,
                "artifact_id": "a1", "locator": "/acc",
            },
            {
                "id": "res2", "run_id": "r2", "name": "acc", "value": 0.8,
                "artifact_id": "a2", "locator": "/acc",
            },
        ],
        evidence=[
            {
                "id": "claim-main", "claim": "Values are recorded.",
                "supports": ["res1"], "contradicts": [],
            },
        ],
    )
    return root


def invoke(argv: list[str], capsys, *, run=main):
    capsys.readouterr()
    code = run(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def gate_json(root: Path, capsys, *extra: str) -> tuple[int, dict]:
    code, out, err = invoke(
        ["assurance-gate", str(root), "--json", *extra], capsys
    )
    assert err == ""
    return code, json.loads(out)


def test_celeste_fixture_policies_and_declared_pin_scope(tmp_path: Path, capsys):
    from test_celeste_fixture import load_generator, synthetic_documents, write_source

    documents = synthetic_documents()
    source = tmp_path / "celeste-rl"
    source.mkdir()
    write_source(source, documents)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in documents.items()}
    out = tmp_path / "fixture"
    load_generator().write_fixture(source, out, expected_commit=None, expected_hashes=hashes)
    experiment = out / "experiment"
    assert main(["init", str(experiment), "--id", "celeste", "--name", "Celeste"]) == 0
    capsys.readouterr()
    assert main(["author-batch", str(experiment), "--file", str(out / "batch.json")]) == 0
    capsys.readouterr()

    # The declared-only pins do not fail the other policies, and the default
    # commands stay informational.
    assert main(["validate", str(experiment), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(experiment)]) == 0
    capsys.readouterr()
    assert main(["claim-review", str(experiment), "--gate"]) == 0
    capsys.readouterr()

    for policy, count in (("verified-results", 17), ("verified-artifacts", 5)):
        code, data = gate_json(experiment, capsys, "--policy", policy)
        assert code == 0
        assert data["gate"]["passed"] is True
        assert data["gate"]["scope_counts"] == {policy: count}
        assert data["gate"]["failures"] == []

    code, pins = gate_json(experiment, capsys, "--policy", "verified-provenance-pins")
    assert code == 1
    assert pins["gate"]["failing_count"] == 8
    assert pins["gate"]["scope_counts"] == {"verified-provenance-pins": 9}
    assert all(
        row["status"] == "declared_unverified" and row["kind"] == "provenance_pin"
        for row in pins["gate"]["failures"]
    )
    assert not any(row["name"] == "clone_analysis" for row in pins["gate"]["failures"])

    code, claim = gate_json(
        experiment, capsys, "--policy", "verified-results",
        "--claim", "claim-mixed-copy-retention",
    )
    assert code == 0
    assert claim["gate"]["scope_counts"] == {"verified-results": 5}


def test_mlflow_locatorless_metrics_and_defaults_unchanged(tmp_path: Path, capsys):
    pytest.importorskip("runevidence_mlflow")
    experiment = tmp_path / "mlflow"
    shutil.copytree(MLFLOW_EXAMPLE, experiment)
    assert main(["init", "--adapter", "mlflow", str(experiment)]) == 0
    capsys.readouterr()
    assert main(["validate", str(experiment), "--strict"]) == 0
    capsys.readouterr()
    assert main(["claim-review", str(experiment), "--gate"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(experiment), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["results_value_verified"] == 0
    assert {row["status"] for row in report["results"]} == {"no_locator"}

    code, data = gate_json(experiment, capsys, "--policy", "verified-results")
    assert code == 1
    assert data["gate"]["scope_counts"] == {"verified-results": 4}
    assert data["gate"]["failing_count"] == 4
    assert {row["status"] for row in data["gate"]["failures"]} == {"no_locator"}
    assert data["assurance"]["summary"]["results_value_verified"] == 0

    code, artifacts = gate_json(experiment, capsys, "--policy", "verified-artifacts")
    assert code == 0
    assert artifacts["gate"]["scope_counts"]["verified-artifacts"] == 20

    code, pins = gate_json(experiment, capsys, "--policy", "verified-provenance-pins")
    assert code == 2
    assert pins["format"] == "runevidence-assurance-gate-error-v1"
    assert pins["error"]["code"] == "EMPTY_SCOPE"


@pytest.mark.parametrize(
    "policy,expected_status",
    [
        ("verified-results", "no_locator"),
        ("verified-results", "value_not_verified"),
        ("verified-results", "value_unverified"),
        ("verified-results", "source_not_verified"),
    ],
)
def test_result_statuses_fail_verified_results(
    tmp_path: Path, capsys, policy: str, expected_status: str,
):
    root = tmp_path / "exp"
    root.mkdir()
    good = b'{"x": 1}\n'
    other = b'{"x": 2}\n'
    good_sha = write_file(root, "good.json", good)
    write_file(root, "changed.json", b'{"x": 1}\n')
    write_file(root, "notes.txt", b"text\n")
    missing_sha = "0" * 64
    if expected_status == "no_locator":
        doc = {
            "id": "r", "run_id": "run", "name": "n", "value": 1,
            "artifact_id": "art",
        }
        artifacts = [artifact_doc("art", "good.json", good, run_id="run", digest=good_sha)]
    elif expected_status == "value_not_verified":
        doc = {
            "id": "r", "run_id": "run", "name": "n", "value": 2,
            "artifact_id": "art", "locator": "/x",
        }
        artifacts = [artifact_doc("art", "good.json", good, run_id="run", digest=good_sha)]
    elif expected_status == "value_unverified":
        doc = {
            "id": "r", "run_id": "run", "name": "n", "value": "text",
            "artifact_id": "txt", "locator": "/x",
        }
        artifacts = [
            artifact_doc(
                "txt", "notes.txt", b"text\n", run_id="run",
                digest=hashlib.sha256(b"text\n").hexdigest(),
            )
        ]
    else:
        doc = {
            "id": "r", "run_id": "run", "name": "n", "value": 1,
            "artifact_id": "missing", "locator": "/x",
        }
        artifacts = [artifact_doc("missing", "missing.json", other, run_id="run", digest=missing_sha)]
        (root / "missing.json").unlink(missing_ok=True)
    write_manifest(
        root,
        runs=[{"id": "run"}],
        artifacts=artifacts,
        results=[doc],
    )
    code, data = gate_json(root, capsys, "--policy", policy)
    assert code == 1
    row_failures = [
        row for row in data["gate"]["failures"] if row["kind"] == "result"
    ]
    assert len(row_failures) == 1
    assert row_failures[0]["status"] == expected_status
    assert row_failures[0]["id"] == "r"
    assert data["gate"]["scope_counts"] == {policy: 1}


def test_gate_reports_assurance_row_status_verbatim(tmp_path: Path, capsys, monkeypatch):
    root = make_base(tmp_path / "verbatim")
    real = run_assurance.assurance

    def synthetic(loaded, *, manifest_path):
        report = real(loaded, manifest_path=manifest_path)
        row = next(item for item in report["results"] if item["id"] == "res1")
        row.update({
            "status": "source_artifact_not_recorded",
            "value_verified": False,
            "reason": "artifact_id is not in the manifest",
        })
        return report

    monkeypatch.setattr(run_assurance, "assurance", synthetic)
    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--result", "res1",
    )
    assert code == 1
    row = data["gate"]["failures"][0]
    assert row["status"] == "source_artifact_not_recorded"
    assert row["reason"] == "artifact_id is not in the manifest"
    assert row["id"] == "res1"


def test_source_not_recorded_helper_status_rejected():
    assert not run_assurance_gate._policy_passes(
        "verified-results", {"status": "value_verified", "value_verified": False}
    )
    for status in (
        "no_locator", "value_not_verified", "value_unverified",
        "source_artifact_not_recorded", "source_not_verified",
    ):
        assert not run_assurance_gate._policy_passes(
            "verified-results", {"status": status, "value_verified": False}
        )
    assert run_assurance_gate._policy_passes(
        "verified-results", {"status": "value_verified", "value_verified": True}
    )


def test_artifact_directory_and_volatile_statuses(tmp_path: Path, capsys):
    volatile = tmp_path / "volatile"
    volatile.mkdir()
    write_file(volatile, "vol.log", b"volatile\n")
    write_manifest(
        volatile,
        artifacts=[
            {"id": "vol", "path": "vol.log", "volatile": True},
            {"id": "nodigest", "path": "vol.log"},
        ],
        runs=[{"id": "run"}],
    )
    code, data = gate_json(volatile, capsys, "--policy", "verified-artifacts")
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is True
    assert data["gate"]["scope_counts"] == {"verified-artifacts": 2}
    assert {row["status"] for row in data["gate"]["failures"]} == {"existence_only"}
    assert [row["id"] for row in data["gate"]["failures"]] == ["nodigest", "vol"]

    directory = tmp_path / "directory"
    (directory / "data").mkdir(parents=True)
    good_data = b'{"x": 1}\n'
    good_sha = write_file(directory, "good.json", good_data)
    write_manifest(
        directory,
        runs=[{"id": "r"}],
        artifacts=[
            {
                "id": "folder", "path": "data", "artifact_type": "directory",
                "digest_format": "runevidence-directory-v1",
            },
            artifact_doc("good", "good.json", good_data, run_id="r", digest=good_sha),
        ],
        results=[{
            "id": "res", "run_id": "r", "name": "x", "value": 1,
            "artifact_id": "good", "locator": "/x",
        }],
    )
    code, data = gate_json(directory, capsys, "--policy", "verified-artifacts")
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is False
    assert data["gate"]["failures"][0]["kind"] == "manifest"
    row = data["gate"]["failures"][1]
    assert (row["id"], row["status"]) == ("folder", "directory_not_checked")
    assert row["reason"] == "directory artifacts are not checked by this summary"

    # The directory's not-a-file integrity error also fails an unrelated
    # selected verified result, even though that row itself is verified.
    code, data = gate_json(
        directory, capsys, "--policy", "verified-results", "--result", "res",
    )
    assert code == 1
    assert data["gate"]["failures"] == [{
        "policy": None, "kind": "manifest", "id": None, "run_id": None,
        "index": None, "name": None, "status": "integrity_failed",
        "reason": "manifest integrity check reported errors",
    }]


def test_artifact_not_verified_fails_verified_artifacts(tmp_path: Path, capsys):
    root = tmp_path / "not-verified"
    root.mkdir()
    write_manifest(
        root,
        artifacts=[{
            "id": "missing", "path": "missing.json",
            "sha256": "0" * 64, "size_bytes": 1,
        }],
    )
    code, data = gate_json(root, capsys, "--policy", "verified-artifacts")
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is False
    assert [row["kind"] for row in data["gate"]["failures"]] == ["manifest", "artifact"]
    row = data["gate"]["failures"][1]
    assert (row["id"], row["status"]) == ("missing", "not_verified")
    assert row["reason"] == "artifact check reported errors"


def test_verified_provenance_pin_passes(tmp_path: Path, capsys):
    root = tmp_path / "verified-pin"
    root.mkdir()
    data = b"pin artifact\n"
    sha = write_file(root, "source.txt", data)
    write_manifest(
        root,
        runs=[{
            "id": "r",
            "metadata": {"provenance_pins": [
                {"name": "ok", "sha256": sha, "artifact_id": "source"},
            ]},
        }],
        artifacts=[artifact_doc("source", "source.txt", data, digest=sha)],
    )
    code, data = gate_json(root, capsys, "--policy", "verified-provenance-pins")
    assert code == 0
    assert data["gate"]["scope_counts"] == {"verified-provenance-pins": 1}
    assert data["gate"]["failures"] == []


def test_combined_failure_order_is_canonical_and_deterministic(tmp_path: Path, capsys):
    root = tmp_path / "combined"
    root.mkdir()
    write_file(root, "vol.log", b"volatile\n")
    write_manifest(
        root,
        runs=[
            {"id": "r"},
            {
                "id": "pins-run",
                "metadata": {"provenance_pins": [
                    {"name": "p2", "sha256": "2" * 64},
                    {"name": "p1", "sha256": "1" * 64},
                ]},
            },
        ],
        artifacts=[{"id": "vol", "path": "vol.log", "volatile": True, "run_id": "r"}],
        results=[
            {"id": "z-result", "run_id": "r", "name": "z", "value": 1},
            {"id": "a-result", "run_id": "r", "name": "a", "value": 2},
        ],
    )
    code, data = gate_json(
        root, capsys,
        "--policy", "verified-provenance-pins",
        "--policy", "verified-artifacts",
        "--policy", "verified-results",
    )
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is True
    assert data["gate"]["policies"] == [
        "verified-results", "verified-artifacts", "verified-provenance-pins",
    ]
    assert [row["kind"] for row in data["gate"]["failures"]] == [
        "result", "result", "artifact", "provenance_pin", "provenance_pin",
    ]
    assert [row["id"] for row in data["gate"]["failures"][:3]] == [
        "a-result", "z-result", "vol",
    ]
    assert [row["name"] for row in data["gate"]["failures"][3:]] == ["p2", "p1"]
    assert [row["policy"] for row in data["gate"]["failures"]] == [
        "verified-results", "verified-results", "verified-artifacts",
        "verified-provenance-pins", "verified-provenance-pins",
    ]


def test_error_codes_have_fixed_messages():
    expected = {
        "INVALID_POLICY": "unknown assurance-gate policy; choose: verified-results, verified-artifacts, verified-provenance-pins",
        "INVALID_SELECTION": "invalid assurance-gate selection; selectors must be non-empty",
        "CONFLICTING_SELECTION": "conflicting assurance-gate selection; use at most one selector kind and only selectors valid for every requested policy",
        "UNKNOWN_ID": "assurance-gate selection names an ID that is not recorded for that selector kind",
        "EMPTY_SCOPE": "assurance-gate selection matches zero recorded rows for a requested policy",
        "ASSURANCE_ERROR": "assurance-gate could not build the assurance report safely",
    }
    for code, message in expected.items():
        document = run_assurance_gate.error_document(code)
        assert document == {
            "format": "runevidence-assurance-gate-error-v1",
            "ok": False,
            "exit_code": 2,
            "error": {"code": code, "message": message},
        }
        assert run_assurance_gate.format_error(code) == f"ERROR ({code}): {message}"
    assert run_assurance_gate.error_document("unknown")["error"]["code"] == "ASSURANCE_ERROR"


def test_provenance_pin_statuses_and_non_list_shape(tmp_path: Path, capsys):
    root = tmp_path / "pins"
    root.mkdir()
    data = b"pin artifact\n"
    sha = write_file(root, "source.txt", data)
    good = hashlib.sha256(data).hexdigest()
    write_manifest(
        root,
        runs=[
            {
                "id": "pins-run",
                "metadata": {
                    "provenance_pins": [
                        {"name": "ok", "sha256": good, "artifact_id": "source"},
                        {"name": "declared", "sha256": "1" * 64},
                        {"name": "absent", "sha256": "2" * 64, "artifact_id": "ghost"},
                        {"name": "mismatch", "sha256": "0" * 64, "artifact_id": "source"},
                        {"name": "bad-sha", "sha256": "nope", "artifact_id": "source"},
                        "not-an-object",
                    ],
                },
            },
            {"id": "nonlist", "metadata": {"provenance_pins": {"nope": True}}},
        ],
        artifacts=[artifact_doc("source", "source.txt", data, digest=sha)],
    )
    code, data = gate_json(root, capsys, "--policy", "verified-provenance-pins")
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is True
    assert data["gate"]["scope_counts"] == {"verified-provenance-pins": 7}
    failures = data["gate"]["failures"]
    assert len(failures) == 6
    statuses = {row["name"]: row["status"] for row in failures if row["run_id"] == "pins-run"}
    assert statuses == {
        "declared": "declared_unverified",
        "absent": "declared_unverified",
        "mismatch": "declared_mismatch",
        "bad-sha": "invalid_declared_pin",
        None: "invalid_declared_pin",
    }
    nonlist = [row for row in failures if row["run_id"] == "nonlist"]
    assert len(nonlist) == 1
    assert (nonlist[0]["id"], nonlist[0]["index"], nonlist[0]["name"]) == (None, None, None)
    assert nonlist[0]["status"] == "invalid_declared_pin"
    assert nonlist[0]["reason"] == "metadata.provenance_pins is not a list"
    assert all(row["kind"] == "provenance_pin" for row in failures)
    # The verified row is not a failure.
    assert all(row["name"] != "ok" for row in failures)


def test_policy_pass_fail_and_combined_order_dedup(tmp_path: Path, capsys):
    root = make_base(tmp_path / "base")
    code, data = gate_json(
        root, capsys,
        "--policy", "verified-artifacts", "--policy", "verified-results",
        "--policy", "verified-results",
    )
    assert code == 0
    assert data["gate"]["policies"] == ["verified-results", "verified-artifacts"]
    assert list(data["gate"]["scope_counts"]) == ["verified-results", "verified-artifacts"]
    assert data["gate"]["scope_counts"] == {
        "verified-results": 2, "verified-artifacts": 3,
    }
    assert list(data.keys()) == [
        "format", "manifest", "gate", "assurance", "scientific_validity", "note",
    ]
    assert list(data["gate"].keys()) == [
        "passed", "exit_code", "policies", "selection", "scope_counts",
        "failing_count", "failures",
    ]
    assert data["format"] == "runevidence-assurance-gate-v1"
    assert data["assurance"]["format"] == "runevidence-assurance-v1"
    assert data["scientific_validity"] == "not_evaluated"
    json.dumps(data, ensure_ascii=True, allow_nan=False)
    loaded = cli.load_manifest(root)
    ambient = run_assurance.assurance(loaded, manifest_path=str(loaded.path))
    assert data["assurance"] == ambient

    code, data = gate_json(
        root, capsys,
        "--policy", "verified-provenance-pins", "--policy", "verified-results",
    )
    assert code == 1
    assert data["gate"]["policies"] == [
        "verified-results", "verified-provenance-pins",
    ]
    assert data["gate"]["failing_count"] == 1
    failure = data["gate"]["failures"][0]
    assert list(failure.keys()) == [
        "policy", "kind", "id", "run_id", "index", "name", "status", "reason",
    ]
    assert failure["policy"] == "verified-provenance-pins"
    assert (failure["id"], failure["index"], failure["name"]) == (None, 1, "pin-declared")
    assert failure["status"] == "declared_unverified"


def test_combined_empty_scope_fails_the_whole_invocation(tmp_path: Path, capsys):
    root = tmp_path / "no-pins"
    root.mkdir()
    data = b'{"x": 1}\n'
    sha = write_file(root, "metrics.json", data)
    write_manifest(
        root,
        runs=[{"id": "r"}],
        artifacts=[artifact_doc("a", "metrics.json", data, run_id="r", digest=sha)],
        results=[{
            "id": "res", "run_id": "r", "name": "x", "value": 1,
            "artifact_id": "a", "locator": "/x",
        }],
    )
    code, out, _ = invoke(
        [
            "assurance-gate", str(root), "--json",
            "--policy", "verified-results",
            "--policy", "verified-provenance-pins",
        ],
        capsys,
    )
    assert code == 2
    document = json.loads(out)
    assert document == {
        "format": "runevidence-assurance-gate-error-v1",
        "ok": False,
        "exit_code": 2,
        "error": {
            "code": "EMPTY_SCOPE",
            "message": "assurance-gate selection matches zero recorded rows for a requested policy",
        },
    }


def test_run_result_artifact_selection_and_emptiness(tmp_path: Path, capsys):
    root = make_base(tmp_path / "select")
    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--run", "r2", "--run", "r1", "--run", "r1",
    )
    assert code == 0
    assert data["gate"]["selection"] == {"mode": "run", "ids": ["r1", "r2"]}
    assert data["gate"]["scope_counts"] == {"verified-results": 2}

    code, data = gate_json(
        root, capsys, "--policy", "verified-artifacts", "--run", "summary",
    )
    assert code == 0
    assert data["gate"]["scope_counts"] == {"verified-artifacts": 1}

    code, data = gate_json(
        root, capsys, "--policy", "verified-provenance-pins", "--run", "summary",
    )
    assert code == 1
    assert data["gate"]["scope_counts"] == {"verified-provenance-pins": 2}

    # A selected run with no rows in the policy category fails closed.
    for policy in ("verified-results", "verified-artifacts", "verified-provenance-pins"):
        code, data = gate_json(root, capsys, "--policy", policy, "--run", "empty")
        assert code == 2
        assert data["error"]["code"] == "EMPTY_SCOPE"

    # Multi-ID selection is fail-closed per selected run, not only in aggregate.
    code, data = gate_json(
        root, capsys, "--policy", "verified-results",
        "--run", "r1", "--run", "empty",
    )
    assert code == 2
    assert data["error"]["code"] == "EMPTY_SCOPE"

    code, data = gate_json(
        root, capsys, "--policy", "verified-results",
        "--result", "res2", "--result", "res1", "--result", "res2",
    )
    assert code == 0
    assert data["gate"]["selection"] == {"mode": "result", "ids": ["res1", "res2"]}
    assert data["gate"]["scope_counts"] == {"verified-results": 2}

    code, data = gate_json(
        root, capsys, "--policy", "verified-artifacts",
        "--artifact", "a2", "--artifact", "a1", "--artifact", "a2",
    )
    assert code == 0
    assert data["gate"]["selection"] == {"mode": "artifact", "ids": ["a1", "a2"]}
    assert data["gate"]["scope_counts"] == {"verified-artifacts": 2}


def make_claims_fixture(root: Path) -> Path:
    root.mkdir(parents=True)
    data = b'{"a": 1, "b": 2, "c": 3}\n'
    sha = write_file(root, "metrics.json", data)
    write_manifest(
        root,
        schema="0.1",
        runs=[{"id": "r"}],
        artifacts=[artifact_doc("art", "metrics.json", data, run_id="r", digest=sha)],
        results=[
            {"id": "res-inline", "run_id": "r", "name": "a", "value": 1,
             "artifact_id": "art", "locator": "/a"},
            {"id": "res-contra", "run_id": "r", "name": "b", "value": 2,
             "artifact_id": "art", "locator": "/b"},
            {"id": "res-rel", "run_id": "r", "name": "c", "value": 3,
             "artifact_id": "art", "locator": "/c"},
        ],
        evidence=[
            {
                "id": "claim-inline", "claim": "inline",
                "supports": ["res-inline"], "contradicts": ["res-contra"],
            },
            {
                "id": "claim-rel", "claim": "relationship",
                "supports": ["art"], "contradicts": [],
            },
            {
                "id": "claim-artifact-only", "claim": "non-result target",
                "supports": ["art"], "contradicts": [],
            },
        ],
        relationships=[
            {"source": "claim-rel", "target": "res-rel", "type": "supports"},
        ],
    )
    return root


def test_claim_selection_inline_relationship_and_empty(tmp_path: Path, capsys):
    root = make_claims_fixture(tmp_path / "claims")
    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--claim", "claim-inline",
    )
    assert code == 0
    assert data["gate"]["selection"] == {"mode": "claim", "ids": ["claim-inline"]}
    assert data["gate"]["scope_counts"] == {"verified-results": 2}
    assert [row["id"] for row in data["assurance"]["results"] if row["id"] in {"res-inline", "res-contra"}]

    code, data = gate_json(
        root, capsys, "--policy", "verified-results",
        "--claim", "claim-rel", "--claim", "claim-inline",
    )
    assert code == 0
    assert data["gate"]["selection"] == {
        "mode": "claim", "ids": ["claim-inline", "claim-rel"],
    }
    assert data["gate"]["scope_counts"] == {"verified-results": 3}

    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--claim", "claim-artifact-only",
    )
    assert code == 2
    assert data["error"]["code"] == "EMPTY_SCOPE"

    # Every selected claim must contribute result rows (fail-closed per claim).
    code, data = gate_json(
        root, capsys, "--policy", "verified-results",
        "--claim", "claim-inline", "--claim", "claim-artifact-only",
    )
    assert code == 2
    assert data["error"]["code"] == "EMPTY_SCOPE"


@pytest.mark.parametrize(
    "extra,code_name",
    [
        (["--result", "art"], "UNKNOWN_ID"),
        (["--result", "missing"], "UNKNOWN_ID"),
        (["--artifact", "res1"], "UNKNOWN_ID"),
        (["--artifact", "missing"], "UNKNOWN_ID"),
        (["--run", "res1"], "UNKNOWN_ID"),
        (["--run", "missing"], "UNKNOWN_ID"),
        (["--result", "SECRET-ID\n\x1b[31m"], "UNKNOWN_ID"),
    ],
)
def test_unknown_and_wrong_kind_ids_do_not_echo(
    tmp_path: Path, capsys, extra: list[str], code_name: str,
):
    root = make_base(tmp_path / "ids")
    policy = "verified-artifacts" if extra[0] == "--artifact" else (
        "verified-provenance-pins" if extra[0] == "--run" else "verified-results"
    )
    code, out, err = invoke(
        ["assurance-gate", str(root), "--json", "--policy", policy, *extra], capsys
    )
    assert code == 2 and err == ""
    document = json.loads(out)
    assert document["format"] == "runevidence-assurance-gate-error-v1"
    assert document["error"]["code"] == code_name
    assert "SECRET" not in out
    assert "missing" not in document["error"]["message"]
    assert "art" not in document["error"]["message"]


def test_unknown_claim_id_and_claim_conflict(tmp_path: Path, capsys):
    root = make_claims_fixture(tmp_path / "claim-errors")
    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--claim", "SECRET-CLAIM",
    )
    assert code == 2
    assert data["error"]["code"] == "UNKNOWN_ID"
    assert "SECRET-CLAIM" not in json.dumps(data)
    for policy in ("verified-artifacts", "verified-provenance-pins"):
        code, data = gate_json(
            root, capsys, "--policy", policy, "--claim", "claim-inline",
        )
        assert code == 2
        assert data["error"]["code"] == "CONFLICTING_SELECTION"


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["--result", "res1", "--artifact", "a1"], "CONFLICTING_SELECTION"),
        (["--run", "r1", "--result", "res1"], "CONFLICTING_SELECTION"),
        (["--claim", "claim-main", "--artifact", "a1"], "CONFLICTING_SELECTION"),
        (["--run", ""], "INVALID_SELECTION"),
        (["--result", ""], "INVALID_SELECTION"),
        (["--artifact", ""], "INVALID_SELECTION"),
        (["--claim", ""], "INVALID_SELECTION"),
    ],
)
def test_selection_shape_and_value_errors(tmp_path: Path, capsys, argv, expected):
    root = make_base(tmp_path / "shape")
    code, out, err = invoke(
        ["assurance-gate", str(root), "--json", "--policy", "verified-results", *argv],
        capsys,
    )
    assert code == 2 and err == ""
    document = json.loads(out)
    assert document["error"]["code"] == expected


@pytest.mark.parametrize("policy", ["verified-results", "verified-artifacts", "verified-provenance-pins"])
@pytest.mark.parametrize(
    "selector",
    [
        ["--result", "res1"],
        ["--artifact", "a1"],
        ["--claim", "claim-main"],
    ],
)
def test_incompatible_selector_policy_conflicts(tmp_path: Path, capsys, policy, selector):
    root = make_base(tmp_path / "compat")
    code, out, err = invoke(
        ["assurance-gate", str(root), "--json", "--policy", policy, *selector],
        capsys,
    )
    assert err == ""
    family = selector[0][2:]
    data = json.loads(out)
    allowed = family == "run" or (
        family in ("result", "claim") and policy == "verified-results"
    ) or (family == "artifact" and policy == "verified-artifacts")
    if allowed:
        assert code in (0, 1)
        assert data["format"] == "runevidence-assurance-gate-v1"
    else:
        assert code == 2
        assert data["error"]["code"] == "CONFLICTING_SELECTION"


def test_policy_validation_after_parse_and_before_load(tmp_path: Path, capsys, monkeypatch):
    root = make_base(tmp_path / "policy")
    for bad in (
        "not-a-policy", "Verified-Results", " verified-results", "a,b", "",
        "SECRET\n\x1b[31m",
    ):
        code, out, err = invoke(
            ["assurance-gate", str(root), "--json", "--policy", bad], capsys
        )
        assert code == 2 and err == ""
        document = json.loads(out)
        assert document["error"]["code"] == "INVALID_POLICY"
        assert "verified-results, verified-artifacts, verified-provenance-pins" in document["error"]["message"]
        assert "SECRET" not in out

    # Policy and selection errors are resolved without loading the manifest.
    missing = tmp_path / "never-read"
    def deny_load(*args, **kwargs):
        raise AssertionError("loader called before request validation")
    monkeypatch.setattr(cli, "_load_or_report", deny_load)
    for args, code_name in (
        (["--policy", "bad"], "INVALID_POLICY"),
        (["--policy", "verified-results", "--run", ""], "INVALID_SELECTION"),
        (["--policy", "verified-results", "--run", "r", "--result", "res1"],
         "CONFLICTING_SELECTION"),
        (["--policy", "verified-artifacts", "--result", "res1"],
         "CONFLICTING_SELECTION"),
    ):
        code, out, err = invoke(
            ["assurance-gate", str(missing), "--json", *args], capsys
        )
        assert code == 2 and err == ""
        assert json.loads(out)["error"]["code"] == code_name


def test_manifest_integrity_precondition_and_warning_tolerance(tmp_path: Path, capsys):
    # Selected verified result plus an unrelated missing artifact fails
    # manifest integrity and therefore fails the gate with the manifest entry.
    root = make_base(tmp_path / "integrity")
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    document["artifacts"].append({
        "id": "unrelated-missing", "path": "missing.json",
        "sha256": "0" * 64, "size_bytes": 1, "run_id": "r1",
    })
    (root / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    code, data = gate_json(
        root, capsys, "--policy", "verified-results", "--result", "res1",
    )
    assert code == 1
    assert data["gate"]["failures"] == [{
        "policy": None, "kind": "manifest", "id": None, "run_id": None,
        "index": None, "name": None, "status": "integrity_failed",
        "reason": "manifest integrity check reported errors",
    }]
    assert data["assurance"]["integrity"]["passed"] is False

    # A warning alone does not fail the integrity precondition.
    warning = make_base(tmp_path / "warning")
    document = json.loads((warning / "runevidence.json").read_text(encoding="utf-8"))
    document["evidence"].append({
        "id": "uncited", "claim": "no support", "supports": [], "contradicts": [],
    })
    (warning / "runevidence.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    code, data = gate_json(
        warning, capsys, "--policy", "verified-results", "--result", "res1",
    )
    assert code == 0
    assert data["gate"]["passed"] is True
    assert data["assurance"]["integrity"]["passed"] is True
    assert data["assurance"]["integrity"]["warnings"] >= 1


@pytest.mark.parametrize("failure", ["missing", "corrupt", "invalid-schema"])
def test_load_failures_reuse_assurance_loader_report(tmp_path: Path, capsys, failure):
    target = tmp_path / failure
    if failure == "corrupt":
        target.mkdir()
        (target / "runevidence.json").write_bytes(b"{not json")
    elif failure == "invalid-schema":
        target.mkdir()
        (target / "runevidence.json").write_text(
            '{"schema_version": "0.1"}\n', encoding="utf-8"
        )
    for as_json in (False, True):
        suffix = ["--json"] if as_json else []
        legacy_code, legacy_out, legacy_err = invoke(
            ["assurance", str(target), *suffix], capsys
        )
        gate_code, gate_out, gate_err = invoke(
            [
                "assurance-gate", str(target), *suffix,
                "--policy", "verified-results",
            ],
            capsys,
        )
        assert gate_code == legacy_code == 2
        assert gate_out == legacy_out
        assert gate_err == legacy_err
        assert "runevidence-assurance-gate-v1" not in gate_out


def test_empty_manifest_and_empty_policy_category(tmp_path: Path, capsys):
    empty = tmp_path / "empty"
    write_manifest(empty)
    for policy in ("verified-results", "verified-artifacts", "verified-provenance-pins"):
        code, data = gate_json(empty, capsys, "--policy", policy)
        assert code == 2
        assert data["error"]["code"] == "EMPTY_SCOPE"


def test_nonfinite_recorded_value_stays_valid_json(tmp_path: Path, capsys):
    root = tmp_path / "nonfinite"
    root.mkdir()
    data = b'{"x": NaN}\n'
    sha = write_file(root, "metrics.json", data)
    write_manifest(
        root,
        runs=[{"id": "r"}],
        artifacts=[artifact_doc("a", "metrics.json", data, run_id="r", digest=sha)],
        results=[{
            "id": "nan-result", "run_id": "r", "name": "loss", "value": 1,
            "artifact_id": "a", "locator": "/x",
        }],
    )
    # Replace null with a legacy non-finite token at the result value only.
    path = root / "runevidence.json"
    text = path.read_text(encoding="utf-8").replace('"value": 1', '"value": NaN', 1)
    path.write_text(text, encoding="utf-8")
    code, data = gate_json(root, capsys, "--policy", "verified-results")
    assert code == 0
    assert data["assurance"]["nonfinite_recorded_values"]
    assert data["gate"]["passed"] is True
    json.dumps(data, ensure_ascii=True, allow_nan=False)


@pytest.mark.parametrize("mode", ["text", "json"])
def test_assurance_error_and_unexpected_failure_are_fixed_exit_2(
    tmp_path: Path, capsys, monkeypatch, mode: str,
):
    root = make_base(tmp_path / "errors")
    args = ["assurance-gate", str(root), "--policy", "verified-results"]
    if mode == "json":
        args.append("--json")
    real = run_assurance.assurance

    def broken(loaded, *, manifest_path):
        raise run_assurance.AssuranceError("SECRET internal error")

    monkeypatch.setattr(run_assurance, "assurance", broken)
    code, out, err = invoke(args, capsys)
    assert code == 2 and err == ""
    assert "SECRET" not in out and "Traceback" not in out
    if mode == "json":
        document = json.loads(out)
        assert document == {
            "format": "runevidence-assurance-gate-error-v1",
            "ok": False, "exit_code": 2,
            "error": {"code": "ASSURANCE_ERROR", "message": ASSURANCE_ERROR_MESSAGE},
        }
    else:
        assert out == f"ERROR (ASSURANCE_ERROR): {ASSURANCE_ERROR_MESSAGE}\n"

    def unexpected(loaded, *, manifest_path):
        raise OSError("SECRET host limitation")

    monkeypatch.setattr(run_assurance, "assurance", unexpected)
    code, out, err = invoke(args, capsys)
    assert code == 2 and err == ""
    assert "SECRET" not in out and "Traceback" not in out
    if mode == "json":
        assert json.loads(out)["error"]["code"] == "ASSURANCE_ERROR"
    else:
        assert out.startswith("ERROR (ASSURANCE_ERROR): ")


def test_non_json_report_maps_to_assurance_error(tmp_path: Path, capsys, monkeypatch):
    root = make_base(tmp_path / "nonjson")
    real = run_assurance.assurance

    def poisoned(loaded, *, manifest_path):
        report = real(loaded, manifest_path=manifest_path)
        report["bad"] = object()
        return report

    monkeypatch.setattr(run_assurance, "assurance", poisoned)
    code, out, err = invoke(
        ["assurance-gate", str(root), "--json", "--policy", "verified-results"],
        capsys,
    )
    assert code == 2 and err == ""
    assert json.loads(out)["error"]["code"] == "ASSURANCE_ERROR"
    assert "runevidence-assurance-gate-v1" not in out


def test_broken_pipe_returns_two_without_traceback(tmp_path: Path, capsys, monkeypatch):
    root = make_base(tmp_path / "pipe")

    def close_pipe(*args, **kwargs):
        raise BrokenPipeError("closed")

    monkeypatch.setattr(run_assurance_gate, "format_assurance_gate", close_pipe)
    called = []
    monkeypatch.setattr(cli, "_broken_pipe", lambda: called.append(True) or 1)
    code, out, err = invoke(
        ["assurance-gate", str(root), "--policy", "verified-results"], capsys
    )
    assert code == 2
    assert called == [True]
    assert err == ""
    assert "Traceback" not in out


def test_broken_output_pipe_process_exits_two(tmp_path: Path):
    root = tmp_path / "many"
    root.mkdir()
    artifacts = []
    results = []
    data = b'{"x": 1}\n'
    sha = write_file(root, "metrics.json", data)
    artifacts.append(artifact_doc("a", "metrics.json", data, run_id="r", digest=sha))
    for index in range(600):
        results.append({
            "id": f"result-{index:04d}", "run_id": "r", "name": "x",
            "value": 1, "artifact_id": "a",
        })
    write_manifest(
        root, schema="0.3", runs=[{"id": "r"}],
        artifacts=artifacts, results=results,
    )
    process = subprocess.Popen(
        [
            sys.executable, "-m", "runevidence.cli", "assurance-gate",
            str(root), "--policy", "verified-results", "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    assert process.stdout.readline()
    process.stdout.close()
    stderr = process.stderr.read()
    code = process.wait(timeout=60)
    assert code == 2
    assert b"Traceback (most recent call last)" not in stderr
    assert b"BrokenPipeError" not in stderr


def test_no_write_and_offline_contract(tmp_path: Path, capsys, monkeypatch):
    root = make_base(tmp_path / "readonly")
    before = {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    monkeypatch.setattr(cli, "_writer_lock", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("writer lock used")
    ))
    real_open = builtins.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in ("w", "a", "x", "+")):
            raise AssertionError(f"write open: {file} {mode}")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)

    def no_socket(*args, **kwargs):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket, "socket", no_socket)
    for args in (
        ["assurance-gate", str(root), "--policy", "verified-results"],
        ["assurance-gate", str(root), "--policy", "verified-results", "--json"],
        ["assurance-gate", str(root), "--policy", "verified-provenance-pins"],
        ["assurance-gate", str(root), "--policy", "verified-provenance-pins", "--json"],
        ["assurance-gate", str(root), "--policy", "bad-policy", "--json"],
        ["assurance-gate", str(root), "--policy", "verified-results", "--result", "missing"],
    ):
        code, _, _ = invoke(args, capsys)
        assert code in (0, 1, 2)
    after = {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    assert after == before
    assert sorted(
        str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()
    ) == sorted(before)


def test_text_json_parity_and_bounded_output(tmp_path: Path, capsys):
    root = make_base(tmp_path / "parity")
    code_text, text_out, err = invoke(
        [
            "assurance-gate", str(root), "--policy", "verified-provenance-pins",
            "--policy", "verified-results",
        ],
        capsys,
    )
    code_json, json_out, err2 = invoke(
        [
            "assurance-gate", str(root), "--json",
            "--policy", "verified-provenance-pins", "--policy", "verified-results",
        ],
        capsys,
    )
    assert code_text == code_json == 1
    assert err == err2 == ""
    data = json.loads(json_out)
    assert "Gate: FAIL (exit 1)" in text_out
    assert "Policies:" in text_out and '"verified-results"' in text_out
    assert "Selection:" in text_out and '"mode": "manifest"' in text_out
    assert f"Failures: {data['gate']['failing_count']}" in text_out
    assert "Manifest integrity: passed" in text_out
    assert "Scientific validity: not evaluated" in text_out
    for policy, count in data["gate"]["scope_counts"].items():
        assert f'"{policy}": {count}' in text_out
    assert '"pin-declared"' in text_out

    # Over 50 failures: bounded list plus explicit pointer to complete JSON.
    many = tmp_path / "many-pins"
    many.mkdir()
    pins = [
        {"name": f"pin-{index}", "sha256": "0" * 64}
        for index in range(60)
    ]
    write_manifest(many, runs=[{"id": "r", "metadata": {"provenance_pins": pins}}])
    code, text_many, _ = invoke(
        ["assurance-gate", str(many), "--policy", "verified-provenance-pins"], capsys
    )
    assert code == 1
    assert "Failures: 60" in text_many
    assert "and 10 more failures (use --json)" in text_many
    code, data = gate_json(many, capsys, "--policy", "verified-provenance-pins")
    assert len(data["gate"]["failures"]) == 60

    # Over the whole-document 16,384 character bound: explicit truncation marker.
    long_names = tmp_path / "long-names"
    long_names.mkdir()
    long_pins = [
        {"name": f"pin-{index}-" + "x" * 600, "sha256": "0" * 64}
        for index in range(50)
    ]
    write_manifest(long_names, runs=[{"id": "r", "metadata": {"provenance_pins": long_pins}}])
    code, long_text, _ = invoke(
        ["assurance-gate", str(long_names), "--policy", "verified-provenance-pins"], capsys
    )
    assert code == 1
    assert len(long_text) <= 16384
    assert "text output truncated (use --json for complete gate result)" in long_text
    assert "chars omitted; use --json" in long_text


def test_text_escapes_untrusted_metadata(tmp_path: Path, capsys):
    root = tmp_path / "escaping"
    root.mkdir()
    nasty = "bad\x1b[31mSPOOF\nsecond <script>\u2028end"
    write_manifest(
        root,
        runs=[{
            "id": "r",
            "metadata": {
                "provenance_pins": [{"name": nasty, "sha256": "0" * 64}],
            },
        }],
    )
    code, out, err = invoke(
        ["assurance-gate", str(root), "--policy", "verified-provenance-pins"], capsys
    )
    assert code == 1 and err == ""
    assert "\x1b" not in out
    assert "\nsecond" not in out
    assert "\u2028end" not in out
    assert "\\u001b" in out and "\\nsecond" in out
    code, data = gate_json(root, capsys, "--policy", "verified-provenance-pins")
    assert code == 1
    assert data["gate"]["failures"][0]["name"] == nasty


def test_duplicate_ids_never_green(tmp_path: Path, capsys):
    root = tmp_path / "duplicates"
    root.mkdir()
    data = b'{"x": 1}\n'
    sha = write_file(root, "metrics.json", data)
    write_manifest(
        root,
        runs=[{"id": "r"}],
        artifacts=[artifact_doc("a", "metrics.json", data, run_id="r", digest=sha)],
        results=[
            {"id": "dup", "run_id": "r", "name": "x", "value": 1,
             "artifact_id": "a", "locator": "/x"},
            {"id": "dup", "run_id": "r", "name": "x", "value": 1,
             "artifact_id": "a", "locator": "/x"},
        ],
    )
    code, data = gate_json(root, capsys, "--policy", "verified-results")
    assert code == 1
    assert data["assurance"]["integrity"]["passed"] is False
    assert data["gate"]["passed"] is False
    assert data["gate"]["failures"][0]["kind"] == "manifest"


def test_cli_grammar_help_and_entrypoint_parity(tmp_path: Path, capsys):
    root = make_base(tmp_path / "cli")
    for argv in (
        ["assurance-gate"],
        ["assurance-gate", str(root)],
        ["assurance-gate", str(root), "--policy"],
        ["assurance-gate", str(root), "--policy", "verified-results", "--unknown"],
        ["assurance-gate", str(root), "--policy", "verified-results", "--strict"],
    ):
        code, out, err = invoke(argv, capsys)
        assert code == 2
        assert "usage:" in err
        assert out == ""
        assert "runevidence-assurance-gate" not in out

    code, out, err = invoke(["assurance-gate", "--help"], capsys)
    assert code == 0
    assert "--policy" in out and "--run" in out and "--result" in out
    assert "--artifact" in out and "--claim" in out and "--json" in out

    for tail, expected in (
        (["--policy", "verified-results"], 0),
        (["--policy", "verified-provenance-pins"], 1),
        (["--policy", "bad"], 2),
    ):
        for extra in ([], ["--json"]):
            legacy = invoke(
                ["assurance-gate", str(root), *tail, *extra], capsys
            )
            flag = invoke(
                ["experiment", "assurance-gate", str(root), *tail, *extra],
                capsys, run=flagmark_main,
            )
            assert legacy == flag
            assert legacy[0] == expected


def test_direct_process_entrypoints_and_legacy_parity(tmp_path: Path):
    root = make_base(tmp_path / "process")
    commands = (
        ([sys.executable, "-m", "runevidence.cli", "assurance-gate", str(root)],
         "verified-results", 0),
        ([
            sys.executable, "-m", "runevidence.flagmark_cli", "experiment",
            "assurance-gate", str(root),
        ], "verified-results", 0),
        ([sys.executable, "-m", "runevidence.cli", "assurance-gate", str(root)],
         "verified-provenance-pins", 1),
        ([
            sys.executable, "-m", "runevidence.flagmark_cli", "experiment",
            "assurance-gate", str(root),
        ], "verified-provenance-pins", 1),
    )
    outputs = []
    for base, policy, expected in commands:
        completed = subprocess.run(
            [*base, "--policy", policy, "--json"],
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert completed.returncode == expected
        assert completed.stderr == ""
        outputs.append(completed.stdout)
    assert outputs[0] == outputs[1]
    assert outputs[2] == outputs[3]

    bad = subprocess.run(
        [
            sys.executable, "-m", "runevidence.flagmark_cli", "experiment",
            "assurance-gate", str(root), "--policy", "bad",
        ],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert bad.returncode == 2
    assert bad.stdout.startswith("ERROR (INVALID_POLICY): ")


def test_gate_does_not_change_legacy_outputs_or_fixture_bytes(tmp_path: Path, capsys):
    root = make_base(tmp_path / "legacy")
    before_bytes = {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    legacy_commands = (
        ["validate", str(root)],
        ["validate", str(root), "--strict"],
        ["validate", str(root), "--json"],
        ["validate", str(root), "--json", "--summary-only"],
        ["validate-batch", str(root), "--json"],
        ["inspect", str(root), "--json"],
        ["assurance", str(root)],
        ["assurance", str(root), "--json"],
        ["claim-review", str(root)],
        ["claim-review", str(root), "--json"],
        ["claim-review", str(root), "--gate"],
    )
    before_outputs = [invoke(cmd, capsys) for cmd in legacy_commands]
    for args in (
        ["assurance-gate", str(root), "--policy", "verified-results"],
        ["assurance-gate", str(root), "--policy", "verified-provenance-pins", "--json"],
        ["assurance-gate", str(root), "--policy", "bad", "--json"],
    ):
        invoke(args, capsys)
    after_outputs = [invoke(cmd, capsys) for cmd in legacy_commands]
    assert after_outputs == before_outputs
    after_bytes = {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    assert after_bytes == before_bytes
    # Direct assurance formatter output is also unchanged by the gate.
    loaded = cli.load_manifest(root)
    ambient = run_assurance.assurance(loaded, manifest_path=str(loaded.path))
    formatted = run_assurance.format_assurance(ambient)
    assert invoke(["assurance", str(root), "--json"], capsys)[1] == json.dumps(
        ambient, ensure_ascii=True, allow_nan=False, indent=2
    ) + "\n"
    assert invoke(["assurance", str(root)], capsys)[1] == formatted + "\n"
