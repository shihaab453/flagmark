"""Author-batch CSV-cell locator objects: schema, source, value and atomicity.

Q16 accepts the existing ``{"kind": "csv-cell", "row": N, "column": M,
"header": "name"}`` locator object in ``author-batch`` on schema 0.4 through
0.11. Every refusal writes nothing, creates no backup and leaves no temporary
staging file. JSON-pointer and JSONL batch paths stay unchanged.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from runevidence import batch_authoring
from runevidence import checks
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.locator_profiles import MAX_FILE_BYTES
from runevidence.manifest import dump_raw, load_manifest
from runevidence.models import CsvCellLocator

MANIFEST = "runevidence.json"
BATCH_FORMAT = "runevidence-author-batch-v1"
REPO = Path(__file__).resolve().parents[1]
DOGFOOD = REPO / "examples" / "dogfood-mlp-sweep"
CSV = b"metric,val_rmse\nx,0.5\n"
UNSUPPORTED_MESSAGE = (
    "results[0].locator uses an unsupported locator kind; batch authoring "
    "accepts a JSON-pointer string locator, a jsonl locator object (schema "
    "0.3 or later), a csv-cell locator object (schema 0.4 or later), or null."
)
SHAPE_MESSAGE = (
    "results[0].locator must be a csv-cell locator object with exactly the keys "
    "kind, row, column and header"
)
ROW_MESSAGE = (
    "results[0].locator.row must be an integer from 1 to 9223372036854775807"
)
COLUMN_MESSAGE = (
    "results[0].locator.column must be an integer from 1 to 9223372036854775807"
)
HEADER_MESSAGE = (
    "results[0].locator.header must be a non-empty UTF-8 string of at most "
    "65536 code points"
)
VALUE_TYPE_MESSAGE = "results[0].value is not a supported scalar for this locator kind"
CAP_MESSAGE = (
    "the resulting manifest would exceed the csv-cell verification limit "
    "(10,000 entries or 16 MiB of header metadata)"
)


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
    schema: str | None = "0.4",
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
    artifact_id: str = "csv",
    path: str = "metrics.csv",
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


def _csv_root(
    tmp_path: Path,
    content: bytes = CSV,
    *,
    schema: str | None = "0.4",
    omit_schema: bool = False,
    existing: bool = True,
    include_digest: bool = True,
    volatile: bool = False,
    artifact_id: str = "csv",
    filename: str = "metrics.csv",
    artifact_path: str | None = None,
    run_id: str | None = None,
    artifact_type: str = "file",
    runs: list[dict] | None = None,
    write_source: bool = True,
    extra_artifacts: list[dict] | None = None,
    results: list[dict] | None = None,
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
    doc["results"] = results or []
    doc["evidence"] = []
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    return root


def _result(
    *,
    ident: str = "res",
    value: object = 0.5,
    locator: object = None,
    artifact_id: str | None = "csv",
    run_id: str = "run-a",
    name: str = "metric",
    include_value: bool = True,
) -> dict:
    entry = {"id": ident, "run_id": run_id, "name": name}
    if include_value:
        entry["value"] = value
    if artifact_id is not None:
        entry["artifact_id"] = artifact_id
    if locator is None:
        locator = _cell()
    if locator is not False:
        entry["locator"] = locator
    return entry


def _cell(row: int = 1, column: int = 2, header: str = "val_rmse") -> dict:
    return {"kind": "csv-cell", "row": row, "column": column, "header": header}


def _write_batch(root: Path, payload: dict, name: str = "batch.json") -> str:
    path = root / name
    path.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return str(path)


def _run(main_fn, argv, capsys):
    capsys.readouterr()
    code = main_fn(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _normalize_root(text: str, root: Path) -> str:
    """Replace a temporary root in both raw and JSON-escaped path forms."""
    variants = []
    for candidate in (root, root.resolve()):
        raw = str(candidate)
        if raw not in variants:
            variants.append(raw)
    for raw in sorted(variants, key=len, reverse=True):
        escaped = json.dumps(raw)[1:-1]
        text = text.replace(escaped, "<ROOT>")
        text = text.replace(raw, "<ROOT>")
    return text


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
    full_snapshot: bool = True,
):
    before = _snapshot(root) if full_snapshot else None
    before_manifest = (root / MANIFEST).read_bytes()
    names_before = sorted(path.name for path in root.iterdir())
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
        if before is not None:
            assert _snapshot(root) == before
        else:
            assert (root / MANIFEST).read_bytes() == before_manifest
            assert sorted(path.name for path in root.iterdir()) == names_before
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
    assert not any(
        name.endswith(".tmp") or name.startswith(f".{MANIFEST}.") for name in names
    )


# ---------------------------------------------------------------------------
# Accepted paths, schema eligibility, canonical output and parity
# ---------------------------------------------------------------------------


def test_csv_batch_adds_artifact_run_results_claim_and_dry_run(tmp_path: Path, capsys):
    content = b"metric,val_rmse,note\nx,0.5,ok\ny,0.25,ok\n"
    root = _csv_root(tmp_path, content, existing=False, runs=[])
    batch = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "run-a", "name": "evaluation"}],
        "artifacts": [{"id": "csv", "path": "metrics.csv", "kind": "dataset"}],
        "results": [
            _result(
                ident="val",
                name="val_rmse",
                value=0.5,
                locator={
                    "header": "val_rmse",
                    "kind": "csv-cell",
                    "column": 2,
                    "row": 1,
                },
            ),
            _result(
                ident="second",
                name="val_rmse_2",
                value=0.25,
                locator={
                    "row": 2,
                    "column": 2,
                    "kind": "csv-cell",
                    "header": "val_rmse",
                },
            ),
        ],
        "evidence": [
            {
                "id": "claim-a",
                "claim": "Rows 1 and 2 record val_rmse 0.5 and 0.25.",
                "supports": ["second", "val"],
                "contradicts": [],
            }
        ],
    }
    batch_path = _write_batch(root, batch)
    before = (root / MANIFEST).read_bytes()
    code, out, err = _run(
        main,
        ["author-batch", str(root), "--file", batch_path, "--dry-run", "--json"],
        capsys,
    )
    assert (code, err) == (0, "")
    dry = json.loads(out)
    assert dry["changed"] == {
        "runs": 1,
        "artifacts": 1,
        "results": 2,
        "evidence": 1,
        "relationships": 0,
    }
    assert dry["backup"] is None
    assert (root / MANIFEST).read_bytes() == before

    code, out, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert "Added 5 entities" in out
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert [entry["id"] for entry in manifest["results"]] == ["second", "val"]
    for result in manifest["results"]:
        assert list(result["locator"]) == ["column", "header", "kind", "row"]
        assert result["locator"] == {
            "column": 2,
            "header": "val_rmse",
            "kind": "csv-cell",
            "row": 1 if result["id"] == "val" else 2,
        }
    assert (root / (MANIFEST + ".bak")).read_bytes() == before
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    assurance = json.loads(capsys.readouterr().out)
    assert assurance["summary"]["results_value_verified"] == 2
    assert assurance["summary"]["artifacts_byte_verified"] == 1


@pytest.mark.parametrize(
    "schema", ["0.4", "0.5", "0.6", "0.7", "0.8", "0.9", "0.10", "0.11"]
)
def test_csv_locator_is_accepted_on_schema_0_4_through_0_11(
    tmp_path: Path, capsys, schema: str
):
    root = _csv_root(tmp_path, schema=schema)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == schema
    assert manifest["results"][0]["locator"] == {
        "column": 2,
        "header": "val_rmse",
        "kind": "csv-cell",
        "row": 1,
    }
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "schema,declared",
    [
        pytest.param("0.1", "0.1", id="0.1"),
        pytest.param("0.2", "0.2", id="0.2"),
        pytest.param("0.3", "0.3", id="0.3"),
        pytest.param(None, "0.1", id="omitted"),
    ],
)
def test_csv_locator_schema_ineligible_refuses_with_migration_hint(
    tmp_path: Path, capsys, schema, declared
):
    root = _csv_root(tmp_path, schema=schema, omit_schema=schema is None)
    locator = {
        "kind": "csv-cell",
        "row": 1,
        "column": 2,
        "header": "val_rmse",
        "CANARY_EXTRA_9f": "CANARY_VALUE_9f",
    }
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value="CANARY_VALUE_9f", locator=locator)],
        },
    )
    message = (
        "results[0].locator requires schema_version 0.4 or later for a "
        f"csv-cell locator object; this manifest declares schema {declared}. "
        "Run 'migrate PATH --to 0.4' and retry."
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
            {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0},
            id="tensorboard-0.4",
        ),
        pytest.param(
            "0.11",
            {"kind": "tensorboard-image", "tag": "img", "step": 1, "occurrence": 0},
            id="tensorboard-image-0.11",
        ),
        pytest.param("0.4", {"kind": "unknown-CANARY"}, id="unknown-kind"),
        pytest.param("0.4", {}, id="missing-kind"),
        pytest.param("0.4", {"kind": 5}, id="non-string-kind"),
        pytest.param("0.4", 5, id="int-locator"),
        pytest.param("0.4", ["/val"], id="list-locator"),
        pytest.param("0.4", True, id="bool-locator"),
    ],
)
def test_unsupported_structured_locator_kinds_are_refused(
    tmp_path: Path, capsys, schema: str, locator
):
    root = _csv_root(tmp_path, schema=schema)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=locator)]}
    )
    _assert_refusal(
        root,
        batch_path,
        UNSUPPORTED_MESSAGE,
        capsys,
        forbidden=("CANARY", "tensorboard", "/val", str(root), "img", "loss"),
    )
    _assert_no_backup_or_temp(root)


def test_csv_locator_canonical_key_order_and_input_order_do_not_change_bytes(
    tmp_path: Path, capsys
):
    root_a = _csv_root(tmp_path / "a", b"metric,val_rmse\nx,1\n", existing=False)
    root_b = _csv_root(tmp_path / "b", b"metric,val_rmse\nx,1\n", existing=False)
    shared = {
        "format": BATCH_FORMAT,
        "artifacts": [{"id": "csv", "path": "metrics.csv"}],
    }
    batch_a = dict(shared)
    batch_a["results"] = [
        _result(
            ident="res",
            value=1,
            locator={"kind": "csv-cell", "row": 1, "column": 2, "header": "val_rmse"},
        )
    ]
    batch_b = dict(shared)
    batch_b["results"] = [
        _result(
            ident="res",
            value=1,
            locator={"header": "val_rmse", "column": 2, "row": 1, "kind": "csv-cell"},
        )
    ]
    path_a = _write_batch(root_a, batch_a, "a.json")
    path_b = _write_batch(root_b, batch_b, "b.json")
    assert _run(main, ["author-batch", str(root_a), "--file", path_a], capsys)[0] == 0
    assert _run(main, ["author-batch", str(root_b), "--file", path_b], capsys)[0] == 0
    manifest_a = (root_a / MANIFEST).read_bytes()
    assert manifest_a == (root_b / MANIFEST).read_bytes()
    locator = json.loads(manifest_a)["results"][0]["locator"]
    assert list(locator) == ["column", "header", "kind", "row"]


def test_existing_csv_result_with_model_key_order_is_unchanged_noop(
    tmp_path: Path, capsys
):
    root = _csv_root(tmp_path)
    existing = {
        "id": "res",
        "run_id": "run-a",
        "name": "metric",
        "value": 0.5,
        "artifact_id": "csv",
        "locator": {
            "kind": "csv-cell",
            "row": 1,
            "column": 2,
            "header": "val_rmse",
        },
    }
    doc = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    doc["results"] = [existing]
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    before = (root / MANIFEST).read_bytes()
    batch_path = _write_batch(
        root,
        {"format": BATCH_FORMAT, "results": [_result(include_value=True)]},
    )
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["written"] is False
    assert payload["unchanged"]["results"] == 1
    assert payload["backup"] is None
    assert (root / MANIFEST).read_bytes() == before


def test_csv_batch_accepts_bom_crlf_unterminated_and_numeric_spellings(
    tmp_path: Path, capsys
):
    content = (
        b"\xef\xbb\xbf"
        b'"metric",val\r\n'
        b"first,1e2\r\n"
        b'second,"2.5"\r\n'
        b"third,-3.25"
    )
    root = _csv_root(
        tmp_path,
        content,
        filename="METRICS.CSV",
        artifact_path="METRICS.CSV",
    )
    results = [
        _result(ident="r1", name="m1", value=100, locator=_cell(1, 2, "val")),
        _result(ident="r2", name="m2", value=2.5, locator=_cell(2, 2, "val")),
        _result(ident="r3", name="m3", value=-3.25, locator=_cell(3, 2, "val")),
    ]
    batch_path = _write_batch(root, {"format": BATCH_FORMAT, "results": results})
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


def test_csv_batch_accepts_quoted_comma_newline_header_and_numeric_cell(
    tmp_path: Path, capsys
):
    content = b'"h\n1",val\r\n"x,y",0.75\r\n"a\r\nb",1.5\r\n'
    root = _csv_root(tmp_path, content)
    results = [
        _result(ident="r1", name="m1", value=0.75, locator=_cell(1, 2, "val")),
        _result(ident="r2", name="m2", value=1.5, locator=_cell(2, 2, "val")),
    ]
    batch_path = _write_batch(root, {"format": BATCH_FORMAT, "results": results})
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "value,include_value",
    [
        pytest.param("0.5", True, id="string"),
        pytest.param(True, True, id="bool-true"),
        pytest.param(False, True, id="bool-false"),
        pytest.param(None, True, id="null"),
        pytest.param(0.5, False, id="omitted"),
        pytest.param([0.5], True, id="list"),
        pytest.param({"n": 0.5}, True, id="object"),
    ],
)
def test_csv_recorded_value_must_be_a_number_at_normalisation(
    tmp_path: Path, capsys, value, include_value
):
    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(value=value, include_value=include_value, locator=_cell())
            ],
        },
    )
    _assert_refusal(
        root,
        batch_path,
        VALUE_TYPE_MESSAGE,
        capsys,
        forbidden=("CANARY", str(root)),
    )
    _assert_no_backup_or_temp(root)


def test_csv_batch_rejects_nonfinite_recorded_number_and_preserves_manifest(
    tmp_path: Path, capsys
):
    root = _csv_root(tmp_path)
    before = (root / MANIFEST).read_bytes()
    batch_path = root / "batch.json"
    batch_path.write_bytes(
        (
            '{"format":"runevidence-author-batch-v1","results":[{"id":"res",'
            '"run_id":"run-a","name":"metric","value":1e400,"artifact_id":"csv",'
            '"locator":{"kind":"csv-cell","row":1,"column":2,"header":"val_rmse"}}]}'
        ).encode("utf-8")
    )
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", str(batch_path)], capsys
    )
    assert (code, err) == (2, "")
    assert "non-finite" in out
    assert (root / MANIFEST).read_bytes() == before
    _assert_no_backup_or_temp(root)


def test_jsonl_omitted_value_rule_remains_null_like_while_csv_refuses_omitted(
    tmp_path: Path, capsys
):
    jsonl_content = b'{"val": null}\n'
    jsonl_root = _make_root(
        tmp_path / "jsonl",
        schema="0.4",
        files={"metrics.jsonl": jsonl_content},
        artifacts=[
            _artifact(jsonl_content, artifact_id="csv", path="metrics.jsonl")
        ],
    )
    jsonl_batch = _write_batch(
        jsonl_root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    value=None,
                    include_value=False,
                    locator={"kind": "jsonl", "line": 1, "pointer": "/val"},
                )
            ],
        },
        "jsonl.json",
    )
    code, _, err = _run(
        main, ["author-batch", str(jsonl_root), "--file", jsonl_batch], capsys
    )
    assert (code, err) == (0, "")
    stored = json.loads((jsonl_root / MANIFEST).read_text(encoding="utf-8"))["results"][0]
    assert "value" not in stored

    csv_root = _csv_root(tmp_path / "csv")
    csv_batch = _write_batch(
        csv_root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(value=None, include_value=False, locator=_cell())
            ],
        },
    )
    _assert_refusal(csv_root, csv_batch, VALUE_TYPE_MESSAGE, capsys)
    _assert_no_backup_or_temp(csv_root)


# ---------------------------------------------------------------------------
# Shape, field, header and schema refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "locator,message",
    [
        pytest.param(
            {**_cell(), "extra": "CANARY_EXTRA"},
            SHAPE_MESSAGE,
            id="extra-key",
        ),
        pytest.param({"kind": "csv-cell", "column": 2, "header": "v"}, SHAPE_MESSAGE, id="missing-row"),
        pytest.param({"kind": "csv-cell", "row": 1, "header": "v"}, SHAPE_MESSAGE, id="missing-column"),
        pytest.param({"kind": "csv-cell", "row": 1, "column": 2}, SHAPE_MESSAGE, id="missing-header"),
        pytest.param({**_cell(), "row": "1"}, ROW_MESSAGE, id="row-string"),
        pytest.param({**_cell(), "row": 1.0}, ROW_MESSAGE, id="row-float"),
        pytest.param({**_cell(), "row": True}, ROW_MESSAGE, id="row-bool"),
        pytest.param({**_cell(), "row": None}, ROW_MESSAGE, id="row-null"),
        pytest.param({**_cell(), "row": 0}, ROW_MESSAGE, id="row-zero"),
        pytest.param({**_cell(), "row": -1}, ROW_MESSAGE, id="row-negative"),
        pytest.param({**_cell(), "row": 2**63}, ROW_MESSAGE, id="row-overflow"),
        pytest.param({**_cell(), "column": "2"}, COLUMN_MESSAGE, id="column-string"),
        pytest.param({**_cell(), "column": 2.0}, COLUMN_MESSAGE, id="column-float"),
        pytest.param({**_cell(), "column": True}, COLUMN_MESSAGE, id="column-bool"),
        pytest.param({**_cell(), "column": None}, COLUMN_MESSAGE, id="column-null"),
        pytest.param({**_cell(), "column": 0}, COLUMN_MESSAGE, id="column-zero"),
        pytest.param({**_cell(), "column": -1}, COLUMN_MESSAGE, id="column-negative"),
        pytest.param({**_cell(), "column": 2**63}, COLUMN_MESSAGE, id="column-overflow"),
        pytest.param({**_cell(), "header": 5}, HEADER_MESSAGE, id="header-int"),
        pytest.param({**_cell(), "header": None}, HEADER_MESSAGE, id="header-null"),
        pytest.param({**_cell(), "header": []}, HEADER_MESSAGE, id="header-list"),
        pytest.param({**_cell(), "header": ""}, HEADER_MESSAGE, id="header-empty"),
        pytest.param({**_cell(), "header": "h" * 65_537}, HEADER_MESSAGE, id="header-over-cap"),
    ],
)
def test_csv_locator_shape_and_field_refusals(tmp_path: Path, capsys, locator, message):
    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=locator)]}
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY", "h" * 100, str(root)),
    )
    _assert_no_backup_or_temp(root)


def test_csv_header_lone_surrogate_refusals(tmp_path: Path, capsys):
    root = _csv_root(tmp_path)
    batch_path = root / "surrogate.json"
    batch_path.write_text(
        json.dumps(
            {
                "format": BATCH_FORMAT,
                "results": [
                    _result(locator=_cell(header="val\ud800rmse"))
                ],
            },
            ensure_ascii=True,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    before = (root / MANIFEST).read_bytes()
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", str(batch_path)], capsys
    )
    assert (code, err) == (2, "")
    assert "cannot be encoded as UTF-8" in out
    assert "CANARY" not in out
    assert (root / MANIFEST).read_bytes() == before
    _assert_no_backup_or_temp(root)

    with pytest.raises(batch_authoring.BatchAuthoringError) as caught:
        batch_authoring._normalise_result(
            _result(locator=_cell(header="val\ud800rmse")),
            "results[0]",
            "0.4",
        )
    assert str(caught.value) == HEADER_MESSAGE


# ---------------------------------------------------------------------------
# Source profile, selection, numeric grammar and comparison
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"", id="empty-file"),
        pytest.param(b"\xef\xbb\xbf", id="bom-only"),
        pytest.param(b"a,b\n", id="header-only"),
        pytest.param(b",b\n1,2\n", id="empty-header"),
        pytest.param(b"a,a\n1,2\n", id="duplicate-header"),
        pytest.param(b"a,b\n1\n", id="ragged-record"),
        pytest.param(b"a,b\n\n1,2\n", id="blank-record"),
        pytest.param(b"a,b\r1,2\n", id="bare-cr"),
        pytest.param(b"a\x00b\n1,2\n", id="nul-byte"),
        pytest.param(b"a,b\n1,\xff\n", id="invalid-utf8"),
        pytest.param(b"a,b\nx\"y,2\n", id="quote-in-unquoted-field"),
        pytest.param(b'a,b\n"x,2\n', id="unclosed-quote"),
        pytest.param(b'a,b\n"x"y,2\n', id="data-after-closing-quote"),
        pytest.param(b"a,b\nx\"CANARY_CELL,2\n", id="canary-quote-error"),
    ],
)
def test_csv_source_strict_profile_refusals(tmp_path: Path, capsys, content):
    root = _csv_root(tmp_path, content)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell(1, 1, "a"))]}
    )
    message = (
        "result 'res' locator csv-cell:1,1 could not be read under the strict "
        "profile in source artifact 'csv'"
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY", "a,b", "x\"y", str(root)),
    )


def test_csv_batch_refuses_record_field_column_row_and_cell_caps(
    tmp_path: Path, capsys, monkeypatch
):
    # Field over 64 KiB.
    field_root = _csv_root(tmp_path / "field", b"v\n" + b"a" * (64 * 1024 + 1) + b"\n")
    field_batch = _write_batch(
        field_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell(1, 1, "v"))]}
    )
    message = (
        "result 'res' locator csv-cell:1,1 could not be read under the strict "
        "profile in source artifact 'csv'"
    )
    _assert_refusal(field_root, field_batch, message, capsys, full_snapshot=False)

    # Record over 1 MiB.
    record_root = _csv_root(
        tmp_path / "record", b"a,b\n" + b"x" * (1024 * 1024 + 1) + b",1\n"
    )
    record_batch = _write_batch(
        record_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_cell(1, 1, "a"))]},
    )
    _assert_refusal(record_root, record_batch, message, capsys, full_snapshot=False)

    # Columns over 1,024.
    columns = b",".join(f"c{i}".encode() for i in range(1025))
    cells = b",".join(b"1" for _ in range(1025))
    columns_root = _csv_root(tmp_path / "columns", columns + b"\n" + cells + b"\n")
    columns_batch = _write_batch(
        columns_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_cell(1, 1, "c0"))]},
    )
    _assert_refusal(columns_root, columns_batch, message, capsys)

    # Rows over 1,000,000.
    rows_root = _csv_root(tmp_path / "rows", b"v\n" + b"1\n" * 1_000_001)
    rows_batch = _write_batch(
        rows_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell(1, 1, "v"))]}
    )
    _assert_refusal(rows_root, rows_batch, message, capsys, full_snapshot=False)

    # Cells over 10,000,000 (11 columns x 909,091 rows = 10,000,001 cells).
    header = b",".join(f"c{i}".encode() for i in range(11)) + b"\n"
    row = b",".join(b"1" for _ in range(11)) + b"\n"
    cells_root = _csv_root(tmp_path / "cells", header + row * 909_091)
    cells_batch = _write_batch(
        cells_root,
        {"format": BATCH_FORMAT, "results": [_result(value=1, locator=_cell(1, 1, "c0"))]},
    )
    _assert_refusal(cells_root, cells_batch, message, capsys, full_snapshot=False)

    # The shared reader cap is 50 MiB; a small monkeypatched cap exercises the
    # protected-reader over-cap refusal before any parser runs.
    assert batch_authoring.MAX_JSON_BYTES == 50 * 1024 * 1024
    assert MAX_FILE_BYTES == 50 * 1024 * 1024
    over_root = _csv_root(tmp_path / "file-cap")
    over_batch = _write_batch(
        over_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    monkeypatch.setattr(batch_authoring, "MAX_JSON_BYTES", 10)
    _assert_refusal(
        over_root,
        over_batch,
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (over-cap)",
        capsys,
    )


def test_csv_selection_order_row_column_header_and_messages(tmp_path: Path, capsys):
    content = b"a,b\n1,2\n"
    cases = [
        (
            _cell(2, 99, "CANARY_HEADER"),
            0.5,
            "result 'res' locator csv-cell:2,99 was not found in source artifact 'csv'",
        ),
        (
            _cell(1, 99, "CANARY_HEADER"),
            0.5,
            "result 'res' locator csv-cell:1,99 was not selectable in source "
            "artifact 'csv'",
        ),
        (
            _cell(1, 2, "CANARY_HEADER"),
            0.5,
            "result 'res' locator csv-cell:1,2 selected header does not match "
            "the header at this column in source artifact 'csv'",
        ),
    ]
    for index, (locator, value, message) in enumerate(cases):
        root = _csv_root(tmp_path / f"case{index}", content)
        batch_path = _write_batch(
            root,
            {
                "format": BATCH_FORMAT,
                "results": [_result(value=value, locator=locator)],
            },
        )
        _assert_refusal(
            root,
            batch_path,
            message,
            capsys,
            forbidden=("CANARY_HEADER", str(root)),
        )


@pytest.mark.parametrize(
    "cell",
    [
        pytest.param(b'""', id="empty-quoted"),
        pytest.param(b"abc", id="text"),
        pytest.param(b"+1", id="leading-plus"),
        pytest.param(b".5", id="leading-dot"),
        pytest.param(b"1.", id="trailing-dot"),
        pytest.param(b" 1", id="leading-space"),
        pytest.param(b"1 ", id="trailing-space"),
        pytest.param(b"1_000", id="underscore"),
        pytest.param(b"0x10", id="hex"),
        pytest.param(b"01", id="leading-zero"),
        pytest.param(b"1e999", id="overflow"),
        pytest.param(b"1e-999", id="underflow"),
        pytest.param(b"9" * 513, id="integer-too-long"),
    ],
)
def test_csv_selected_cell_numeric_grammar_refusals(tmp_path: Path, capsys, cell):
    content = b"v\n" + cell + b"\n"
    root = _csv_root(tmp_path, content)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=1, locator=_cell(1, 1, "v"))],
        },
    )
    message = (
        "result 'res' locator csv-cell:1,1 selected cell is not a number under "
        "the csv-cell profile in source artifact 'csv'"
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY", str(root)),
    )


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity"])
def test_csv_nonfinite_source_cell_cannot_match_a_finite_recorded_value(
    tmp_path: Path, capsys, text
):
    root = _csv_root(tmp_path, b"v\n" + text.encode() + b"\n")
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=1, locator=_cell(1, 1, "v"))],
        },
    )
    message = (
        "result 'res' locator csv-cell:1,1 does not match the recorded value in "
        "source artifact 'csv'"
    )
    _assert_refusal(root, batch_path, message, capsys)


@pytest.mark.parametrize(
    "value,actual",
    [
        pytest.param(1, b"1.0", id="int-vs-float-tolerance"),
        pytest.param(-2.5, b"-2.5", id="negative"),
        pytest.param(250.0, b"2.5e2", id="exponent"),
        pytest.param(0, b"-0", id="negative-zero"),
    ],
)
def test_csv_numeric_comparison_accepts_shared_comparator_rules(
    tmp_path: Path, capsys, value, actual
):
    root = _csv_root(tmp_path, b"v\n" + actual + b"\n")
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=value, locator=_cell(1, 1, "v"))],
        },
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()


def test_csv_value_mismatch_message_is_fixed_and_redacted(tmp_path: Path, capsys):
    root = _csv_root(tmp_path, b"v\n123.5\n")
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(value=999.5, locator=_cell(1, 1, "v"))],
        },
    )
    message = (
        "result 'res' locator csv-cell:1,1 does not match the recorded value in "
        "source artifact 'csv'"
    )
    _assert_refusal(
        root,
        batch_path,
        message,
        capsys,
        forbidden=("123.5", "999.5", "CANARY", str(root)),
    )


def test_csv_extension_mismatch_is_refused(tmp_path: Path, capsys):
    root = _csv_root(
        tmp_path,
        b'{"val": 0.5}\n',
        filename="metrics.json",
        artifact_path="metrics.json",
    )
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 needs a .csv artifact (artifact 'csv')"
    )
    _assert_refusal(root, batch_path, message, capsys)


# ---------------------------------------------------------------------------
# Source artifact state, ownership, reader reuse and differential probes
# ---------------------------------------------------------------------------


def test_csv_missing_source_and_directory_states(tmp_path: Path, capsys):
    root = _csv_root(tmp_path / "missing", write_source=False)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (missing)"
    )
    _assert_refusal(root, batch_path, message, capsys, forbidden=(str(root),))

    directory_root = _csv_root(tmp_path / "directory", artifact_type="directory")
    batch_path = _write_batch(
        directory_root,
        {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]},
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (directory)"
    )
    _assert_refusal(directory_root, batch_path, message, capsys)


def test_csv_volatile_digestless_and_changed_sources_are_refused(tmp_path: Path, capsys):
    volatile_root = _csv_root(tmp_path / "volatile", volatile=True)
    batch_path = _write_batch(
        volatile_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (volatile)"
    )
    _assert_refusal(volatile_root, batch_path, message, capsys)

    digestless = _csv_root(tmp_path / "digestless", include_digest=False)
    batch_path = _write_batch(
        digestless, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "artifact 'csv' has no recorded sha256; a locator needs a recorded "
        "digest to verify its value"
    )
    _assert_refusal(digestless, batch_path, message, capsys)

    changed = _csv_root(tmp_path / "changed")
    (changed / "metrics.csv").write_bytes(b"v\nCANARY_CHANGED_SOURCE\n")
    batch_path = _write_batch(
        changed, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "artifact 'csv' bytes do not match its recorded sha256; run rehash or "
        "restore it before adding results"
    )
    _assert_refusal(
        changed,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_CHANGED_SOURCE",),
    )


def test_csv_stale_or_protected_reader_state_is_reported_safely(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence.checks.files import SnapshotRead

    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    monkeypatch.setattr(
        batch_authoring,
        "_read_snapshot_parts",
        lambda *args, **kwargs: SnapshotRead("changed"),
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (changed)"
    )
    _assert_refusal(root, batch_path, message, capsys)


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink and permission shapes")
def test_csv_symlink_path_escape_and_unreadable_sources_are_refused(
    tmp_path: Path, capsys
):
    outside = tmp_path / "outside_9f"
    outside.mkdir()
    data = b"v\nCANARY_OUTSIDE_9f\n"
    (outside / "metrics.csv").write_bytes(data)

    parent_root = _csv_root(
        tmp_path / "parent", data, existing=False, write_source=False
    )
    (parent_root / "alias").symlink_to(outside, target_is_directory=True)
    parent_doc = json.loads((parent_root / MANIFEST).read_text(encoding="utf-8"))
    parent_doc["artifacts"] = [_artifact(data, path="alias/metrics.csv")]
    (parent_root / MANIFEST).write_text(dump_raw(parent_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        parent_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (symlinked-parent)"
    )
    _assert_refusal(
        parent_root,
        batch_path,
        message,
        capsys,
        forbidden=("CANARY_OUTSIDE_9f", str(tmp_path)),
    )

    leaf_root = _csv_root(
        tmp_path / "leaf", data, existing=False, write_source=False
    )
    (leaf_root / "metrics.csv").symlink_to(outside / "metrics.csv")
    leaf_doc = json.loads((leaf_root / MANIFEST).read_text(encoding="utf-8"))
    leaf_doc["artifacts"] = [_artifact(data)]
    (leaf_root / MANIFEST).write_text(dump_raw(leaf_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        leaf_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (escapes-root)"
    )
    _assert_refusal(leaf_root, batch_path, message, capsys)

    escape_root = _csv_root(
        tmp_path / "escape", data, existing=False, write_source=False
    )
    escape_doc = json.loads((escape_root / MANIFEST).read_text(encoding="utf-8"))
    escape_doc["artifacts"] = [
        _artifact(data, path="../outside_9f/metrics.csv")
    ]
    (escape_root / MANIFEST).write_text(dump_raw(escape_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        escape_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (refused-path)"
    )
    _assert_refusal(escape_root, batch_path, message, capsys)

    absolute_root = _csv_root(
        tmp_path / "absolute", data, existing=False, write_source=False
    )
    absolute_doc = json.loads((absolute_root / MANIFEST).read_text(encoding="utf-8"))
    absolute_doc["artifacts"] = [_artifact(data, path=str(outside / "metrics.csv"))]
    (absolute_root / MANIFEST).write_text(dump_raw(absolute_doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        absolute_root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    )
    message = (
        "result 'res' locator csv-cell:1,2 source artifact 'csv' could not be "
        "used (escapes-root)"
    )
    _assert_refusal(
        absolute_root,
        batch_path,
        message,
        capsys,
        forbidden=(str(tmp_path), "outside_9f"),
    )

    if os.geteuid() != 0:
        unreadable = _csv_root(tmp_path / "unreadable")
        (unreadable / "metrics.csv").chmod(0)
        try:
            batch_path = _write_batch(
                unreadable,
                {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]},
            )
            message = (
                "result 'res' locator csv-cell:1,2 source artifact 'csv' could "
                "not be used (unreadable)"
            )
            _assert_refusal(unreadable, batch_path, message, capsys)
        finally:
            (unreadable / "metrics.csv").chmod(0o600)


def test_csv_ownership_conflict_and_long_id_redaction(tmp_path: Path, capsys):
    root = _csv_root(
        tmp_path,
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
        run_id="run-b",
    )
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [_result(locator=_cell(), run_id="run-a")],
        },
    )
    message = (
        "result 'res' run_id 'run-a' conflicts with artifact 'csv' run_id "
        "'run-b'"
    )
    _assert_refusal(root, batch_path, message, capsys)

    long_id = "r" * 5000
    redacted_root = _csv_root(
        tmp_path / "redacted",
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
        run_id="run-b",
    )
    redacted_batch = _write_batch(
        redacted_root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident=long_id, locator=_cell(), run_id="run-a")
            ],
        },
    )
    message = (
        "result '<redacted-id>' run_id 'run-a' conflicts with artifact 'csv' "
        "run_id 'run-b'"
    )
    outputs = _assert_refusal(
        redacted_root,
        redacted_batch,
        message,
        capsys,
        forbidden=(long_id, "r" * 65),
    )
    assert len(outputs[()].encode("utf-8")) < 512


def test_csv_new_artifact_ownership_conflict_is_fixed(tmp_path: Path, capsys):
    root = _csv_root(
        tmp_path,
        existing=False,
        runs=[{"id": "run-a", "name": "a"}, {"id": "run-b", "name": "b"}],
    )
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "artifacts": [{"id": "csv", "path": "metrics.csv", "run_id": "run-b"}],
            "results": [_result(locator=_cell(), run_id="run-a")],
        },
    )
    message = (
        "result 'res' run_id 'run-a' conflicts with artifact 'csv' run_id 'run-b'"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_csv_batch_uses_one_protected_read_and_one_profile_per_artifact(
    tmp_path: Path, capsys, monkeypatch
):
    content = b"a,b,c\n1,10,100\n2,20,200\n3,30,300\n"
    root = _csv_root(tmp_path, content)
    real_read = batch_authoring._read_snapshot_parts
    reads = []

    def counting_read(current_root, parts, **kwargs):
        reads.append(tuple(parts) if parts is not None else None)
        return real_read(current_root, parts, **kwargs)

    monkeypatch.setattr(batch_authoring, "_read_snapshot_parts", counting_read)

    real_profile = batch_authoring.CsvProfile
    created = []
    rows_seen = []

    class CountingProfile(real_profile):
        def __init__(self, data, rows=None):
            created.append(self)
            rows_seen.append(sorted(rows) if rows is not None else None)
            super().__init__(data, rows=rows)

    monkeypatch.setattr(batch_authoring, "CsvProfile", CountingProfile)
    results = [
        _result(ident="r1", name="m1", value=10, locator=_cell(1, 2, "b")),
        _result(ident="r2", name="m2", value=200, locator=_cell(2, 3, "c")),
        _result(ident="r3", name="m3", value=3, locator=_cell(3, 1, "a")),
    ]
    batch_path = _write_batch(root, {"format": BATCH_FORMAT, "results": results})
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert reads == [("metrics.csv",)]
    assert len(created) == 1
    assert rows_seen == [[1, 2, 3]]


def test_csv_new_artifact_is_read_once_for_multiple_results(
    tmp_path: Path, capsys, monkeypatch
):
    content = b"a,b\n1,10\n2,20\n"
    root = _csv_root(tmp_path, content, existing=False)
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
            "artifacts": [{"id": "csv", "path": "metrics.csv"}],
            "results": [
                _result(ident="r1", name="m1", value=10, locator=_cell(1, 2, "b")),
                _result(ident="r2", name="m2", value=20, locator=_cell(2, 2, "b")),
            ],
        },
    )
    code, _, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert reads == [("metrics.csv",)]


def test_csv_differential_parser_probes_match_validate_outcomes(
    tmp_path: Path, capsys
):
    """Batch refusals and validate findings agree for parser-level probes."""
    probes = [
        (b"v\n\"1\"\n", 1, 1, "v", 1, True),
        (b"v\n1\n", 1, 1, "v", 1, True),
        (b"a,b\n1,\"2\"\n", 1, 2, "b", 2, True),
        (b"a,b\n\"x\ny\",1\n", 1, 2, "b", 1, True),
        (b"a,b\nx\"y,1\n", 1, 2, "b", 1, False),
        (b"a,b\n\"x,1\n", 1, 2, "b", 1, False),
        (b"a,b\n\"x\"y,1\n", 1, 2, "b", 1, False),
        (b"a,b\n1,\xff\n", 1, 2, "b", 1, False),
        (b"a,b\n1," + b"9" * 65537 + b"\n", 1, 2, "b", 1, False),
    ]
    for index, (content, row, column, header, value, accepted) in enumerate(probes):
        root = _csv_root(tmp_path / f"probe{index}", content)
        locator = {"kind": "csv-cell", "row": row, "column": column, "header": header}
        doc = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
        doc["results"] = [
            {
                "id": "res",
                "run_id": "run-a",
                "name": "metric",
                "value": value,
                "artifact_id": "csv",
                "locator": locator,
            }
        ]
        (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
        code, out, _ = _run(
            main,
            ["validate", str(root), "--strict", "--json"],
            capsys,
        )
        validate_green = code == 0
        doc["results"] = []
        (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
        batch_path = _write_batch(
            root,
            {
                "format": BATCH_FORMAT,
                "results": [_result(value=value, locator=locator)],
            },
        )
        batch_code, batch_out, err = _run(
            main, ["author-batch", str(root), "--file", batch_path], capsys
        )
        assert err == ""
        if accepted:
            assert validate_green is True, out
            assert batch_code == 0, batch_out
        else:
            assert validate_green is False
            assert batch_code == 2
            findings = json.loads(out)["findings"]
            assert any(
                f["code"]
                in ("result-value-mismatch", "locator-mismatch", "locator-unreadable")
                for f in findings
            )
            assert (
                "could not be read under the strict profile" in batch_out
                or "does not match" in batch_out
                or "not a number" in batch_out
            )


def test_csv_structured_reference_and_conflict_refusals_use_safe_ids(
    tmp_path: Path, capsys
):
    long_id = "r" * 5000
    root = _csv_root(tmp_path / "no-artifact")
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident=long_id, artifact_id=None, locator=_cell())
            ],
        },
    )
    _assert_refusal(
        root,
        batch_path,
        "result '<redacted-id>' has a locator but no artifact_id",
        capsys,
        forbidden=(long_id, "r" * 65),
    )

    unknown_artifact = _csv_root(tmp_path / "unknown-artifact")
    batch_path = _write_batch(
        unknown_artifact,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident=long_id, artifact_id="missing", locator=_cell())
            ],
        },
    )
    _assert_refusal(
        unknown_artifact,
        batch_path,
        "result '<redacted-id>' artifact_id 'missing' is not in the final manifest",
        capsys,
        forbidden=(long_id, "r" * 65),
    )

    unknown_run = _csv_root(tmp_path / "unknown-run")
    batch_path = _write_batch(
        unknown_run,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident=long_id, run_id="missing", locator=_cell())
            ],
        },
    )
    _assert_refusal(
        unknown_run,
        batch_path,
        "result '<redacted-id>' run_id 'missing' is not in the final manifest",
        capsys,
        forbidden=(long_id, "r" * 65),
    )

    conflict = _csv_root(tmp_path / "conflict")
    existing = {
        "id": long_id,
        "run_id": "run-a",
        "name": "metric",
        "value": 0.25,
        "artifact_id": "csv",
        "locator": {
            "kind": "csv-cell",
            "row": 1,
            "column": 2,
            "header": "val_rmse",
        },
    }
    doc = json.loads((conflict / MANIFEST).read_text(encoding="utf-8"))
    doc["results"] = [existing]
    (conflict / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        conflict,
        {
            "format": BATCH_FORMAT,
            "results": [_result(ident=long_id, value=0.5, locator=_cell())],
        },
    )
    _assert_refusal(
        conflict,
        batch_path,
        "result '<redacted-id>' already exists with different content",
        capsys,
        forbidden=(long_id, "r" * 65),
    )


# ---------------------------------------------------------------------------
# Manifest cap scoping, idempotence, atomicity, stale/lock/backup and redaction
# ---------------------------------------------------------------------------


def test_candidate_csv_cell_cap_check_uses_real_limits_and_new_csv_scope():
    artifact = SimpleNamespace(
        id="csv",
        artifact_type="file",
        path="data.csv",
        sha256="0" * 64,
        volatile=False,
    )
    locator = CsvCellLocator(kind="csv-cell", row=1, column=1, header="v")

    def manifest_with(count: int, entry_locator=locator):
        results = [
            SimpleNamespace(locator=entry_locator, artifact_id="csv")
            for _ in range(count)
        ]
        return SimpleNamespace(
            schema_version="0.4", artifacts=[artifact], results=results
        )

    assert checks.CSV_CELL_MAX_ENTRIES == 10_000
    assert checks.CSV_CELL_MAX_HEADER_BYTES == 16 * 1024 * 1024
    at_limit = manifest_with(10_000)
    over_limit = manifest_with(10_001)
    new_csv = [{"locator": {"kind": "csv-cell"}}]
    assert batch_authoring._candidate_manifest_cap_error(at_limit, new_csv) is None
    assert batch_authoring._candidate_manifest_cap_error(over_limit, new_csv) == CAP_MESSAGE
    # Scope: no new csv-cell result means no refusal even on a capped manifest.
    assert batch_authoring._candidate_manifest_cap_error(over_limit, []) is None
    assert (
        batch_authoring._candidate_manifest_cap_error(
            over_limit, [{"locator": {"kind": "jsonl"}}]
        )
        is None
    )
    assert (
        batch_authoring._candidate_manifest_cap_error(
            over_limit, [{"locator": "/val"}]
        )
        is None
    )

    huge_header = "h" * 65_536
    big_locator = CsvCellLocator(kind="csv-cell", row=1, column=1, header=huge_header)
    at_header_limit = manifest_with(256, big_locator)
    over_header_limit = manifest_with(257, big_locator)
    assert batch_authoring._candidate_manifest_cap_error(
        at_header_limit, new_csv
    ) is None
    assert (
        batch_authoring._candidate_manifest_cap_error(over_header_limit, new_csv)
        == CAP_MESSAGE
    )


def test_capped_manifest_pointer_jsonl_parity_and_csv_cap_refusal(
    tmp_path: Path, capsys, monkeypatch
):
    csv_data = b"a,b\n1,2\n"
    json_data = b'{"val": 0.5}\n'
    jsonl_data = b'{"val": 0.5}\n'
    existing_results = [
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
    ]

    def make(case: str) -> Path:
        return _make_root(
            tmp_path / case,
            schema="0.4",
            files={
                "data.csv": csv_data,
                "summary.json": json_data,
                "metrics.jsonl": jsonl_data,
            },
            artifacts=[
                _artifact(csv_data, artifact_id="csv", path="data.csv"),
                _artifact(json_data, artifact_id="summary", path="summary.json"),
                _artifact(jsonl_data, artifact_id="metrics", path="metrics.jsonl"),
            ],
            results=existing_results,
        )

    pointer_batch = {
        "format": BATCH_FORMAT,
        "results": [
            _result(
                ident="pointer-result",
                value=0.5,
                artifact_id="summary",
                locator="/val",
            )
        ],
    }
    jsonl_batch = {
        "format": BATCH_FORMAT,
        "results": [
            _result(
                ident="jsonl-result",
                value=0.5,
                artifact_id="metrics",
                locator={"kind": "jsonl", "line": 1, "pointer": "/val"},
            )
        ],
    }
    csv_batch = {
        "format": BATCH_FORMAT,
        "results": [
            _result(
                ident="new-cell",
                value=1,
                locator={"kind": "csv-cell", "row": 1, "column": 1, "header": "a"},
            )
        ],
    }
    unchanged_batch = {
        "format": BATCH_FORMAT,
        "results": [existing_results[0]],
    }

    def run_case(case: str, batch: dict, cap: int | None) -> tuple:
        root = make(case)
        path = _write_batch(root, batch, "batch.json")
        if cap is None:
            monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", 10_000)
        else:
            monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", cap)
        code, out, err = _run(
            main, ["author-batch", str(root), "--file", path, "--json"], capsys
        )
        normalized = _normalize_root(out, root)
        return code, normalized, err, (root / MANIFEST).read_bytes()

    pointer_capped = run_case("pointer-capped", pointer_batch, 1)
    pointer_normal = run_case("pointer-normal", pointer_batch, None)
    assert pointer_capped[:3] == pointer_normal[:3]
    assert pointer_capped[0] == 0
    assert pointer_capped[3] == pointer_normal[3]

    jsonl_capped = run_case("jsonl-capped", jsonl_batch, 1)
    jsonl_normal = run_case("jsonl-normal", jsonl_batch, None)
    assert jsonl_capped[:3] == jsonl_normal[:3]
    assert jsonl_capped[0] == 0
    assert jsonl_capped[3] == jsonl_normal[3]

    csv_capped_root = make("csv-capped")
    csv_capped_path = _write_batch(csv_capped_root, csv_batch)
    monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", 1)
    assert checks._csv_cell_cap(load_manifest(csv_capped_root).manifest)[0] is True
    _assert_refusal(
        csv_capped_root, csv_capped_path, CAP_MESSAGE, capsys
    )

    csv_normal_root = make("csv-normal")
    csv_normal_path = _write_batch(csv_normal_root, csv_batch)
    monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", 10_000)
    code, _, err = _run(
        main, ["author-batch", str(csv_normal_root), "--file", csv_normal_path], capsys
    )
    assert (code, err) == (0, "")

    unchanged_root = make("unchanged-capped")
    unchanged_path = _write_batch(unchanged_root, unchanged_batch)
    before = (unchanged_root / MANIFEST).read_bytes()
    monkeypatch.setattr(checks, "CSV_CELL_MAX_ENTRIES", 1)
    code, out, err = _run(
        main,
        ["author-batch", str(unchanged_root), "--file", unchanged_path, "--json"],
        capsys,
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["written"] is False
    assert (unchanged_root / MANIFEST).read_bytes() == before


def test_csv_unchanged_batch_is_noop_and_revalidates_source(tmp_path: Path, capsys):
    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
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

    (root / "metrics.csv").write_bytes(b"v\nCANARY_CHANGED\n")
    message = (
        "artifact 'csv' bytes do not match its recorded sha256; run rehash or "
        "restore it before adding results"
    )
    _assert_refusal(
        root, batch_path, message, capsys, forbidden=("CANARY_CHANGED",)
    )


def test_csv_unchanged_result_revalidates_locator_even_when_digest_matches(
    tmp_path: Path, capsys
):
    malformed = b"a,a\n1,2\n"
    root = _csv_root(tmp_path, malformed)
    result_entry = _result(locator=_cell(1, 1, "a"))
    doc = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    doc["results"] = [result_entry]
    (root / MANIFEST).write_text(dump_raw(doc), encoding="utf-8", newline="\n")
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [result_entry]}
    )
    message = (
        "result 'res' locator csv-cell:1,1 could not be read under the strict "
        "profile in source artifact 'csv'"
    )
    _assert_refusal(root, batch_path, message, capsys)


def test_csv_batch_q03_fixture_acceptance_drift_and_rehash_refusal(
    tmp_path: Path, capsys
):
    root = tmp_path / "exp"
    shutil.copytree(DOGFOOD, root)
    (root / MANIFEST).unlink()
    code, _, err = _run(main, ["init", str(root)], capsys)
    assert (code, err) == (0, "")
    code, _, err = _run(main, ["migrate", str(root), "--to", "0.4"], capsys)
    assert (code, err) == (0, "")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "0.4"
    artifacts = {entry["path"]: entry["id"] for entry in manifest["artifacts"]}
    val_csv = artifacts["data/processed/val.csv"]
    test_csv = artifacts["data/processed/test.csv"]
    batch = {
        "format": BATCH_FORMAT,
        "runs": [
            {"id": "val-run", "name": "validation evaluation"},
            {"id": "test-run", "name": "test evaluation"},
        ],
        "results": [
            _result(
                ident="val-progression",
                name="val_progression",
                value=178,
                artifact_id=val_csv,
                run_id="val-run",
                locator=_cell(1, 11, "progression"),
            ),
            _result(
                ident="test-progression",
                name="test_progression",
                value=151,
                artifact_id=test_csv,
                run_id="test-run",
                locator=_cell(1, 11, "progression"),
            ),
        ],
        "evidence": [
            {
                "id": "claim-val",
                "claim": "Validation row 1 progression is 178.",
                "supports": ["val-progression"],
                "contradicts": [],
            },
            {
                "id": "claim-test",
                "claim": "Test row 1 progression is 151.",
                "supports": ["test-progression"],
                "contradicts": [],
            },
        ],
    }
    batch_path = _write_batch(root, batch)
    code, out, err = _run(
        main,
        ["author-batch", str(root), "--file", batch_path, "--dry-run", "--json"],
        capsys,
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["changed"] == {
        "runs": 2,
        "artifacts": 0,
        "results": 2,
        "evidence": 2,
        "relationships": 0,
    }
    code, out, err = _run(main, ["author-batch", str(root), "--file", batch_path], capsys)
    assert (code, err) == (0, "")
    assert "Added 6 entities" in out
    authored_bytes = (root / MANIFEST).read_bytes()
    backup_names = sorted(path.name for path in root.iterdir() if ".bak" in path.name)
    assert backup_names
    backup_bytes = {
        name: (root / name).read_bytes() for name in backup_names
    }
    manifest = json.loads(authored_bytes)
    assert len(manifest["results"]) == 2
    assert len(manifest["evidence"]) == 2
    assert all(
        list(entry["locator"]) == ["column", "header", "kind", "row"]
        for entry in manifest["results"]
    )
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(root), "--json"]) == 0
    assurance = json.loads(capsys.readouterr().out)
    assert assurance["summary"]["results_value_verified"] == 2

    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["written"] is False
    assert payload["unchanged"]["results"] == 2
    assert payload["unchanged"]["evidence"] == 2
    assert payload["unchanged"]["runs"] == 2
    assert (root / MANIFEST).read_bytes() == authored_bytes
    for name, value in backup_bytes.items():
        assert (root / name).read_bytes() == value

    val_file = root / "data/processed/val.csv"
    original = val_file.read_bytes()
    val_file.write_bytes(original.replace(b",178\n", b",179\n"))
    code, out, err = _run(
        main, ["validate", str(root), "--strict", "--json"], capsys
    )
    assert (code, err) == (1, "")
    findings = json.loads(out)["findings"]
    assert [(f["code"], f["subject"]) for f in findings] == [
        ("hash-mismatch", val_csv),
        ("result-value-mismatch", "val-progression"),
        ("claim-at-risk", "claim-val"),
    ]
    assert "claim-test" not in out
    val_file.write_bytes(original)
    assert main(["validate", str(root), "--strict"]) == 0
    capsys.readouterr()

    code, out, err = _run(main, ["rehash", str(root), "--all", "--dry-run"], capsys)
    assert (code, err) == (2, "")
    assert "LOCATOR_REFRESH_UNSUPPORTED" in out
    assert (root / MANIFEST).read_bytes() == authored_bytes


@pytest.mark.parametrize(
    "bad_csv,bad_header",
    [
        pytest.param(b"a,a\n1,2\n", b"a", id="duplicate-header"),
        pytest.param(b"a,b\n1\n", b"a", id="ragged-record"),
        pytest.param(b'a,b\n"x,1\n', b"a", id="unclosed-quote"),
    ],
)
def test_csv_batch_malformed_or_duplicate_header_refusal_writes_nothing(
    tmp_path: Path, capsys, bad_csv, bad_header
):
    root = _csv_root(tmp_path, b"a,b\n1,2\n", existing=False)
    _write_file(root, "bad.csv", bad_csv)
    before_manifest = (root / MANIFEST).read_bytes()
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "artifacts": [{"id": "bad", "path": "bad.csv"}],
            "results": [
                _result(
                    artifact_id="bad",
                    value=1,
                    locator=_cell(1, 1, bad_header.decode("utf-8")),
                )
            ],
        },
    )
    before_names = sorted(path.name for path in root.iterdir())
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path], capsys
    )
    assert (code, err) == (2, "")
    assert "could not be read under the strict profile" in out
    assert "Nothing was written." in out
    assert (root / MANIFEST).read_bytes() == before_manifest
    assert sorted(path.name for path in root.iterdir()) == before_names
    # Zero artifact write means the original bad.csv bytes stay as supplied.
    assert (root / "bad.csv").read_bytes() == bad_csv


def test_csv_stale_manifest_lock_contention_and_lock_unavailable_write_nothing(
    tmp_path: Path, capsys, monkeypatch
):
    root = _csv_root(tmp_path / "stale")
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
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

        locked = _csv_root(tmp_path / "locked")
        batch_path = _write_batch(
            locked, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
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

        from runevidence import cli as cli_module
        from runevidence import directory_publication

        class FailingLock:
            def __enter__(self):
                raise directory_publication.DirectoryPublicationError("unavailable")

            def __exit__(self, *args):
                return None

        monkeypatch.setattr(
            directory_publication,
            "builtin_writer_admission_lock",
            lambda *args, **kwargs: FailingLock(),
        )
        monkeypatch.setattr(cli_module, "_directory_flock_available", lambda: True)
        unavailable = _csv_root(tmp_path / "unavailable")
        unavailable_batch = _write_batch(
            unavailable,
            {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]},
        )
        before = (unavailable / MANIFEST).read_bytes()
        code, out, err = _run(
            main,
            ["author-batch", str(unavailable), "--file", unavailable_batch],
            capsys,
        )
        assert (code, err) == (2, "")
        assert "ERROR (LOCK_UNAVAILABLE)" in out
        assert (unavailable / MANIFEST).read_bytes() == before
        assert not (unavailable / (MANIFEST + ".bak")).exists()


def test_csv_staged_replacement_failure_names_backup_and_keeps_manifest(
    tmp_path: Path, capsys, monkeypatch
):
    import runevidence.cli as cli

    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root, {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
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


def test_csv_oversized_entry_capped_and_malformed_batch_input_preserve_manifest(
    tmp_path: Path, capsys
):
    root = _csv_root(tmp_path)
    before = (root / MANIFEST).read_bytes()

    big = root / "big.json"
    big.write_bytes(b'{"format":"' + b"x" * (4 * 1024 * 1024 + 1) + b'"}')
    code, out, err = _run(main, ["author-batch", str(root), "--file", str(big)], capsys)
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

    batch = {"format": BATCH_FORMAT, "results": [_result(locator=_cell())]}
    cases = [
        (
            '{"format": "runevidence-author-batch-v1", "format": "x"}',
            "duplicate object key",
        ),
        (
            json.dumps(batch).replace('"value": 0.5', '"value": 1e400'),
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


def test_csv_redaction_bounds_and_omits_source_header_cell_and_payload_canaries(
    tmp_path: Path, capsys
):
    parent = tmp_path / "Q16-CANARY-PATH-9f"
    parent.mkdir()
    content = b"CANARY_HEADER_9f\nCANARY_CELL_9f\n"
    root = _csv_root(parent, content)
    long_id = "r" * 5000
    shape_batch = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    ident=long_id,
                    value=1,
                    locator={
                        "kind": "csv-cell",
                        "row": 1,
                        "column": 1,
                        "header": "CANARY_HEADER_9f",
                        "extra_canary": "CANARY_EXTRA_9f",
                    },
                )
            ],
        },
    )
    before = _snapshot(root)
    outputs = {}
    for extra in ((), ("--json",)):
        code, out, err = _assert_routes_same(
            ["author-batch", str(root), "--file", shape_batch, *extra], capsys
        )
        assert (code, err) == (2, "")
        assert SHAPE_MESSAGE in out
        for token in (
            str(parent),
            "Q16-CANARY-PATH-9f",
            "CANARY_HEADER_9f",
            "CANARY_CELL_9f",
            "CANARY_EXTRA_9f",
            long_id,
        ):
            assert token not in out
        assert _snapshot(root) == before
        outputs[extra] = out

    for name, locator, value, needle in [
        (
            "profile",
            {"kind": "csv-cell", "row": 1, "column": 1, "header": "CANARY_HEADER_9f"},
            1,
            "could not be read under the strict profile",
        ),
        (
            "numeric",
            {"kind": "csv-cell", "row": 1, "column": 1, "header": "CANARY_HEADER_9f"},
            1,
            "selected cell is not a number",
        ),
        (
            "mismatch",
            {"kind": "csv-cell", "row": 1, "column": 1, "header": "CANARY_HEADER_9f"},
            "CANARY_RECORDED_9f",
            VALUE_TYPE_MESSAGE,
        ),
    ]:
        if name == "mismatch":
            # Recorded string is refused at normalisation before source reads.
            batch = _write_batch(
                root,
                {
                    "format": BATCH_FORMAT,
                    "results": [
                        _result(ident=long_id, value=value, locator=locator)
                    ],
                },
                f"{name}.json",
            )
            expected = VALUE_TYPE_MESSAGE
        elif name == "profile":
            # Structural duplicate header keeps the whole-file profile failure.
            _write_file(root, "bad.csv", b"a,a\nCANARY_CELL_9f,2\n")
            # Existing artifact source is the original metrics.csv, so this
            # path instead exercises a value mismatch below by using a real
            # numeric cell. Keep the profile probe on a new artifact.
            batch = _write_batch(
                root,
                {
                    "format": BATCH_FORMAT,
                    "artifacts": [{"id": "bad", "path": "bad.csv"}],
                    "results": [
                        _result(
                            ident=long_id,
                            value=value,
                            artifact_id="bad",
                            locator=locator,
                        )
                    ],
                },
                f"{name}.json",
            )
            expected = (
                "result '<redacted-id>' locator csv-cell:1,1 could not be read "
                "under the strict profile in source artifact 'bad'"
            )
        else:
            batch = _write_batch(
                root,
                {
                    "format": BATCH_FORMAT,
                    "results": [
                        _result(ident=long_id, value=value, locator=locator)
                    ],
                },
                f"{name}.json",
            )
            expected = (
                "result '<redacted-id>' locator csv-cell:1,1 selected cell is "
                "not a number under the csv-cell profile in source artifact 'csv'"
            )
        before = _snapshot(root)
        for extra in ((), ("--json",)):
            code, out, err = _assert_routes_same(
                ["author-batch", str(root), "--file", batch, *extra], capsys
            )
            assert (code, err) == (2, "")
            assert expected in out
            if name != "mismatch":
                assert "<redacted-id>" in out
            assert len(out.encode("utf-8")) < 1400
            for token in (
                str(parent),
                "Q16-CANARY-PATH-9f",
                "CANARY_HEADER_9f",
                "CANARY_CELL_9f",
                "CANARY_RECORDED_9f",
                long_id,
            ):
                assert token not in out
            assert _snapshot(root) == before
            outputs[(name, extra)] = out
    assert outputs


def test_csv_legacy_and_flagmark_success_routes_match_bytes_and_output(
    tmp_path: Path, capsys
):
    root = _csv_root(tmp_path)
    batch_path = _write_batch(
        root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(ident="val", value=0.5, locator=_cell(1, 2, "val_rmse")),
                _result(
                    ident="objective",
                    value=0.5,
                    locator=_cell(1, 2, "val_rmse"),
                ),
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


def test_pointer_and_jsonl_batch_success_and_refusal_bytes_remain_pinned(
    tmp_path: Path, capsys
):
    json_data = b'{"metrics": {"accuracy": 0.75}}\n'
    jsonl_data = b'{"val": 0.5}\n'
    root = _make_root(
        tmp_path,
        schema="0.3",
        files={"summary.json": json_data, "metrics.jsonl": jsonl_data},
        artifacts=[
            _artifact(json_data, artifact_id="summary", path="summary.json"),
            _artifact(jsonl_data, artifact_id="metrics", path="metrics.jsonl"),
        ],
    )
    batch = {
        "format": BATCH_FORMAT,
        "results": [
            _result(
                ident="accuracy",
                value=0.75,
                artifact_id="summary",
                locator="/metrics/accuracy",
            ),
            _result(
                ident="val",
                value=0.5,
                artifact_id="metrics",
                locator={"kind": "jsonl", "line": 1, "pointer": "/val"},
            ),
        ],
    }
    batch_path = _write_batch(root, batch)
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["changed"]["results"] == 2
    written = (root / MANIFEST).read_bytes()
    manifest = json.loads(written)
    assert [r["id"] for r in manifest["results"]] == ["accuracy", "val"]
    jsonl_locator = manifest["results"][1]["locator"]
    assert list(jsonl_locator) == ["kind", "line", "pointer"]
    pointer_locator = manifest["results"][0]["locator"]
    assert pointer_locator == "/metrics/accuracy"
    # Repeating the same mixed pointer/JSONL batch is a no-op.
    code, out, err = _run(
        main, ["author-batch", str(root), "--file", batch_path, "--json"], capsys
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["written"] is False
    assert (root / MANIFEST).read_bytes() == written

    # Pointer refusal wording remains the existing path/value expression.
    bad_root = _make_root(
        tmp_path / "bad",
        schema="0.3",
        files={"summary.json": json_data},
        artifacts=[_artifact(json_data, artifact_id="summary", path="summary.json")],
    )
    bad_batch = _write_batch(
        bad_root,
        {
            "format": BATCH_FORMAT,
            "results": [
                _result(
                    ident="accuracy",
                    value=0.9,
                    artifact_id="summary",
                    locator="/metrics/accuracy",
                )
            ],
        },
    )
    message = (
        "result 'accuracy' records 0.9 but artifact 'summary.json' at locator "
        "'/metrics/accuracy' contains 0.75"
    )
    _assert_refusal(bad_root, bad_batch, message, capsys)
