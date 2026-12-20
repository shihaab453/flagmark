"""Manifest authoring for results, claims/evidence and relationships."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from runevidence import authoring
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main

MANIFEST = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "p"},
    "runs": [{"id": "run"}],
    "artifacts": [
        {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
    ],
}


def make_manifest(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "runevidence.json"
    path.write_text(json.dumps(MANIFEST), encoding="utf-8")
    (root / "data.csv").write_bytes(b"x")
    return path


def write_json(path: Path, data: dict) -> str:
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_result_add_edit_remove(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    result = {"id": "acc", "run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 0
    doc = json.loads(path.read_text())
    assert doc["results"][0]["id"] == "acc"

    result["value"] = 0.95
    assert main(["result", "edit", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 0
    assert json.loads(path.read_text())["results"][0]["value"] == 0.95

    assert main(["result", "remove", str(path), "--id", "acc"]) == 0
    assert json.loads(path.read_text())["results"] == []


def test_evidence_add_requires_resolving_targets(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    claim = {"id": "c1", "claim": "data is intact", "supports": ["data"], "contradicts": []}
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "c.json", claim)]) == 0
    assert json.loads(path.read_text())["evidence"][0]["id"] == "c1"

    broken = {"id": "c2", "claim": "missing", "supports": ["absent"], "contradicts": []}
    before = path.read_bytes()
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "b.json", broken)]) == 2
    assert path.read_bytes() == before


def test_relationship_add_and_remove(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    relationship = {"source": "data", "target": "run", "type": "input_to"}
    assert main(["relationship", "add", str(path), "--file", write_json(tmp_path / "rel.json", relationship)]) == 0
    assert json.loads(path.read_text())["relationships"][0]["type"] == "input_to"
    assert main(["relationship", "remove", str(path), "--index", "0"]) == 0
    assert json.loads(path.read_text())["relationships"] == []


def test_duplicate_id_is_refused(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    result = {"id": "run", "run_id": "run", "name": "collision", "value": 1.0}
    before = path.read_bytes()
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 2
    assert path.read_bytes() == before


def test_dry_run_writes_nothing(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    before = path.read_bytes()
    result = {"id": "acc", "run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result), "--dry-run"]) == 0
    assert path.read_bytes() == before


def test_a_malformed_file_is_refused_without_a_traceback(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    before = path.read_bytes()
    for argv in (
        ["result", "add", str(path), "--file", str(broken)],
        ["evidence", "add", str(path), "--file", str(broken)],
        ["relationship", "add", str(path), "--file", str(broken)],
    ):
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert "cannot read" in captured.out
        assert "Traceback" not in captured.err
        assert path.read_bytes() == before


def test_edit_needs_an_id_in_the_file(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    before = path.read_bytes()
    entry = {"run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "edit", str(path), "--file", write_json(tmp_path / "r.json", entry)]) == 2
    assert "non-empty 'id'" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_invalid_utf8_is_refused_without_a_traceback(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    broken = tmp_path / "broken.json"
    broken.write_bytes(b"\xff")
    before = path.read_bytes()
    assert main(["result", "add", str(path), "--file", str(broken)]) == 2
    captured = capsys.readouterr()
    assert "cannot read" in captured.out
    assert "Traceback" not in captured.err
    assert path.read_bytes() == before


def test_a_non_string_result_id_is_refused(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    before = path.read_bytes()
    entry = {"id": [], "run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", entry)]) == 2
    assert "non-empty string 'id'" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_removing_a_cited_result_is_refused(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    result = {"id": "acc", "run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 0
    claim = {"id": "c1", "claim": "accuracy holds", "supports": ["acc"], "contradicts": []}
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "c.json", claim)]) == 0
    before = path.read_bytes()
    assert main(["result", "remove", str(path), "--id", "acc"]) == 2
    assert "still cited" in capsys.readouterr().out
    assert path.read_bytes() == before

    assert main(["evidence", "remove", str(path), "--id", "c1"]) == 0
    assert main(["result", "remove", str(path), "--id", "acc"]) == 0


def test_edit_result_needs_a_non_empty_name(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    result = {"id": "acc", "run_id": "run", "name": "accuracy", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 0
    before = path.read_bytes()
    result["name"] = ""
    assert main(["result", "edit", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 2
    assert "non-empty string 'name'" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_whitespace_only_authoring_text_is_refused(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    before = path.read_bytes()
    result = {"id": "acc", "run_id": "run", "name": "   ", "value": 0.9}
    assert main(["result", "add", str(path), "--file", write_json(tmp_path / "r.json", result)]) == 2
    assert "non-empty string 'name'" in capsys.readouterr().out
    assert path.read_bytes() == before

    claim = {"id": "c1", "claim": "   ", "supports": ["data"], "contradicts": []}
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "c.json", claim)]) == 2
    assert "non-empty string 'claim'" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_evidence_add_refuses_a_claim_to_claim_link(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    first = {"id": "c1", "claim": "data is intact", "supports": ["data"], "contradicts": []}
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "c1.json", first)]) == 0
    before = path.read_bytes()

    second = {"id": "c2", "claim": "c1 holds", "supports": ["c1"], "contradicts": []}
    assert main(["evidence", "add", str(path), "--file", write_json(tmp_path / "c2.json", second)]) == 2
    assert "cannot link a evidence to a evidence" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_relationship_add_refuses_a_disallowed_endpoint_kind(tmp_path: Path, capsys):
    path = make_manifest(tmp_path)
    relationship = {"source": "data", "target": "run", "type": "result_of"}
    before = path.read_bytes()
    assert main(["relationship", "add", str(path), "--file", write_json(tmp_path / "rel.json", relationship)]) == 2
    assert "cannot link a artifact to a run" in capsys.readouterr().out
    assert path.read_bytes() == before


def _make_schema_manifest(
    parent: Path, schema: str | None = "0.1"
) -> tuple[Path, Path]:
    folder = parent / "exp"
    folder.mkdir(parents=True, exist_ok=True)
    document = {
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "run"}],
        "artifacts": [
            {
                "id": "data",
                "path": "data.csv",
                "sha256": "0" * 64,
                "size_bytes": 1,
            }
        ],
    }
    if schema is not None:
        document["schema_version"] = schema
    path = folder / "runevidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return folder, path


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _run_main(main_fn, argv, capsys):
    capsys.readouterr()
    code = main_fn(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _run_both_routes(argv, capsys):
    legacy = _run_main(main, argv, capsys)
    wrapped = _run_main(flagmark_main, ["experiment", *argv], capsys)
    assert legacy[0] == wrapped[0]
    assert legacy[1].encode("utf-8") == wrapped[1].encode("utf-8")
    assert legacy[2].encode("utf-8") == wrapped[2].encode("utf-8")
    return legacy


def _assert_authoring_refusal(
    argv, message, folder, capsys, *, forbidden=()
):
    before = _snapshot(folder)
    outputs = {}
    for extra in ((), ("--json",)):
        code, out, err = _run_both_routes([*argv, *extra], capsys)
        assert (code, err) == (2, "")
        outputs[extra] = out
        for token in forbidden:
            assert token not in out
        assert "pydantic.dev" not in out
        assert "pydantic" not in out.lower()
        assert "input_value" not in out
        assert "Traceback" not in out
        assert _snapshot(folder) == before
    assert outputs[()] == f"ERROR: {message}\nNothing was written.\n"
    document = json.loads(outputs[("--json",)])
    assert set(document) == {"format", "ok", "error", "exit_code"}
    assert document == {
        "format": "runevidence-authoring-v1",
        "ok": False,
        "error": message,
        "exit_code": 2,
    }
    assert outputs[()] == f"ERROR: {document['error']}\nNothing was written.\n"
    return document


@pytest.mark.parametrize(
    "schema,kind,declared",
    [
        pytest.param(None, "jsonl", "0.1", id="jsonl-omitted"),
        pytest.param("0.1", "jsonl", "0.1", id="jsonl-0.1"),
        pytest.param("0.2", "jsonl", "0.2", id="jsonl-0.2"),
        pytest.param("0.1", "csv-cell", "0.1", id="csv-cell-0.1"),
        pytest.param("0.2", "csv-cell", "0.2", id="csv-cell-0.2"),
        pytest.param("0.3", "csv-cell", "0.3", id="csv-cell-0.3"),
    ],
)
def test_result_add_object_locator_schema_hint_is_sanitized(
    tmp_path: Path, capsys, schema, kind, declared
):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    folder, manifest = _make_schema_manifest(parent, schema)
    if kind == "jsonl":
        locator = {"kind": "jsonl", "line": 1, "pointer": "/x"}
        message = (
            "a jsonl locator object requires schema_version 0.3 or later; "
            f"this manifest declares schema {declared}. "
            "Run 'migrate PATH --to 0.3' and retry."
        )
    else:
        locator = {"kind": "csv-cell", "row": 2, "column": 1, "header": "loss"}
        message = (
            "a csv-cell locator object requires schema_version 0.4 or later; "
            f"this manifest declares schema {declared}. "
            "Run 'migrate PATH --to 0.4' and retry."
        )
    result = {
        "id": "loss",
        "run_id": "run",
        "name": "loss",
        "value": 1.0,
        "artifact_id": "data",
        "locator": locator,
        "metadata": {"label": "CANARY_Q04_RESULT_9f"},
    }
    result_path = write_json(parent / "result.json", result)

    _assert_authoring_refusal(
        ["result", "add", str(manifest), "--file", result_path],
        message,
        folder,
        capsys,
        forbidden=(
            str(parent),
            "Q04-CANARY-PATH-9f",
            "CANARY_Q04_RESULT_9f",
            "CANARY_Q04_VALUE_9f",
        ),
    )


@pytest.mark.parametrize("version", ["1.0", "0.9x", None, 2])
def test_manifest_validation_hint_never_labels_unknown_schema_as_0_1(version):
    for kind, locator in (
        ("jsonl", {"kind": "jsonl", "line": 1, "pointer": "/x"}),
        ("csv-cell", {"kind": "csv-cell", "row": 2, "column": 1, "header": "loss"}),
    ):
        raw = {
            "schema_version": version,
            "project": {"id": "p", "name": "p"},
            "runs": [{"id": "run"}],
            "results": [
                {
                    "id": "loss",
                    "run_id": "run",
                    "name": "loss",
                    "value": 1.0,
                    "locator": locator,
                }
            ],
        }
        assert authoring._manifest_validation_hint(raw) is None, kind


def test_result_add_other_structured_locator_uses_safe_generic_fallback(
    tmp_path: Path, capsys
):
    parent = tmp_path / "Q04-CANARY-PATH-9f"
    folder, manifest = _make_schema_manifest(parent, "0.4")
    result = {
        "id": "loss",
        "run_id": "run",
        "name": "loss",
        "value": 1.0,
        "artifact_id": "data",
        "locator": {
            "kind": "tensorboard",
            "tag": "loss",
            "step": 1,
            "occurrence": 0,
        },
        "metadata": {"label": "CANARY_Q04_VALUE_9f"},
    }
    result_path = write_json(parent / "result.json", result)

    _assert_authoring_refusal(
        ["result", "add", str(manifest), "--file", result_path],
        "the edited manifest is not valid",
        folder,
        capsys,
        forbidden=(
            str(parent),
            "Q04-CANARY-PATH-9f",
            "CANARY_Q04_VALUE_9f",
            "requires schema_version",
            "migrate PATH",
        ),
    )


@pytest.mark.parametrize(
    "schema,locator",
    [
        pytest.param(
            "0.3",
            {"kind": "jsonl", "line": 1, "pointer": "/x"},
            id="0.3-jsonl",
        ),
        pytest.param(
            "0.4",
            {"kind": "jsonl", "line": 1, "pointer": "/x"},
            id="0.4-jsonl",
        ),
        pytest.param(
            "0.4",
            {"kind": "csv-cell", "row": 2, "column": 1, "header": "loss"},
            id="0.4-csv-cell",
        ),
    ],
)
def test_result_add_accepts_eligible_structured_locators(
    tmp_path: Path, capsys, schema, locator
):
    parent = tmp_path / "eligible"
    _folder, manifest = _make_schema_manifest(parent, schema)
    result = {
        "id": "loss",
        "run_id": "run",
        "name": "loss",
        "value": 1.0,
        "artifact_id": "data",
        "locator": locator,
    }
    result_path = write_json(parent / "result.json", result)

    code, out, err = _run_main(
        main, ["result", "add", str(manifest), "--file", result_path], capsys
    )

    assert (code, err) == (0, "")
    assert "Wrote" in out
    written = json.loads(manifest.read_text(encoding="utf-8"))
    assert written["results"][0]["locator"] == locator


def test_authoring_invalid_manifest_fallback_is_sanitized(tmp_path: Path, capsys):
    cases = [
        (
            "unknown-result-key",
            "0.1",
            "result",
            {
                "id": "bad",
                "run_id": "run",
                "name": "bad",
                "value": 1.0,
                "CANARY_Q04_FIELD_9f": "CANARY_Q04_VALUE_9f",
            },
            ("CANARY_Q04_FIELD_9f", "CANARY_Q04_VALUE_9f"),
        ),
        (
            "metric-definition-missing-id",
            "0.2",
            "result",
            {
                "id": "bad",
                "run_id": "run",
                "name": "bad",
                "value": 1.0,
                "metric_definition": {"averaging": "macro"},
            },
            ("definition_id", "Field required"),
        ),
        (
            "conditions-on-0.1",
            "0.1",
            "run",
            {
                "id": "run2",
                "name": "run2",
                "conditions": {"evaluation_split": "test"},
            },
            ("conditions requires schema_version 0.2",),
        ),
    ]
    for label, schema, kind, entry, forbidden in cases:
        parent = tmp_path / f"Q04-CANARY-PATH-9f-{label}"
        folder, manifest = _make_schema_manifest(parent, schema)
        payload = write_json(parent / "payload.json", entry)
        if kind == "result":
            argv = ["result", "add", str(manifest), "--file", payload]
        else:
            argv = ["run", str(manifest), "--add", "--file", payload]

        _assert_authoring_refusal(
            argv,
            "the edited manifest is not valid",
            folder,
            capsys,
            forbidden=(
                *forbidden,
                str(parent),
                "Q04-CANARY-PATH-9f",
            ),
        )
