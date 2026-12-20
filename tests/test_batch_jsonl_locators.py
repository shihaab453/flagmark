"""Author-batch JSONL locator objects: schema, source, value and atomicity.

Q15 accepts the existing ``{"kind": "jsonl", "line": N, "pointer": "/p"}``
locator object in ``author-batch`` on schema 0.3 through 0.11. Every refusal
writes nothing, creates no backup and leaves no temporary staging file.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from runevidence import batch_authoring
from runevidence import checks
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.manifest import dump_raw, load_manifest

MANIFEST = "runevidence.json"
BATCH_FORMAT = "runevidence-author-batch-v1"
REPO = Path(__file__).resolve().parents[1]
DOGFOOD = REPO / "examples" / "dogfood-mlp-sweep"
DEFAULT_JSONL = (
    b'{"epoch": 1, "train_loss": 2.5, "val": 0.9, "label": "ok",'
    b' "flag": true, "none": null}\n'
)
UNSUPPORTED_MESSAGE = (
    "results[0].locator uses an unsupported locator kind; batch authoring "
    "accepts a JSON-pointer string locator, a jsonl locator object (schema "
    "0.3 or later), or null."
)
SHAPE_MESSAGE = (
    "results[0].locator must be a jsonl locator object with exactly the keys "
    "kind, line and pointer"
)
LINE_MESSAGE = (
    "results[0].locator.line must be an integer from 1 to 9223372036854775807"
)
POINTER_MESSAGE = (
    "results[0].locator.pointer must be a JSON Pointer string (empty or "
    "starting with '/', with ~0/~1 escapes only)"
)
VALUE_TYPE_MESSAGE = "results[0].value is not a supported scalar for this locator kind"


def _sha(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _write_file(root: Path, rel: str, data: bytes | str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8", newline="\n")
    else:
        path.write_bytes(data)
    return path


def _snapshot(root: Path) -> dict[str, tuple[str, object]]:
    result: dict[str, tuple[str, object]] = {}

    def visit(folder: Path) -> None:
        for entry in sorted(os.scandir(folder), key=lambda item: item.name):
            path = Path(entry.path)
            rel = path.relative_to(root).as_posix()
            if entry.is_symlink():
                result[rel] = ("link", os.readlink(entry.path))
            elif entry.is_dir(follow_symlinks=False):
                result[rel] = ("dir", None)
                visit(path)
            else:
                try:
                    result[rel] = ("file", path.read_bytes())
                except OSError as exc:
                    result[rel] = ("error", exc.errno)

    visit(root)
    return result


def _make_root(
    tmp_path: Path,
    *,
    schema: str | None = "0.3",
    omit_schema: bool = False,
    files: dict[str, bytes | str] | None = None,
    runs: list[dict] | None = None,
    artifacts: list[dict] | None = None,
    results: list[dict] | None = None,
    evidence: list[dict] | None = None,
) -> Path:
    root = tmp_path / "exp"
    root.mkdir(parents=True, exist_ok=True)
    for rel, data in (files or {}).items():
        _write_file(root, rel, data)
    doc: dict = {"project": {"id": "p", "name": "p"}}
    if not omit_schema:
        doc["schema_version"] = schema
    doc["runs"] = runs if runs is not None else [{"id": "run-a", "name": "run-a"}]
    doc["artifacts"] = artifacts or []
    doc["results"] = results or []
    doc["evidence"] = evidence or []
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    return root


def _artifact(
    content: bytes,
    *,
    artifact_id: str = "metrics",
    path: str = "metrics.jsonl",
    **extra,
) -> dict:
    entry = {
        "id": artifact_id,
        "path": path,
        "sha256": _sha(content),
        "size_bytes": len(content),
    }
    entry.update(extra)
    return entry


def _jsonl_root(
    tmp_path: Path,
    content: bytes = DEFAULT_JSONL,
    *,
    schema: str | None = "0.3",
    omit_schema: bool = False,
    existing: bool = True,
    include_digest: bool = True,
    volatile: bool = False,
    artifact_id: str = "metrics",
    filename: str = "metrics.jsonl",
    artifact_path: str | None = None,
    run_id: str | None = None,
    artifact_type: str = "file",
    runs: list[dict] | None = None,
    write_source: bool = True,
    extra_artifacts: list[dict] | None = None,
) -> Path:
    root = tmp_path / "exp"
    root.mkdir(parents=True, exist_ok=True)
    if write_source:
        _write_file(root, filename, content)
    artifacts: list[dict] = []
    if existing:
        entry: dict = {
            "id": artifact_id,
            "path": artifact_path if artifact_path is not None else filename,
        }
        if include_digest:
            entry["sha256"] = _sha(content)
            entry["size_bytes"] = len(content)
        if volatile:
            entry["volatile"] = True
        if run_id is not None:
            entry["run_id"] = run_id
        if artifact_type == "directory":
            entry["artifact_type"] = "directory"
            entry["digest_format"] = "runevidence-directory-v1"
        artifacts.append(entry)
    if extra_artifacts:
        artifacts.extend(extra_artifacts)
    doc: dict = {"project": {"id": "p", "name": "p"}}
    if not omit_schema:
        doc["schema_version"] = schema
    doc["runs"] = runs if runs is not None else [{"id": "run-a", "name": "run-a"}]
    doc["artifacts"] = artifacts
    doc["results"] = []
    doc["evidence"] = []
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    return root


def _result(
    *,
    ident: str = "res",
    value: object = 0.9,
    locator: object = None,
    artifact_id: str | None = "metrics",
    run_id: str = "run-a",
    name: str = "metric",
    include_value: bool = True,
) -> dict:
    entry = {"id": ident, "run_id": run_id, "name": name}
    if include_value:
        entry["value"] = value
    if artifact_id is not None:
        entry["artifact_id"] = artifact_id
    if locator is not None:
        entry["locator"] = locator
    return entry


def _locator(line: int = 1, pointer: str = "/val") -> dict:
    return {"kind": "jsonl", "line": line, "pointer": pointer}


def _write_batch(root: Path, payload: dict, name: str = "batch.json") -> str:
    path = root / name
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return str(path)


def _run(main_fn, argv, capsys):
    capsys.readouterr()
    code = main_fn(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _assert_routes_same(argv, capsys):
    legacy = _run(main, argv, capsys)
    wrapped = _run(flagmark_main, ["experiment", *argv], capsys)
    assert legacy[0] == wrapped[0]
    assert legacy[1].encode("utf-8") == wrapped[1].encode("utf-8")
    assert legacy[2].encode("utf-8") == wrapped[2].encode("utf-8")
    return legacy


def _assert_refusal(
    root: Path,
    batch_path: str,
    message: str,
    capsys,
    *,
    forbidden: tuple[str, ...] = (),
):
    before = _snapshot(root)
    outputs = {}
    for extra in ((), ("--json",)):
        code, out, err = _assert_routes_same(
            ["author-batch", str(root), "--file", batch_path, *extra], capsys
        )
        assert (code, err) == (2, "")
        assert "pydantic.dev" not in out
        assert "pydantic" not in out.lower()
        assert "input_value" not in out
        assert "Traceback" not in out
        for token in forbidden:
            assert token not in out
        assert _snapshot(root) == before
        outputs[extra] = out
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


def _assert_no_backup_or_temp(root: Path) -> None:
    names = [path.name for path in root.iterdir()]
    assert not any(".bak" in name for name in names)
    assert not any(name.endswith(".tmp") or name.startswith(f".{MANIFEST}.") for name in names)


# ---------------------------------------------------------------------------
# Accepted paths, schema eligibility and canonical output
# ---------------------------------------------------------------------------


def _pointer_baseline_batch() -> dict:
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
                    "notes": "derived",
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


def test_pointer_batch_manifest_and_refusal_bytes_match_pre_q15_baseline(
    tmp_path: Path, capsys
):
    """Pointer bytes and messages stay at base 37c614b9."""
    root = tmp_path / "exp"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "summary.json").write_text(
        json.dumps(
            {"metrics": {"accuracy": 0.75, "loss": 0.25}, "decision": "A1"},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "docs" / "report.md").write_text("report\n", encoding="utf-8", newline="\n")
    initial = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [],
    }
    (root / MANIFEST).write_text(
        json.dumps(initial, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    initial_bytes = (root / MANIFEST).read_bytes()
    batch_path = _write_batch(root, _pointer_baseline_batch())
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    authored = (root / MANIFEST).read_bytes()
    assert len(authored) == 1742
    assert (
        hashlib.sha256(authored).hexdigest()
        == "ef5c8fe1328cf480ee733f521785c2f63eca0f6b62e280229c409c178c1f0ae4"
    )
    assert (root / (MANIFEST + ".bak")).read_bytes() == initial_bytes

    bad_root = tmp_path / "bad"
    shutil.copytree(root / "docs", bad_root / "docs")
    (bad_root / MANIFEST).write_bytes(initial_bytes)
    bad_batch = _pointer_baseline_batch()
    bad_batch["results"][0]["value"] = 0.9
    bad_path = _write_batch(bad_root, bad_batch, "bad.json")
    message = (
        "result 'accuracy' records 0.9 but artifact 'docs/summary.json' at "
        "locator '/metrics/accuracy' contains 0.75"
    )
    _assert_refusal(bad_root, bad_path, message, capsys)


def test_jsonl_batch_adds_new_artifact_run_results_and_claim(tmp_path: Path, capsys):
    root = _jsonl_root(tmp_path, existing=False, runs=[])
    batch = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "run-a", "name": "training run"}],
        "artifacts": [{"id": "metrics", "path": "metrics.jsonl", "kind": "metrics"}],
        "results": [
            _result(
                ident="val",
                name="val",
                value=0.9,
                locator={"pointer": "/val", "kind": "jsonl", "line": 1},
            ),
            _result(
                ident="loss",
                name="train_loss",
                value=2.5,
                locator={"line": 1, "pointer": "/train_loss", "kind": "jsonl"},
            ),
        ],
        "evidence": [
            {
                "id": "claim-a",
                "claim": "Line 1 records val 0.9 and train_loss 2.5.",
                "supports": ["loss", "val"],
                "contradicts": [],
            }
        ],
    }
    batch_path = _write_batch(root, batch)
    before = (root / MANIFEST).read_bytes()
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--dry-run", "--json"], capsys
    )
    assert (code, err) == (0, "")
    dry = json.loads(out)
    assert dry["changed"] == {
        "runs": 1, "artifacts": 1, "results": 2, "evidence": 1, "relationships": 0,
    }
    assert dry["backup"] is None
    assert (root / MANIFEST).read_bytes() == before

    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path], capsys
    )
    assert (code, err) == (0, "")
    assert "Added 5 entities" in out
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert [r["id"] for r in manifest["results"]] == ["loss", "val"]
    for result in manifest["results"]:
        assert list(result["locator"]) == ["kind", "line", "pointer"]
        assert result["locator"]["line"] == 1
    assert (root / (MANIFEST + ".bak")).read_bytes() == before
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    assurance = json.loads(capsys.readouterr().out)
    assert assurance["summary"]["results_value_verified"] == 2
    assert assurance["summary"]["artifacts_byte_verified"] == 1


@pytest.mark.parametrize(
    "schema", ["0.3", "0.4", "0.5", "0.6", "0.7", "0.8", "0.9", "0.10", "0.11"]
)
def test_jsonl_locator_is_accepted_on_schema_0_3_through_0_11(
    tmp_path: Path, capsys, schema: str
):
    root = _jsonl_root(tmp_path, schema=schema)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == schema
    assert manifest["results"][0]["locator"] == {
        "kind": "jsonl",
        "line": 1,
        "pointer": "/val",
    }
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "schema,declared",
    [
        pytest.param("0.1", "0.1", id="0.1"),
        pytest.param("0.2", "0.2", id="0.2"),
        pytest.param(None, "0.1", id="omitted"),
    ],
)
def test_jsonl_locator_schema_ineligible_refuses_with_migration_hint(
    tmp_path: Path, capsys, schema, declared
):
    root = _jsonl_root(
        tmp_path,
        schema=schema,
        omit_schema=schema is None,
    )
    locator = {
        "kind": "jsonl",
        "line": 1,
        "pointer": "/val",
        "CANARY_EXTRA_9f": "CANARY_VALUE_9f",
    }
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=locator)]}
    )
    message = (
        "results[0].locator requires schema_version 0.3 or later for a jsonl "
        f"locator object; this manifest declares schema {declared}. Run "
        "'migrate PATH --to 0.3' and retry."
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_EXTRA_9f", "CANARY_VALUE_9f", str(root)),
    )
    _assert_no_backup_or_temp(root)


@pytest.mark.parametrize(
    "schema,locator",
    [
        pytest.param(
            "0.4",
            {"kind": "csv-cell", "row": 1, "column": 1, "header": "prose"},
            id="csv-cell-0.4",
        ),
        pytest.param(
            "0.4",
            {"kind": "csv-cell", "row": 1, "column": 1, "header": "prose", "x": "CANARY"},
            id="csv-cell-extra",
        ),
        pytest.param(
            "0.5",
            {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0},
            id="tensorboard-0.5",
        ),
        pytest.param(
            "0.11",
            {"kind": "tensorboard-image", "tag": "img", "step": 1, "occurrence": 0},
            id="tensorboard-0.11",
        ),
        pytest.param("0.3", {"kind": "unknown-CANARY"}, id="unknown-kind"),
        pytest.param("0.3", {}, id="missing-kind"),
        pytest.param("0.3", {"kind": 5}, id="non-string-kind"),
        pytest.param("0.3", 5, id="int-locator"),
        pytest.param("0.3", ["/val"], id="list-locator"),
        pytest.param("0.3", True, id="bool-locator"),
    ],
)
def test_unsupported_structured_locator_kinds_are_refused(
    tmp_path: Path, capsys, schema: str, locator
):
    root = _jsonl_root(tmp_path, schema=schema)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=locator)]}
    )
    _assert_refusal(
        root,
        batch_path,
        UNSUPPORTED_MESSAGE,
        capsys,
        forbidden=("CANARY", "csv-cell", "tensorboard", "/val", str(root)),
    )
    _assert_no_backup_or_temp(root)


@pytest.mark.parametrize(
    "locator,message",
    [
        pytest.param(
            {"kind": "jsonl", "line": 1, "pointer": "/val", "extra": "CANARY"},
            SHAPE_MESSAGE,
            id="extra-key",
        ),
        pytest.param({"kind": "jsonl", "pointer": "/val"}, SHAPE_MESSAGE, id="missing-line"),
        pytest.param({"kind": "jsonl", "line": 1}, SHAPE_MESSAGE, id="missing-pointer"),
        pytest.param({"kind": "jsonl", "line": "1", "pointer": "/val"}, LINE_MESSAGE, id="line-string"),
        pytest.param({"kind": "jsonl", "line": 1.0, "pointer": "/val"}, LINE_MESSAGE, id="line-float"),
        pytest.param({"kind": "jsonl", "line": True, "pointer": "/val"}, LINE_MESSAGE, id="line-bool"),
        pytest.param({"kind": "jsonl", "line": None, "pointer": "/val"}, LINE_MESSAGE, id="line-null"),
        pytest.param({"kind": "jsonl", "line": 0, "pointer": "/val"}, LINE_MESSAGE, id="line-zero"),
        pytest.param({"kind": "jsonl", "line": -1, "pointer": "/val"}, LINE_MESSAGE, id="line-negative"),
        pytest.param({"kind": "jsonl", "line": 2**63, "pointer": "/val"}, LINE_MESSAGE, id="line-overflow"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": 5}, POINTER_MESSAGE, id="pointer-int"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": None}, POINTER_MESSAGE, id="pointer-null"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": []}, POINTER_MESSAGE, id="pointer-list"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": {}}, POINTER_MESSAGE, id="pointer-object"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "CANARY_POINTER"}, POINTER_MESSAGE, id="pointer-leading-slash"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a~2b"}, POINTER_MESSAGE, id="pointer-bad-tilde"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a~"}, POINTER_MESSAGE, id="pointer-trailing-tilde"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a\nb"}, POINTER_MESSAGE, id="pointer-lf"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a\rb"}, POINTER_MESSAGE, id="pointer-cr"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a\u2028b"}, POINTER_MESSAGE, id="pointer-u2028"),
        pytest.param({"kind": "jsonl", "line": 1, "pointer": "/a\u2029b"}, POINTER_MESSAGE, id="pointer-u2029"),
    ],
)
def test_jsonl_locator_shape_and_field_refusals(tmp_path: Path, capsys, locator, message):
    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=locator)]}
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY", "~2b", "a~", str(root)),
    )
    _assert_no_backup_or_temp(root)


@pytest.mark.parametrize(
    "value",
    [
        {"nested": "CANARY_VALUE"},
        [1, 2, "CANARY_VALUE"],
    ],
)
def test_jsonl_recorded_container_value_is_refused_at_normalisation(
    tmp_path: Path, capsys, value
):
    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=value, locator=_locator())],
        },
    )
    _assert_refusal(
        root,
        batch_path,
        VALUE_TYPE_MESSAGE,
        capsys,
        forbidden=("CANARY_VALUE", str(root)),
    )


@pytest.mark.parametrize(
    "content,locator,value,reason",
    [
        pytest.param(
            b'{"val": 0.9}\n',
            {"kind": "jsonl", "line": 2, "pointer": "/val"},
            0.9,
            "was not found in source artifact",
            id="line-out-of-range",
        ),
        pytest.param(
            b'{"val": 0.9}\n\n',
            {"kind": "jsonl", "line": 2, "pointer": "/val"},
            0.9,
            "was not found in source artifact",
            id="blank-line",
        ),
        pytest.param(
            b"not json CANARY_SOURCE\n",
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            0.9,
            "could not be read under the strict profile",
            id="malformed-selected-line",
        ),
        pytest.param(
            b'{"val": 1}\x00\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "could not be read under the strict profile",
            id="nul-byte",
        ),
        pytest.param(
            b'{"other": 1}\r{"val": 1}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/other"},
            1,
            "could not be read under the strict profile",
            id="bare-cr-file-wide",
        ),
        pytest.param(
            b'{"val": "\xff"}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            "x",
            "could not be read under the strict profile",
            id="invalid-utf8",
        ),
        pytest.param(
            b'{"val": 1, "val": 2}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "could not be read under the strict profile",
            id="duplicate-key",
        ),
        pytest.param(
            b"[" * 65 + b"]" * 65 + b"\n",
            {"kind": "jsonl", "line": 1, "pointer": ""},
            None,
            "could not be read under the strict profile",
            id="nesting-depth",
        ),
        pytest.param(
            b'{"val": ' + b"9" * 513 + b"}\n",
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            9,
            "could not be read under the strict profile",
            id="integer-digits",
        ),
        pytest.param(
            b'{"val": 1e999}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "could not be read under the strict profile",
            id="number-overflow",
        ),
        pytest.param(
            b'{"val": 1e-999}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "could not be read under the strict profile",
            id="number-underflow",
        ),
        pytest.param(
            b'{"val": 0.9}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/missing"},
            0.9,
            "was not found in source artifact",
            id="pointer-missing",
        ),
        pytest.param(
            b'{"arr": [1, 2]}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/arr"},
            1,
            "selects an unsupported value",
            id="pointer-container-array",
        ),
        pytest.param(
            b'{"obj": {"x": 1}}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/obj"},
            1,
            "selects an unsupported value",
            id="pointer-container-object",
        ),
        pytest.param(
            b'{"val": 0.9}\n',
            {"kind": "jsonl", "line": 1, "pointer": ""},
            0.9,
            "selects an unsupported value",
            id="empty-pointer-non-scalar-line",
        ),
        pytest.param(
            b'{"val": "CANARY_SOURCE_VALUE_9f"}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            "other",
            "does not match the recorded value",
            id="string-value-mismatch",
        ),
        pytest.param(
            b'{"val": 1}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            True,
            "does not match the recorded value",
            id="recorded-bool-source-int",
        ),
        pytest.param(
            b'{"val": true}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "does not match the recorded value",
            id="recorded-int-source-bool",
        ),
        pytest.param(
            b'{"val": "1"}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            1,
            "does not match the recorded value",
            id="recorded-int-source-string",
        ),
        pytest.param(
            b'{"val": null}\n',
            {"kind": "jsonl", "line": 1, "pointer": "/val"},
            0,
            "does not match the recorded value",
            id="recorded-int-source-null",
        ),
    ],
)
def test_jsonl_source_profile_selection_and_comparison_refusals(
    tmp_path: Path, capsys, content, locator, value, reason
):
    root = _jsonl_root(tmp_path, content)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=value, locator=locator)],
        },
    )
    line = locator["line"]
    pointer = locator["pointer"]
    display = f"jsonl:{line}#{pointer}"
    if "strict profile" in reason:
        message = (
            f"result 'res' locator {display} could not be read under the strict "
            "profile in source artifact 'metrics'"
        )
    elif "was not found" in reason:
        message = (
            f"result 'res' locator {display} was not found in source artifact 'metrics'"
        )
    elif "unsupported value" in reason:
        message = (
            f"result 'res' locator {display} selects an unsupported value in "
            "source artifact 'metrics'"
        )
    else:
        message = (
            f"result 'res' locator {display} does not match the recorded value "
            "in source artifact 'metrics'"
        )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_SOURCE", "CANARY_SOURCE_VALUE_9f", str(root)),
    )
    _assert_no_backup_or_temp(root)


def test_jsonl_line_over_one_mib_is_refused_as_strict_profile(tmp_path: Path, capsys):
    content = b'{"val": "' + b"x" * (1024 * 1024) + b'"}\n'
    root = _jsonl_root(tmp_path, content)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(value="x", locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val could not be read under the strict "
        "profile in source artifact 'metrics'"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_jsonl_source_file_over_batch_read_cap_reports_over_cap(tmp_path: Path, capsys, monkeypatch):
    monkeypatch.setattr(batch_authoring, "MAX_JSON_BYTES", 10)
    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (over-cap)"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_jsonl_accepted_scalars_pointer_escapes_bom_crlf_and_unterminated_line(
    tmp_path: Path, capsys
):
    content = (
        b'\xef\xbb\xbf{"v": null, "t": true, "i": 7, "n": 0.3, "s": "ok",'
        b' "a/b": 1, "m~n": 2}\r\n'
        b"not json\r\n"
        b'{"v": 5}'
    )
    root = _jsonl_root(tmp_path, content)
    results = [
        _result(ident="null-value", name="null_value", value=None, locator=_locator(1, "/v")),
        _result(ident="bool-value", name="bool_value", value=True, locator=_locator(1, "/t")),
        _result(ident="int-value", name="int_value", value=7, locator=_locator(1, "/i")),
        _result(ident="float-tolerance", name="float_tolerance", value=0.30000000000000004, locator=_locator(1, "/n")),
        _result(ident="string-value", name="string_value", value="ok", locator=_locator(1, "/s")),
        _result(ident="slash-key", name="slash_key", value=1, locator=_locator(1, "/a~1b")),
        _result(ident="tilde-key", name="tilde_key", value=2, locator=_locator(1, "/m~0n")),
        _result(ident="unterminated-line", name="unterminated_line", value=5, locator=_locator(3, "/v")),
    ]
    batch_path = _write_batch(root, {"format": BATCH_FORMAT, "results": results})
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert [entry["id"] for entry in manifest["results"]] == sorted(
        [entry["id"] for entry in results]
    )
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


def test_jsonl_empty_pointer_selects_scalar_line_and_uppercase_extension(
    tmp_path: Path, capsys
):
    root = _jsonl_root(
        tmp_path,
        b"42\n",
        filename="METRICS.JSONL",
        artifact_path="METRICS.JSONL",
    )
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=42, locator=_locator(1, ""))],
        },
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


@pytest.mark.parametrize("omit", [True, False])
def test_jsonl_omitted_value_is_null_like_and_preserved(
    tmp_path: Path, capsys, omit: bool
):
    root = _jsonl_root(tmp_path, b'{"val": null}\n{"val": 1}\n')
    result_entry = _result(
        value=None,
        locator=_locator(1, "/val"),
        include_value=not omit,
    )
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [result_entry]}
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    stored = manifest["results"][0]
    if omit:
        assert "value" not in stored
    else:
        assert stored["value"] is None
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()

    # An omitted value on a non-null selection is a fixed value mismatch.
    root2 = _jsonl_root(tmp_path / "second", b'{"val": 1}\n')
    batch2 = _write_batch(
        root2,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(value=None, locator=_locator(1, "/val"), include_value=False)
            ],
        },
    )
    message = (
        "result 'res' locator jsonl:1#/val does not match the recorded value "
        "in source artifact 'metrics'"
    )
    _assert_refusal(root2, batch2, message, capsys)


# ---------------------------------------------------------------------------
# Source artifact state, extension, ownership and caps
# ---------------------------------------------------------------------------


def test_jsonl_missing_source_and_directory_states(tmp_path: Path, capsys):
    root = _jsonl_root(tmp_path / "missing", write_source=False)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (missing)"
    )
    _assert_refusal(root, batch_path, message, capsys, forbidden=(str(root),))

    directory_root = _jsonl_root(tmp_path / "directory", artifact_type="directory")
    batch_path = _write_batch(
        directory_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]},
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (directory)"
    )
    _assert_refusal(directory_root, batch_path, message, capsys)


def test_jsonl_volatile_digestless_and_changed_sources_are_refused(
    tmp_path: Path, capsys
):
    volatile_root = _jsonl_root(tmp_path / "volatile", volatile=True)
    batch_path = _write_batch(
        volatile_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]},
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (volatile)"
    )
    _assert_refusal(volatile_root, batch_path, message, capsys)

    digestless = _jsonl_root(tmp_path / "digestless", include_digest=False)
    batch_path = _write_batch(
        digestless, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "artifact 'metrics' has no recorded sha256; a locator needs a recorded "
        "digest to verify its value"
    )
    _assert_refusal(digestless, batch_path, message, capsys)

    changed = _jsonl_root(tmp_path / "changed")
    (changed / "metrics.jsonl").write_bytes(
        b'{"val": "CANARY_CHANGED_SOURCE"}\n'
    )
    batch_path = _write_batch(
        changed, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "artifact 'metrics' bytes do not match its recorded sha256; run rehash "
        "or restore it before adding results"
    )
    _assert_refusal(
        changed,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_CHANGED_SOURCE",),
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink and permission shapes")
def test_jsonl_symlink_path_escape_and_unreadable_sources_are_refused(
    tmp_path: Path, capsys
):
    outside = tmp_path / "outside_9f"
    outside.mkdir()
    data = b'{"val": "CANARY_OUTSIDE_9f"}\n'
    (outside / "metrics.jsonl").write_bytes(data)

    # A symlinked parent directory.
    parent_root = _jsonl_root(
        tmp_path / "parent",
        data,
        existing=False,
        write_source=False,
    )
    (parent_root / "alias").symlink_to(outside, target_is_directory=True)
    parent_root_doc = json.loads((parent_root / MANIFEST).read_text(encoding="utf-8"))
    parent_root_doc["artifacts"] = [
        _artifact(data, path="alias/metrics.jsonl")
    ]
    (parent_root / MANIFEST).write_text(dump_raw(parent_root_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        parent_root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (symlinked-parent)"
    )
    _assert_refusal(
        parent_root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_OUTSIDE_9f", str(tmp_path)),
    )

    # An escaping leaf symlink.
    leaf_root = _jsonl_root(
        tmp_path / "leaf", data, existing=False, write_source=False
    )
    (leaf_root / "metrics.jsonl").symlink_to(outside / "metrics.jsonl")
    leaf_doc = json.loads((leaf_root / MANIFEST).read_text(encoding="utf-8"))
    leaf_doc["artifacts"] = [_artifact(data)]
    (leaf_root / MANIFEST).write_text(dump_raw(leaf_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        leaf_root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (escapes-root)"
    )
    _assert_refusal(leaf_root, batch_path, message, capsys)

    # A manifest-relative spelling that climbs out of the folder.
    escape_root = _jsonl_root(
        tmp_path / "escape", data, existing=False, write_source=False
    )
    escape_doc = json.loads((escape_root / MANIFEST).read_text(encoding="utf-8"))
    escape_doc["artifacts"] = [
        _artifact(data, path="../outside_9f/metrics.jsonl")
    ]
    (escape_root / MANIFEST).write_text(dump_raw(escape_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        escape_root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (refused-path)"
    )
    _assert_refusal(escape_root, batch_path, message, capsys)

    # A host-absolute spelling outside the folder.
    absolute_root = _jsonl_root(
        tmp_path / "absolute", data, existing=False, write_source=False
    )
    absolute_doc = json.loads((absolute_root / MANIFEST).read_text(encoding="utf-8"))
    absolute_doc["artifacts"] = [
        _artifact(data, path=str(outside / "metrics.jsonl"))
    ]
    (absolute_root / MANIFEST).write_text(dump_raw(absolute_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        absolute_root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (escapes-root)"
    )
    _assert_refusal(
        absolute_root,
        batch_path,
        message,
        capsys,
        forbidden=(str(tmp_path), "outside_9f"),
    )

    if os.geteuid() != 0:
        unreadable = _jsonl_root(tmp_path / "unreadable")
        (unreadable / "metrics.jsonl").chmod(0)
        try:
            batch_path = _write_batch(
                unreadable,
                {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]},
            )
            message = (
                "result 'res' locator jsonl:1#/val source artifact 'metrics' "
                "could not be used (unreadable)"
            )
            _assert_refusal(unreadable, batch_path, message, capsys)
        finally:
            (unreadable / "metrics.jsonl").chmod(0o600)


def test_jsonl_stale_or_protected_reader_state_is_reported_safely(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence.checks.files import SnapshotRead

    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    monkeypatch.setattr(
        batch_authoring,
        "_read_snapshot_parts",
        lambda *args, **kwargs: SnapshotRead("changed"),
    )
    message = (
        "result 'res' locator jsonl:1#/val source artifact 'metrics' could not "
        "be used (changed)"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_jsonl_extension_mismatch_is_refused(tmp_path: Path, capsys):
    root = _jsonl_root(
        tmp_path,
        b'{"val": 0.9}\n',
        filename="metrics.json",
        artifact_path="metrics.json",
    )
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    message = (
        "result 'res' locator jsonl:1#/val needs a .jsonl artifact "
        "(artifact 'metrics')"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_jsonl_ownership_conflict_is_fixed_and_redacted(tmp_path: Path, capsys):
    root = _jsonl_root(
        tmp_path,
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
        run_id="run-b",
    )
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(locator=_locator(), run_id="run-a")],
        },
    )
    message = (
        "result 'res' run_id 'run-a' conflicts with artifact 'metrics' run_id "
        "'run-b'"
    )
    _assert_refusal(root, batch_path, message, capsys)

    new_artifact_root = _jsonl_root(
        tmp_path / "new-artifact",
        existing=False,
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
    )
    new_artifact_batch = _write_batch(
        new_artifact_root,
        {
            "format": BATCH_FORMAT,
            "artifacts": [
                {"id": "metrics", "path": "metrics.jsonl", "run_id": "run-b"}
            ],
            "results": [_result(locator=_locator(), run_id="run-a")],
        },
    )
    _assert_refusal(new_artifact_root, new_artifact_batch, message, capsys)

    existing_result_root = _jsonl_root(
        tmp_path / "existing-result",
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
        run_id="run-b",
    )
    doc = json.loads((existing_result_root / MANIFEST).read_text(encoding="utf-8"))
    doc["results"] = [_result(locator=_locator(), run_id="run-a")]
    (existing_result_root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    existing_result_batch = _write_batch(
        existing_result_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_locator(), run_id="run-a")]},
    )
    _assert_refusal(existing_result_root, existing_result_batch, message, capsys)

    long_id = "r" * 5000
    redacted_root = _jsonl_root(
        tmp_path / "redacted",
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
        run_id="run-b",
    )
    redacted_batch = _write_batch(
        redacted_root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(ident=long_id, locator=_locator(), run_id="run-a")],
        },
    )
    message = (
        "result '<redacted-id>' run_id 'run-a' conflicts with artifact "
        "'metrics' run_id 'run-b'"
    )
    outputs = _assert_refusal(
        redacted_root,
        redacted_batch,
        message,
        capsys,
        forbidden=(long_id, "r" * 65),
    )
    assert len(outputs[()].encode("utf-8")) < 512


def test_candidate_csv_cell_cap_check_is_scoped_to_added_csv_cell_results(
    tmp_path: Path, capsys, monkeypatch
):
    csv_data = b"a,b\n1,2\n"
    json_data = b'{"val": 0.5}\n'
    jsonl_data = b'{"val": 0.5}\n'
    root = _make_root(
        tmp_path,
        schema="0.4",
        files={"data.csv": csv_data, "summary.json": json_data, "metrics.jsonl": jsonl_data},
        artifacts=[
            _artifact(csv_data, artifact_id="csv", path="data.csv"),
            _artifact(json_data, artifact_id="summary", path="summary.json"),
            _artifact(jsonl_data, artifact_id="metrics", path="metrics.jsonl"),
        ],
        results=[
            {
                "id": "cell-a",
                "run_id": "run-a",
                "name": "a",
                "value": 1,
                "artifact_id": "csv",
                "locator": {"kind": "csv-cell", "row": 1, "column": 1, "header": "a"},
            },
            {
                "id": "cell-b",
                "run_id": "run-a",
                "name": "b",
                "value": 2,
                "artifact_id": "csv",
                "locator": {"kind": "csv-cell", "row": 1, "column": 2, "header": "b"},
            },
        ],
    )
    monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", 1)
    loaded = load_manifest(root)
    assert checks._csv_cell_cap(loaded.manifest)[0] is True

    pointer_batch = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    ident="pointer-result",
                    value=0.5,
                    artifact_id="summary",
                    locator="/val",
                )
            ],
        },
        "pointer.json",
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", pointer_batch], capsys)
    assert (code, err) == (0, "")

    jsonl_batch = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(ident="jsonl-result", value=0.5, locator=_locator())],
        },
        "jsonl.json",
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", jsonl_batch], capsys)
    assert (code, err) == (0, "")

    loaded = load_manifest(root)
    manifest = loaded.manifest
    assert batch_authoring._candidate_manifest_cap_error(
        manifest, [{"locator": {"kind": "csv-cell"}}]
    ) == (
        "the resulting manifest would exceed the csv-cell verification limit "
        "(10,000 entries or 16 MiB of header metadata)"
    )
    assert batch_authoring._candidate_manifest_cap_error(
        manifest, [{"locator": {"kind": "jsonl"}}]
    ) is None
    assert batch_authoring._candidate_manifest_cap_error(
        manifest, [{"locator": "/val"}]
    ) is None


# ---------------------------------------------------------------------------
# Reader reuse, idempotence, atomicity, stale/lock/backup and redaction
# ---------------------------------------------------------------------------


def test_jsonl_batch_uses_one_protected_read_and_one_reader_per_artifact(
    tmp_path: Path, capsys, monkeypatch
):
    content = b'{"val": 1}\n{"val": 2}\n{"val": 3}\n'
    root = _jsonl_root(tmp_path, content)
    real_read = batch_authoring._read_snapshot_parts
    reads = []

    def counting_read(current_root, parts, **kwargs):
        reads.append(tuple(parts) if parts is not None else None)
        return real_read(current_root, parts, **kwargs)

    monkeypatch.setattr(batch_authoring, "_read_snapshot_parts", counting_read)

    real_values = batch_authoring._LocatorValues
    created = []
    requested = []

    class CountingValues(real_values):
        def __init__(self, data):
            super().__init__(data)
            created.append(self)

        def request_lines(self, lines):
            requested.append(list(lines))
            return super().request_lines(lines)

    monkeypatch.setattr(batch_authoring, "_LocatorValues", CountingValues)
    results = [
        _result(ident=f"r{line}", value=line, locator=_locator(line, "/val"))
        for line in (3, 1, 2)
    ]
    batch_path = _write_batch(root, {"format": BATCH_FORMAT, "results": results})
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert reads == [("metrics.jsonl",)]
    assert len(created) == 1
    assert len(requested) == 1
    assert sorted(requested[0]) == [1, 2, 3]


def test_jsonl_batch_new_artifact_is_read_once_for_multiple_results(
    tmp_path: Path, capsys, monkeypatch
):
    content = b'{"val": 1}\n{"val": 2}\n'
    root = _jsonl_root(tmp_path, content, existing=False)
    real_read = batch_authoring._read_snapshot_parts
    reads = []

    def counting_read(current_root, parts, **kwargs):
        reads.append(tuple(parts) if parts is not None else None)
        return real_read(current_root, parts, **kwargs)

    monkeypatch.setattr(batch_authoring, "_read_snapshot_parts", counting_read)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "artifacts": [{"id": "metrics", "path": "metrics.jsonl"}],
            "results": [
                _result(ident="r1", value=1, locator=_locator(1, "/val")),
                _result(ident="r2", value=2, locator=_locator(2, "/val")),
            ],
        },
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert reads == [("metrics.jsonl",)]


def test_jsonl_unchanged_batch_is_noop_and_revalidates_source(tmp_path: Path, capsys):
    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    manifest_before = (root / MANIFEST).read_bytes()
    backup_before = (root / (MANIFEST + ".bak")).read_bytes()

    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["written"] is False
    assert payload["unchanged"]["results"] == 1
    assert payload["backup"] is None
    assert (root / MANIFEST).read_bytes() == manifest_before
    assert (root / (MANIFEST + ".bak")).read_bytes() == backup_before

    (root / "metrics.jsonl").write_bytes(b'{"val": "CANARY_CHANGED"}\n')
    message = (
        "artifact 'metrics' bytes do not match its recorded sha256; run rehash "
        "or restore it before adding results"
    )
    _assert_refusal(root, batch_path, message, capsys, forbidden=("CANARY_CHANGED",))


def test_jsonl_unchanged_result_revalidates_locator_even_when_digest_matches(
    tmp_path: Path, capsys
):
    malformed = b"not json CANARY_UNCHANGED\n"
    root = _jsonl_root(tmp_path, malformed)
    result_entry = _result(locator=_locator())
    doc = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    doc["results"] = [result_entry]
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [result_entry]}
    )
    message = (
        "result 'res' locator jsonl:1#/val could not be read under the strict "
        "profile in source artifact 'metrics'"
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_UNCHANGED",),
    )


def test_jsonl_batch_q03_fixture_acceptance_drift_and_rehash_refusal(
    tmp_path: Path, capsys
):
    root = tmp_path / "exp"
    shutil.copytree(DOGFOOD, root)
    (root / MANIFEST).unlink()
    code, _, err = _run(main, ["init", str(root)], capsys)
    assert (code, err) == (0, "")
    code, _, err = _run(main, ["migrate", str(root), "--to", "0.3"], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "0.3"
    history = {
        entry["path"]: entry["id"]
        for entry in manifest["artifacts"]
        if entry["path"].endswith("history.jsonl")
    }
    job0 = history["multirun/2026-10-25/18-12-38/0/history.jsonl"]
    job1 = history["multirun/2026-10-25/18-12-38/1/history.jsonl"]
    batch = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "job0", "name": "job 0"}, {"id": "job1", "name": "job 1"}],
        "results": [
            _result(ident="j0-epoch", name="epoch", value=40, artifact_id=job0, run_id="job0", locator=_locator(40, "/epoch")),
            _result(ident="j0-loss", name="train_loss", value=1401.255402, artifact_id=job0, run_id="job0", locator=_locator(40, "/train_loss")),
            _result(ident="j0-rmse", name="val_rmse", value=44.983173, artifact_id=job0, run_id="job0", locator=_locator(40, "/val_rmse")),
            _result(ident="j1-epoch", name="epoch", value=40, artifact_id=job1, run_id="job1", locator=_locator(40, "/epoch")),
            _result(ident="j1-loss", name="train_loss", value=1318.09612, artifact_id=job1, run_id="job1", locator=_locator(40, "/train_loss")),
            _result(ident="j1-rmse", name="val_rmse", value=44.61998, artifact_id=job1, run_id="job1", locator=_locator(40, "/val_rmse")),
        ],
        "evidence": [
            {
                "id": "claim-job0",
                "claim": "Job 0 line 40 records epoch, train_loss and val_rmse.",
                "supports": ["j0-epoch", "j0-loss", "j0-rmse"],
                "contradicts": [],
            },
            {
                "id": "claim-job1",
                "claim": "Job 1 line 40 records epoch, train_loss and val_rmse.",
                "supports": ["j1-epoch", "j1-loss", "j1-rmse"],
                "contradicts": [],
            },
        ],
    }
    batch_path = _write_batch(root, batch)
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--dry-run", "--json"], capsys
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["changed"] == {
        "runs": 2, "artifacts": 0, "results": 6, "evidence": 2, "relationships": 0,
    }
    code, out, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert "Added 10 entities" in out
    authored_bytes = (root / MANIFEST).read_bytes()
    backup_bytes = (root / (MANIFEST + ".bak.2")).read_bytes()
    manifest = json.loads(authored_bytes)
    assert len(manifest["results"]) == 6
    assert len(manifest["evidence"]) == 2
    assert all(list(r["locator"]) == ["kind", "line", "pointer"] for r in manifest["results"])
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    assurance = json.loads(capsys.readouterr().out)
    assert assurance["summary"]["results_value_verified"] == 6
    assert assurance["summary"]["artifacts_byte_verified"] == 34

    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["written"] is False
    assert payload["unchanged"]["results"] == 6
    assert payload["unchanged"]["evidence"] == 2
    assert payload["unchanged"]["runs"] == 2
    assert (root / MANIFEST).read_bytes() == authored_bytes
    assert (root / (MANIFEST + ".bak.2")).read_bytes() == backup_bytes

    history_file = root / "multirun/2026-10-25/18-12-38/1/history.jsonl"
    original = history_file.read_bytes()
    history_file.write_bytes(original.replace(b'"val_rmse": 44.61998', b'"val_rmse": 44.61997'))
    code, out, err = _run(main, ["validate", str(root), "--strict", "--json"], capsys)
    assert (code, err) == (1, "")
    findings = json.loads(out)["findings"]
    assert [(f["code"], f["subject"]) for f in findings] == [
        ("hash-mismatch", job1),
        ("result-value-mismatch", "j1-rmse"),
        ("claim-at-risk", "claim-job1"),
    ]
    history_file.write_bytes(original)
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()

    code, out, err = _run(main, ["rehash", str(root), "--all", "--dry-run"], capsys)
    assert (code, err) == (2, "")
    assert "LOCATOR_REFRESH_UNSUPPORTED" in out
    assert (root / MANIFEST).read_bytes() == authored_bytes


def test_jsonl_stale_manifest_and_lock_contention_write_nothing(
    tmp_path: Path, capsys, monkeypatch
):
    root = _jsonl_root(tmp_path / "stale")
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    original_plan = batch_authoring.plan_batch

    def racing_plan(loaded, raw, payload):
        plan = original_plan(loaded, raw, payload)
        (root / MANIFEST).write_text('{"changed": true}\n', encoding="utf-8", newline="\n")
        return plan

    monkeypatch.setattr(batch_authoring, "plan_batch", racing_plan)
    code, out, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (2, "")
    assert "Manifest changed since it was loaded" in out
    assert (root / MANIFEST).read_bytes() == b'{"changed": true}\n'
    assert not (root / (MANIFEST + ".bak")).exists()
    monkeypatch.setattr(batch_authoring, "plan_batch", original_plan)

    if sys.platform.startswith("linux"):
        pytest.importorskip("fcntl")
        from runevidence.directory_publication import builtin_writer_admission_lock

        locked = _jsonl_root(tmp_path / "locked")
        batch_path = _write_batch(
            locked, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
        )
        before = (locked / MANIFEST).read_bytes()
        with builtin_writer_admission_lock(locked):
            code, out, err = _run(
                main, ["author-batch", str(locked), "--file", batch_path], capsys
            )
            assert (code, err) == (2, "")
            assert "ERROR (BUSY)" in out
            assert (locked / MANIFEST).read_bytes() == before
            assert not (locked / (MANIFEST + ".bak")).exists()
            code, _, err = _run(
                main,
                ["author-batch", str(locked), "--file", batch_path, "--dry-run"],
                capsys,
            )
            assert (code, err) == (0, "")
            assert (locked / MANIFEST).read_bytes() == before


def test_jsonl_staged_replacement_failure_names_backup_and_keeps_manifest(
    tmp_path: Path, capsys, monkeypatch
):
    import runevidence.cli as cli

    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    )
    before = (root / MANIFEST).read_bytes()

    def fail_save(*args, **kwargs):
        raise OSError("injected staged replacement failure")

    monkeypatch.setattr(cli, "save_raw", fail_save)
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (2, "")
    document = json.loads(out)
    assert document["format"] == BATCH_FORMAT
    assert document["ok"] is False
    assert document["exit_code"] == 2
    assert document["error"] == "injected staged replacement failure"
    backup = document["backup"]
    assert Path(backup).name == MANIFEST + ".bak"
    assert (root / MANIFEST).read_bytes() == before
    assert (root / (MANIFEST + ".bak")).read_bytes() == before


def test_jsonl_oversized_and_entry_capped_batch_preserve_manifest(
    tmp_path: Path, capsys
):
    root = _jsonl_root(tmp_path)
    before = (root / MANIFEST).read_bytes()

    big = root / "big.json"
    big.write_bytes(b'{"format":"' + b"x" * (4 * 1024 * 1024) + b'"}')
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", str(big)], capsys
    )
    assert (code, err) == (2, "")
    assert "larger than" in out
    assert (root / MANIFEST).read_bytes() == before
    _assert_no_backup_or_temp(root)

    many = {
        "format": BATCH_FORMAT,
        "runs": [{"id": f"r{i}", "name": "r"} for i in range(10_001)],
    }
    many_path = _write_batch(root, many, "many.json")
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", many_path], capsys
    )
    assert (code, err) == (2, "")
    assert "10000-entry limit" in out
    assert (root / MANIFEST).read_bytes() == before
    _assert_no_backup_or_temp(root)


def test_jsonl_malformed_batch_input_preserves_manifest(tmp_path: Path, capsys):
    root = _jsonl_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch = {"format": BATCH_FORMAT, "results": [_result(locator=_locator())]}
    cases = [
        (
            '{"format": "runevidence-author-batch-v1", "format": "x"}',
            "duplicate object key",
        ),
        (
            json.dumps(batch).replace('"value": 0.9', '"value": 1e400'),
            "non-finite",
        ),
    ]
    for index, (text, needle) in enumerate(cases):
        path = root / f"bad-{index}.json"
        path.write_text(text, encoding="utf-8", newline="\n")
        code, out, err = _run(
            main, ["author-batch", str(root), "--file", str(path)], capsys
        )
        assert (code, err) == (2, "")
        assert needle in out
        assert (root / MANIFEST).read_bytes() == before
        _assert_no_backup_or_temp(root)


def test_jsonl_redaction_bounds_and_omits_source_and_payload_canaries(
    tmp_path: Path, capsys
):
    parent = tmp_path / "Q15-CANARY-PATH-9f"
    parent.mkdir()
    root = _jsonl_root(
        parent,
        b'{"val": "CANARY_SOURCE_VALUE_9f"}\n',
    )
    long_pointer = "/" + "x" * 260 + "CANARY_LATE_POINTER_9f"
    long_result_id = "r" * 5000
    locator = {
        "kind": "jsonl",
        "line": 1,
        "pointer": long_pointer,
        "extra_canary": "CANARY_EXTRA_9f",
    }
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    ident=long_result_id,
                    value="other",
                    locator=locator,
                )
            ],
        },
    )
    # The extra key is a shape refusal; a separate mismatch exercise checks
    # bounded display and source-value privacy.
    before = _snapshot(root)
    code, out, err = _assert_routes_same(
        ["author-batch", str(root), "--file", batch_path], capsys
    )
    assert (code, err) == (2, "")
    assert (
        "results[0].locator must be a jsonl locator object with exactly the keys "
        "kind, line and pointer"
    ) in out
    for token in (
        str(parent),
        "Q15-CANARY-PATH-9f",
        "CANARY_SOURCE_VALUE_9f",
        "CANARY_EXTRA_9f",
        "CANARY_LATE_POINTER_9f",
        long_result_id,
    ):
        assert token not in out
    assert _snapshot(root) == before

    mismatch_batch = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    ident=long_result_id,
                    value="other",
                    locator={"kind": "jsonl", "line": 1, "pointer": long_pointer},
                )
            ],
        },
        "mismatch.json",
    )
    before = _snapshot(root)
    for extra in ((), ("--json",)):
        code, out, err = _assert_routes_same(
            ["author-batch", str(root), "--file", mismatch_batch, *extra], capsys
        )
        assert (code, err) == (2, "")
        assert "<redacted-id>" in out
        assert long_pointer not in out
        assert "CANARY_LATE_POINTER_9f" not in out
        assert "CANARY_SOURCE_VALUE_9f" not in out
        assert "Q15-CANARY-PATH-9f" not in out
        assert str(parent) not in out
        assert len(out.encode("utf-8")) < 1200
        assert _snapshot(root) == before


def test_jsonl_legacy_and_flagmark_success_routes_match_bytes_and_output(
    tmp_path: Path, capsys
):
    root = _jsonl_root(tmp_path)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident="val", value=0.9, locator=_locator(1, "/val")),
                _result(ident="label", value="ok", locator=_locator(1, "/label")),
            ],
        },
    )
    original_manifest = (root / MANIFEST).read_bytes()
    legacy = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    legacy_manifest = (root / MANIFEST).read_bytes()
    legacy_backup = (root / (MANIFEST + ".bak")).read_bytes()
    (root / MANIFEST).write_bytes(original_manifest)
    (root / (MANIFEST + ".bak")).unlink()

    wrapped = _run(
        flagmark_main,
        ["experiment", "author-batch", str(root), "--file", batch_path],
        capsys,
    )
    assert legacy[0] == wrapped[0] == 0
    assert legacy[1].encode("utf-8") == wrapped[1].encode("utf-8")
    assert legacy[2] == wrapped[2] == ""
    assert (root / MANIFEST).read_bytes() == legacy_manifest
    assert (root / (MANIFEST + ".bak")).read_bytes() == legacy_backup
