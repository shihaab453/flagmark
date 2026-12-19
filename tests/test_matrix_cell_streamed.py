"""Streamed workspace ``matrix --json`` parity, ordering and failure tests.

The workspace matrix JSON route writes the envelope header, cells and counters
incrementally through the shared JSON writer and the private cell generator.
Raw subprocess comparisons against the whole-document public encoder run
through each platform's text stdout layer, so the Windows CI job exercises
CRLF output too.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_FILENAME = "rungraph.json"
CAPPED_STDOUT_LIMIT = 16_384
SMALL_CAPPED_STDOUT_LIMIT = 200
EOL = os.linesep.encode()
BASE_ENV = "RUNEVIDENCE_MATRIX_DIFF_BASE"


def _environment(source_root: Path = ROOT) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
        str(source_root / "tests"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    # Deterministic UTF-8 child text stdout for decode; CRLF translation is
    # still tested via the reconfigure/CRLF tests. Head, reference, and base
    # children all inherit this same environment.
    environment["PYTHONIOENCODING"] = "utf-8"
    return environment


def _manifest_bytes(document: dict) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def _write_workspace(root: Path, members: list[tuple[str, str, object]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for member_id, relative, document in members:
        folder = root / relative
        folder.mkdir(parents=True, exist_ok=True)
        raw = document if isinstance(document, bytes) else _manifest_bytes(document)
        (folder / "runevidence.json").write_bytes(raw)
        entries.append({"id": member_id, "path": relative})
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": entries,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_manifest_bytes(payload))


def _manifest(
    results: list[dict],
    *,
    runs: tuple[str, ...] = ("run-a",),
    schema: str = "0.2",
) -> dict:
    return {
        "schema_version": schema,
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": run_id, "name": f"Run {run_id}"} for run_id in runs],
        "results": results,
    }


def _result(result_id: str, name: str, value: object, *, run_id: str = "run-a") -> dict:
    return {
        "id": result_id,
        "run_id": run_id,
        "name": name,
        "value": value,
    }


# --- fixtures --------------------------------------------------------------


def _plain_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00001",
                "member-a",
                _manifest(
                    [
                        _result("a-loss", "loss", 0.5),
                        _result("a-acc", "accuracy", 0.9),
                    ]
                ),
            ),
            (
                "m00000",
                "member-b",
                _manifest([_result("b-loss", "loss", 0.25)]),
            ),
        ],
    )


def _tie_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("a-acc-5a", "acc @ 5", 0.5),
                        _result("a-acc-5b", "acc @ 5", 0.6),
                        _result("a-acc-4", "acc @ 4", 0.1),
                    ]
                ),
            ),
            (
                "m00001",
                "member-b",
                _manifest(
                    [
                        _result("b-acc-3a", "acc @ 3", 0.7),
                        _result("b-acc-3b", "acc @ 3", 0.8),
                    ]
                ),
            ),
        ],
    )


def _mixed_steps_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("a-loss-plain", "loss", 9.0),
                        _result("a-loss-0", "loss @ 0", 0.5),
                        _result("a-loss-2", "loss @ 2", 0.4),
                        _result("a-loss-10", "loss @ 10", 0.3),
                        _result("a-lr-0", "lr @ 0", 0.001),
                        _result("a-score-3a", "score @ 3", 0.1),
                        _result("a-score-3b", "score @ 3", 0.2),
                        _result("a-plain", "plain", 1.0),
                    ]
                ),
            ),
            (
                "m00001",
                "member-b",
                _manifest(
                    [
                        _result("b-loss-plain", "loss", 0.8),
                        _result("b-lr-5", "lr @ 5", 0.01),
                        _result("b-lr-0", "lr @ 0", 0.002),
                    ]
                ),
            ),
        ],
    )


def _mixed_values_workspace(root: Path) -> None:
    histogram = {
        "kind": "tf2-histogram",
        "buckets": [{"left": 0.0, "right": 1.0, "count": 2.0}],
    }
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("r-null", "nullable", None),
                        _result("r-bool", "flag", True),
                        _result("r-str", "note", 'caf\u00e9 "quote"'),
                        _result("r-nan", "nan", float("nan")),
                        _result("r-inf", "inf", float("inf")),
                        _result("r-ninf", "ninf", float("-inf")),
                        _result("r-hist", "weights", histogram),
                        _result("r-int", "count", 3),
                        _result("r-float", "ok", 1.5),
                        _result("r-amb-1", "amb", 1.0),
                        _result("r-amb-2", "amb", 2.0),
                        _result("r-cafe", "caf\u00e9", 3.5),
                    ],
                    runs=("run-a", "run-empty"),
                    schema="0.11",
                ),
            ),
            (
                "m00001",
                "member-b",
                _manifest(
                    [_result("r-other", "other", 4.0, run_id="run-b")],
                    runs=("run-b",),
                    schema="0.11",
                ),
            ),
        ],
    )


def _empty_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00001", "member-b", _manifest([], schema="0.2")),
            ("m00000", "member-a", _manifest([], schema="0.2")),
        ],
    )


def _non_ascii_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("u-1", "caf\u00e9", 1.5),
                        _result("u-2", "\u2603 score", 2.5),
                        _result("u-3", 'metric "quoted"\nline', 3.5),
                    ],
                    schema="0.11",
                ),
            )
        ],
    )


def _reordered_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00002",
                "member-c",
                _manifest([_result("c-loss", "loss", 0.3)]),
            ),
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("a-loss", "loss", 0.1),
                        _result("a-acc", "accuracy", 0.9),
                    ]
                ),
            ),
            (
                "m00001",
                "member-b",
                _manifest([_result("b-acc", "accuracy", 0.8)]),
            ),
        ],
    )


def _cell_order_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00001",
                "member-b",
                _manifest([_result("b-loss", "loss", 0.25)]),
            ),
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("a-b-loss-1", "loss", 2.0, run_id="run-b"),
                        _result("a-a-loss-1", "loss", 0.5, run_id="run-a"),
                        _result("a-b-acc", "accuracy", 0.7, run_id="run-b"),
                        _result("a-a-acc", "accuracy", 0.9, run_id="run-a"),
                        _result("a-b-loss-2", "loss", 2.5, run_id="run-b"),
                        _result("a-a-loss-2", "loss", 0.6, run_id="run-a"),
                    ],
                    runs=("run-a", "run-b"),
                    schema="0.11",
                ),
            ),
        ],
    )


def _latest_non_numeric_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result("a-note-old", "note @ 2", "old"),
                        _result("a-note-new", "note @ 3", "new"),
                        _result("a-flag", "flag @ 1", True),
                    ],
                    schema="0.11",
                ),
            )
        ],
    )


def _wide_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest(
                    [
                        _result(f"r{index:03d}", f"metric-{index:03d}", float(index))
                        for index in range(200)
                    ]
                ),
            )
        ],
    )


def _small_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            (
                "m00000",
                "member-a",
                _manifest([_result("r-loss", "loss", 1.5)]),
            )
        ],
    )


def _write_failing_workspace(root: Path, kind: str) -> None:
    _write_workspace(
        root,
        [
            ("m00000", "member-a", _manifest([_result("a-loss", "loss", 0.1)])),
            ("m00001", "member-b", _manifest([_result("b-loss", "loss", 0.2)])),
            ("m00002", "member-c", _manifest([_result("c-loss", "loss", 0.3)])),
        ],
    )
    manifest = root / "member-b" / "runevidence.json"
    if kind == "invalid":
        manifest.write_bytes(b"{not json")
    elif kind == "over-cap":
        from runevidence.locator_profiles import MAX_FILE_BYTES

        with manifest.open("wb") as handle:
            handle.truncate(MAX_FILE_BYTES + 1)
    elif kind == "missing":
        manifest.unlink()
    else:
        raise ValueError(kind)


# --- raw subprocess commands and reference --------------------------------


_MATRIX_REFERENCE = r"""
import json
import sys
from pathlib import Path

from runevidence.workspace import WorkspaceError, load_workspace
from runevidence.workspace_consumers import matrix_data

root = Path(sys.argv[1])
latest = sys.argv[2] == "1"
try:
    loaded = load_workspace(root)
except WorkspaceError as exc:
    payload = {
        "format": "rungraph-error",
        "version": "0.1",
        "command": "matrix",
        "error": {"code": "workspace", "message": str(exc)},
        "exit_code": 2,
    }
    print(json.dumps(payload, indent=2, sort_keys=False))
    raise SystemExit(2)
payload = matrix_data(loaded, latest=latest)
print(json.dumps(payload, indent=2, sort_keys=False))
raise SystemExit(0)
"""


def _matrix_command(root: Path, extra: tuple[str, ...]) -> list[str]:
    return [
        sys.executable,
        "-m",
        "runevidence.rungraph_cli",
        "matrix",
        str(root),
        *extra,
    ]


def _flagmark_matrix_command(root: Path, extra: tuple[str, ...]) -> list[str]:
    return [
        sys.executable,
        "-m",
        "runevidence.flagmark_cli",
        "workspace",
        "matrix",
        str(root),
        *extra,
    ]


def _run_raw(arguments: list[str], *, source_root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        arguments,
        cwd=str(ROOT),
        env=_environment(source_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def _reference(root: Path, *, latest: bool) -> subprocess.CompletedProcess:
    return _run_raw(
        [
            sys.executable,
            "-c",
            _MATRIX_REFERENCE,
            str(root),
            "1" if latest else "0",
        ]
    )


RAW_CASES = [
    ("plain-default", _plain_workspace, False, ()),
    ("plain-json", _plain_workspace, False, ("--json",)),
    ("latest-default", _plain_workspace, True, ("--latest",)),
    ("latest-json", _plain_workspace, True, ("--latest", "--json")),
    ("latest-ties", _tie_workspace, True, ("--latest", "--json")),
    ("mixed-steps-plain", _mixed_steps_workspace, False, ("--json",)),
    ("mixed-steps-latest", _mixed_steps_workspace, True, ("--latest", "--json")),
    ("mixed-values", _mixed_values_workspace, False, ("--json",)),
    ("empty-default", _empty_workspace, False, ()),
    ("empty-latest", _empty_workspace, True, ("--latest", "--json")),
    ("non-ascii", _non_ascii_workspace, False, ("--json",)),
    ("reordered-declarations", _reordered_workspace, False, ("--json",)),
    ("failing-invalid", lambda root: _write_failing_workspace(root, "invalid"), False, ("--json",)),
    ("failing-over-cap", lambda root: _write_failing_workspace(root, "over-cap"), False, ("--json",)),
    ("failing-missing", lambda root: _write_failing_workspace(root, "missing"), False, ("--json",)),
]


@pytest.mark.parametrize(
    "name,builder,latest,extra",
    RAW_CASES,
    ids=[item[0] for item in RAW_CASES],
)
def test_matrix_json_raw_bytes_match_whole_document_reference(
    tmp_path: Path,
    name: str,
    builder,
    latest: bool,
    extra: tuple[str, ...],
):
    """Raw subprocess bytes match the whole-document public encoder."""
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(_matrix_command(root, extra))
    reference = _reference(root, latest=latest)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "builder,name,latest,extra",
    [
        (_plain_workspace, "default", False, ()),
        (_plain_workspace, "json", False, ("--json",)),
        (_plain_workspace, "latest", True, ("--latest", "--json")),
        (_mixed_values_workspace, "mixed-values", False, ("--json",)),
        (_reordered_workspace, "reordered", False, ("--json",)),
    ],
)
def test_flagmark_workspace_matrix_raw_bytes_match_reference(
    tmp_path: Path,
    builder,
    name: str,
    latest: bool,
    extra: tuple[str, ...],
):
    """The FlagMark workspace matrix entry point matches the reference bytes."""
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(_flagmark_matrix_command(root, extra))
    reference = _reference(root, latest=latest)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


def test_text_output_and_text_precedence_are_unchanged(tmp_path: Path):
    """--text wins over --json, for both flags and for text alone."""
    root = tmp_path / "fixture"
    _plain_workspace(root)
    text = _run_raw(_matrix_command(root, ("--text",)))
    both = _run_raw(_matrix_command(root, ("--text", "--json")))
    default = _run_raw(_matrix_command(root, ("--json",)))
    assert text.returncode == both.returncode == default.returncode == 0
    assert text.stderr == both.stderr == default.stderr == b""
    assert text.stdout == both.stdout
    assert text.stdout.startswith(f"Metrics: accuracy, loss{EOL.decode()}".encode())
    assert text.stdout != default.stdout
    assert json.loads(default.stdout)["format"] == "rungraph-matrix"


def test_empty_matrix_and_counter_semantics(tmp_path: Path):
    root = tmp_path / "empty"
    _empty_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--json",)))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload == {
        "format": "rungraph-matrix",
        "version": "0.1",
        "metrics": [],
        "latest": False,
        "cells": [],
        "missing": 0,
        "non_numeric": 0,
        "ambiguous": 0,
        "exit_code": 0,
    }
    assert completed.stdout.endswith(EOL)


def test_mixed_values_counters_and_cells(tmp_path: Path):
    root = tmp_path / "mixed"
    _mixed_values_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--json",)))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metrics"] == [
        "amb",
        "caf\u00e9",
        "count",
        "flag",
        "inf",
        "nan",
        "ninf",
        "note",
        "nullable",
        "ok",
        "other",
        "weights",
    ]
    assert payload["missing"] == 12
    assert payload["non_numeric"] == 7
    assert payload["ambiguous"] == 1
    cells = {
        (cell["member"], cell["run"], cell["metric"]): cell
        for cell in payload["cells"]
    }
    assert len(cells) == 2 * 12
    assert {key[:2] for key in cells} == {
        ("m00000", "run-a"),
        ("m00001", "run-b"),
    }
    assert not any(cell["run"] == "run-empty" for cell in payload["cells"])
    assert cells[("m00000", "run-a", "nullable")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "nullable")]["value"] is None
    assert "step" not in cells[("m00000", "run-a", "nullable")]
    assert cells[("m00000", "run-a", "flag")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "flag")]["value"] is True
    assert cells[("m00000", "run-a", "note")]["value"] == 'caf\u00e9 "quote"'
    assert cells[("m00000", "run-a", "nan")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "inf")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "ninf")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "weights")]["state"] == "non-numeric"
    assert cells[("m00000", "run-a", "weights")]["value"]["kind"] == "tf2-histogram"
    assert cells[("m00000", "run-a", "amb")]["state"] == "ambiguous"
    assert "value" not in cells[("m00000", "run-a", "amb")]
    assert "step" not in cells[("m00000", "run-a", "amb")]
    assert cells[("m00001", "run-b", "other")]["state"] == "value"
    assert cells[("m00001", "run-b", "other")]["value"] == 4.0
    assert cells[("m00000", "run-a", "other")]["state"] == "missing"
    assert "value" not in cells[("m00000", "run-a", "other")]
    assert "step" not in cells[("m00000", "run-a", "other")]
    assert len(payload["cells"]) == payload["missing"] + payload["non_numeric"] + payload["ambiguous"] + 4


def test_latest_ties_are_ambiguous_without_value_or_step(tmp_path: Path):
    root = tmp_path / "ties"
    _tie_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--latest", "--json")))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metrics"] == ["acc"]
    assert payload["ambiguous"] == 2
    assert payload["missing"] == 0
    assert payload["non_numeric"] == 0
    assert len(payload["cells"]) == 2
    for cell in payload["cells"]:
        assert cell["state"] == "ambiguous"
        assert "value" not in cell
        assert "step" not in cell


def test_mixed_steps_latest_keeps_step_zero_and_unstepped_fallback(tmp_path: Path):
    root = tmp_path / "steps"
    _mixed_steps_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--latest", "--json")))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metrics"] == ["loss", "lr", "plain", "score"]
    assert payload["missing"] == 2
    assert payload["ambiguous"] == 1
    assert payload["non_numeric"] == 0
    cells = {
        (cell["member"], cell["run"], cell["metric"]): cell
        for cell in payload["cells"]
    }
    assert cells[("m00000", "run-a", "loss")] == {
        "member": "m00000",
        "run": "run-a",
        "metric": "loss",
        "state": "value",
        "value": 0.3,
        "step": 10,
    }
    assert cells[("m00000", "run-a", "lr")]["step"] == 0
    assert cells[("m00000", "run-a", "plain")]["value"] == 1.0
    assert "step" not in cells[("m00000", "run-a", "plain")]
    assert cells[("m00001", "run-a", "loss")]["value"] == 0.8
    assert "step" not in cells[("m00001", "run-a", "loss")]
    assert cells[("m00001", "run-a", "lr")]["value"] == 0.01
    assert cells[("m00001", "run-a", "lr")]["step"] == 5
    assert cells[("m00000", "run-a", "score")]["state"] == "ambiguous"
    assert "value" not in cells[("m00000", "run-a", "score")]


def test_latest_non_numeric_stepped_cells_keep_value_then_step_key_order(
    tmp_path: Path,
):
    root = tmp_path / "latest-non-numeric"
    _latest_non_numeric_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--latest", "--json")))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metrics"] == ["flag", "note"]
    assert payload["missing"] == 0
    assert payload["non_numeric"] == 2
    assert payload["ambiguous"] == 0
    assert len(payload["cells"]) == 2
    assert list(payload["cells"][0]) == [
        "member",
        "run",
        "metric",
        "state",
        "value",
        "step",
    ]
    assert payload["cells"][0] == {
        "member": "m00000",
        "run": "run-a",
        "metric": "flag",
        "state": "non-numeric",
        "value": True,
        "step": 1,
    }
    assert list(payload["cells"][1]) == [
        "member",
        "run",
        "metric",
        "state",
        "value",
        "step",
    ]
    assert payload["cells"][1] == {
        "member": "m00000",
        "run": "run-a",
        "metric": "note",
        "state": "non-numeric",
        "value": "new",
        "step": 3,
    }


# --- Windows CRLF text stdout simulation ----------------------------------


_CRLF_WRAPPER = r"""
import runpy
import sys

sys.stdout.reconfigure(newline="\r\n")
module = sys.argv[1]
sys.argv = [module, *sys.argv[2:]]
runpy.run_module(module, run_name="__main__", alter_sys=False)
"""

_CRLF_REFERENCE = (
    "import sys\nsys.stdout.reconfigure(newline='\\r\\n')\n" + _MATRIX_REFERENCE
)


def test_raw_bytes_match_under_simulated_crlf_stdout(tmp_path: Path):
    """A reconfigured CRLF text stdout preserves byte parity."""
    plain = tmp_path / "plain"
    _plain_workspace(plain)
    latest = tmp_path / "latest"
    _mixed_steps_workspace(latest)
    cases = [
        (
            "workspace-json",
            "runevidence.rungraph_cli",
            ["matrix", str(plain), "--json"],
            _matrix_command(plain, ("--json",)),
            False,
        ),
        (
            "workspace-latest",
            "runevidence.rungraph_cli",
            ["matrix", str(latest), "--latest"],
            _matrix_command(latest, ("--latest",)),
            True,
        ),
        (
            "flagmark-workspace",
            "runevidence.flagmark_cli",
            ["workspace", "matrix", str(plain), "--json"],
            _flagmark_matrix_command(plain, ("--json",)),
            False,
        ),
    ]
    for name, module, arguments, normal_command, is_latest in cases:
        root = latest if is_latest else plain
        normal = _run_raw(normal_command)
        crlf = _run_raw(
            [sys.executable, "-c", _CRLF_WRAPPER, module, *arguments]
        )
        crlf_reference = _run_raw(
            [
                sys.executable,
                "-c",
                _CRLF_REFERENCE,
                str(root),
                "1" if is_latest else "0",
            ]
        )
        assert crlf.returncode == normal.returncode, (name, crlf.stderr)
        expected = normal.stdout.replace(EOL, b"\r\n")
        assert crlf.stdout == expected, name
        assert crlf.stdout == crlf_reference.stdout, (
            name,
            crlf.stdout,
            crlf_reference.stdout,
        )
        assert crlf.stderr == b"", (name, crlf.stderr)
        assert b"\r\n" in crlf.stdout, name


# --- encoder, writer and public API shape ---------------------------------


def test_matrix_encoder_flags_and_shared_writer_list_trailer():
    """Matrix keeps _print_json flags; writer list fields and trailers stream."""
    from runevidence import workspace_consumers as consumers
    from runevidence.run_inventory import _write_runs_json_document

    nan = float("nan")
    assert consumers._encode_workspace_matrix_json(nan) == "NaN"
    assert consumers._encode_workspace_matrix_json(float("inf")) == "Infinity"
    assert consumers._encode_workspace_matrix_json("caf\u00e9") == '"caf\\u00e9"'
    assert "NaN" in "".join(
        consumers._encode_workspace_matrix_json_chunks({"value": nan})
    )

    for metrics in ([], ["caf\u00e9", "loss"]):
        stream = io.StringIO()
        counts = {"missing": 0}

        def cells():
            counts["missing"] += 1
            yield {
                "member": "m00000",
                "run": "run-a",
                "metric": "loss",
                "state": "missing",
            }

        _write_runs_json_document(
            stream,
            header=(
                ("format", "rungraph-matrix"),
                ("version", "0.1"),
                ("metrics", metrics),
                ("latest", True),
            ),
            rows=cells(),
            exit_code=0,
            encode=consumers._encode_workspace_matrix_json,
            encode_chunks=consumers._encode_workspace_matrix_json_chunks,
            array_key="cells",
            list_fields=("metrics",),
            trailing=lambda: (("missing", counts["missing"]),),
        )
        expected = {
            "format": "rungraph-matrix",
            "version": "0.1",
            "metrics": metrics,
            "latest": True,
            "cells": [
                {
                    "member": "m00000",
                    "run": "run-a",
                    "metric": "loss",
                    "state": "missing",
                }
            ],
            "missing": 1,
            "exit_code": 0,
        }
        assert stream.getvalue() == json.dumps(expected, indent=2) + "\n"


def test_public_matrix_api_signatures_and_text_path_stay_eager():
    import inspect

    import runevidence.workspace_consumers as consumers

    matrix_signature = inspect.signature(consumers.matrix_data)
    assert list(matrix_signature.parameters) == ["loaded", "latest"]
    assert matrix_signature.parameters["latest"].kind is inspect.Parameter.KEYWORD_ONLY
    assert matrix_signature.return_annotation == "dict[str, Any]"

    streamed_signature = inspect.signature(consumers._matrix_streamed)
    assert list(streamed_signature.parameters) == ["root", "members", "latest"]
    assert streamed_signature.parameters["latest"].kind is inspect.Parameter.KEYWORD_ONLY
    assert streamed_signature.return_annotation == "dict[str, Any]"

    stream_signature = inspect.signature(consumers._matrix_json_stream)
    assert list(stream_signature.parameters) == ["root", "members", "latest", "out"]


# --- ordering, traces and failure-specific counts -------------------------


_TRACE_CHILD = r"""
import io
import json
import os
import sys
from pathlib import Path

import runevidence.manifest as manifest_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module

trace = []
state = {"first": None}
real_read = workspace_module.read_member_manifest
real_parse = manifest_module.parse_manifest_source


def read_member_manifest(root, item):
    trace.append(["read", item.member.id])
    return real_read(root, item)


def parse_manifest_source(path, source):
    trace.append(["parse", Path(path).parent.name])
    return real_parse(path, source)


class Capture(io.StringIO):
    def write(self, text):
        if state["first"] is None:
            state["first"] = list(trace)
        return super().write(text)


workspace_module.read_member_manifest = read_member_manifest
manifest_module.parse_manifest_source = parse_manifest_source
capture = Capture()
saved = sys.stdout
sys.stdout = capture
try:
    code = cli_module.main(sys.argv[1:])
finally:
    sys.stdout = saved
Path(os.environ["RUNEVIDENCE_MATRIX_COUNT_FILE"]).write_text(
    json.dumps(
        {
            "code": code,
            "trace": trace,
            "first_write_trace": state["first"],
            "output": capture.getvalue(),
        }
    ),
    encoding="utf-8",
)
raise SystemExit(code)
"""


def _trace_run(
    root: Path,
    arguments: list[str],
    count_path: Path,
) -> tuple[int, list, list, str]:
    environment = _environment()
    environment["RUNEVIDENCE_MATRIX_COUNT_FILE"] = str(count_path)
    completed = subprocess.run(
        [sys.executable, "-c", _TRACE_CHILD, *arguments],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    counts = json.loads(count_path.read_text(encoding="utf-8"))
    assert completed.returncode == counts["code"], completed.stderr
    assert completed.stderr == b""
    return (
        counts["code"],
        counts["trace"],
        counts["first_write_trace"],
        counts["output"],
    )


def test_declaration_order_reads_finish_before_first_byte(tmp_path: Path):
    """All N reads and parses complete in declaration order before output."""
    root = tmp_path / "fixture"
    _reordered_workspace(root)
    code, trace, first_write_trace, output = _trace_run(
        root,
        ["matrix", str(root), "--json"],
        tmp_path / "counts.json",
    )
    assert code == 0
    expected_trace = [
        ["read", "m00002"],
        ["parse", "member-c"],
        ["read", "m00000"],
        ["parse", "member-a"],
        ["read", "m00001"],
        ["parse", "member-b"],
    ]
    assert trace == expected_trace
    assert first_write_trace == expected_trace
    payload = json.loads(output)
    assert [
        (cell["member"], cell["run"], cell["metric"], cell["state"])
        for cell in payload["cells"]
    ] == [
        ("m00000", "run-a", "accuracy", "value"),
        ("m00000", "run-a", "loss", "value"),
        ("m00001", "run-a", "accuracy", "value"),
        ("m00001", "run-a", "loss", "missing"),
        ("m00002", "run-a", "accuracy", "missing"),
        ("m00002", "run-a", "loss", "value"),
    ]


def test_cell_order_is_literal_for_interleaved_runs_and_non_adjacent_duplicates(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _cell_order_workspace(root)
    completed = _run_raw(_matrix_command(root, ("--json",)))
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metrics"] == ["accuracy", "loss"]
    assert payload["missing"] == 1
    assert payload["ambiguous"] == 2
    assert payload["non_numeric"] == 0
    assert [
        (cell["member"], cell["run"], cell["metric"], cell["state"])
        for cell in payload["cells"]
    ] == [
        ("m00000", "run-a", "accuracy", "value"),
        ("m00000", "run-a", "loss", "ambiguous"),
        ("m00000", "run-b", "accuracy", "value"),
        ("m00000", "run-b", "loss", "ambiguous"),
        ("m00001", "run-a", "accuracy", "missing"),
        ("m00001", "run-a", "loss", "value"),
    ]


_PREWRITE_CHILD = r"""
import io
import json
import os
import sys
from pathlib import Path

import runevidence.rungraph_cli as cli_module
import runevidence.workspace_consumers as consumers

events = []
state = {"first_write": None}
real_finalize = consumers._finalize_rows
real_metrics = consumers._matrix_metrics
real_cells = consumers._matrix_cells


def traced_finalize(*args, **kwargs):
    events.append("finalize:start")
    result = real_finalize(*args, **kwargs)
    events.append("finalize:done")
    return result


def traced_metrics(*args, **kwargs):
    events.append("metrics:start")
    result = real_metrics(*args, **kwargs)
    events.append("metrics:done")
    return result


def traced_cells(*args, **kwargs):
    events.append("cells:start")
    yield from real_cells(*args, **kwargs)
    events.append("cells:done")


class Capture(io.StringIO):
    def write(self, text):
        if state["first_write"] is None:
            state["first_write"] = list(events)
        return super().write(text)


consumers._finalize_rows = traced_finalize
consumers._matrix_metrics = traced_metrics
consumers._matrix_cells = traced_cells
capture = Capture()
saved = sys.stdout
sys.stdout = capture
try:
    code = cli_module.main(["matrix", os.environ["RUNEVIDENCE_PREWRITE_ROOT"], "--json"])
finally:
    sys.stdout = saved
Path(os.environ["RUNEVIDENCE_PREWRITE_REPORT"]).write_text(
    json.dumps(
        {
            "code": code,
            "events": events,
            "first_write": state["first_write"],
            "output": capture.getvalue(),
        }
    ),
    encoding="utf-8",
)
raise SystemExit(code)
"""


def test_finalization_and_metric_collection_finish_before_first_write(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _cell_order_workspace(root)
    report = tmp_path / "prewrite.json"
    environment = _environment()
    environment["RUNEVIDENCE_PREWRITE_ROOT"] = str(root)
    environment["RUNEVIDENCE_PREWRITE_REPORT"] = str(report)
    completed = subprocess.run(
        [sys.executable, "-c", _PREWRITE_CHILD],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == b""
    observed = json.loads(report.read_text(encoding="utf-8"))
    assert observed["first_write"] == [
        "finalize:start",
        "finalize:done",
        "metrics:start",
        "metrics:done",
    ]
    assert observed["events"] == [
        "finalize:start",
        "finalize:done",
        "metrics:start",
        "metrics:done",
        "cells:start",
        "cells:done",
    ]
    assert len(json.loads(observed["output"])["cells"]) == 6


def test_failing_member_counts_and_declaration_order_before_first_byte(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _write_workspace(
        root,
        [
            ("m00002", "member-c", _manifest([_result("c-loss", "loss", 0.3)])),
            ("m00001", "member-b", _manifest([_result("b-loss", "loss", 0.2)])),
            ("m00000", "member-a", _manifest([_result("a-loss", "loss", 0.1)])),
        ],
    )
    invalid = root / "member-b" / "runevidence.json"
    invalid.write_bytes(b"{not json")
    code, trace, first_write_trace, output = _trace_run(
        root,
        ["matrix", str(root), "--json"],
        tmp_path / "counts-invalid.json",
    )
    assert code == 0
    expected_trace = [
        ["read", "m00002"],
        ["parse", "member-c"],
        ["read", "m00001"],
        ["parse", "member-b"],
        ["read", "m00000"],
        ["parse", "member-a"],
    ]
    assert trace == expected_trace
    assert first_write_trace == expected_trace
    payload = json.loads(output)
    assert payload["metrics"] == ["loss"]
    assert payload["missing"] == 0
    assert len(payload["cells"]) == 2
    assert {cell["member"] for cell in payload["cells"]} == {"m00000", "m00002"}

    from runevidence.locator_profiles import MAX_FILE_BYTES

    over_cap = tmp_path / "over-cap"
    _write_workspace(
        over_cap,
        [
            ("m00002", "member-c", _manifest([_result("c-loss", "loss", 0.3)])),
            ("m00001", "member-b", _manifest([_result("b-loss", "loss", 0.2)])),
            ("m00000", "member-a", _manifest([_result("a-loss", "loss", 0.1)])),
        ],
    )
    with (over_cap / "member-b" / "runevidence.json").open("wb") as handle:
        handle.truncate(MAX_FILE_BYTES + 1)
    code, trace, first_write_trace, output = _trace_run(
        over_cap,
        ["matrix", str(over_cap), "--json"],
        tmp_path / "counts-over-cap.json",
    )
    assert code == 0
    assert trace == [
        ["read", "m00002"],
        ["parse", "member-c"],
        ["read", "m00001"],
        ["read", "m00000"],
        ["parse", "member-a"],
    ]
    assert first_write_trace == trace

    missing = tmp_path / "missing"
    _write_failing_workspace(missing, "missing")
    code, trace, first_write_trace, output = _trace_run(
        missing,
        ["matrix", str(missing), "--json"],
        tmp_path / "counts-missing.json",
    )
    assert code == 2
    assert trace == []
    assert first_write_trace == []
    assert json.loads(output)["error"]["code"] == "workspace"


# --- mid-stream failure, capped stdout and broken pipe --------------------


_INJECT_CHILD = r"""
import os
import sys

if os.environ.get("RUNEVIDENCE_MATRIX_CRLF") == "1":
    sys.stdout.reconfigure(newline="\r\n")

import runevidence.rungraph_cli as cli_module
import runevidence.workspace_consumers as consumers
from runevidence.workspace import WorkspaceError

mode = os.environ["RUNEVIDENCE_MATRIX_INJECT"]
real_cells = consumers._matrix_cells


def injected_cells(*args, **kwargs):
    iterator = real_cells(*args, **kwargs)
    yield next(iterator)
    if mode == "workspace":
        raise WorkspaceError("injected matrix stream failure")
    raise RuntimeError("injected matrix mid-cell failure")


consumers._matrix_cells = injected_cells
raise SystemExit(cli_module.main(sys.argv[1:]))
"""


def _injected_matrix(
    root: Path,
    mode: str,
    *,
    crlf: bool = False,
) -> subprocess.CompletedProcess:
    environment = _environment()
    environment["RUNEVIDENCE_MATRIX_INJECT"] = mode
    if crlf:
        environment["RUNEVIDENCE_MATRIX_CRLF"] = "1"
    return subprocess.run(
        [sys.executable, "-c", _INJECT_CHILD, "matrix", str(root), "--json"],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def test_a_mid_cell_failure_keeps_partial_stdout_and_no_envelope(tmp_path: Path):
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_matrix(root, "runtime")
    assert completed.returncode != 0
    header = b'{\n  "format": "rungraph-matrix"'.replace(b"\n", EOL)
    assert completed.stdout.startswith(header)
    assert b'"cells": [' in completed.stdout
    assert b'"member"' in completed.stdout
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"injected matrix mid-cell failure" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout
    assert not completed.stdout.endswith(b"}" + EOL)


_ENCODER_FAILURE_CHILD = r"""
import os
import sys

import runevidence.rungraph_cli as cli_module
import runevidence.workspace_consumers as consumers

real_encode_chunks = consumers._encode_workspace_matrix_json_chunks
state = {"value_cells": 0}


def failing_encode_chunks(value):
    if isinstance(value, dict) and value.get("state") == "value":
        state["value_cells"] += 1
        if state["value_cells"] == 2:
            raise TypeError("injected matrix cell encoder failure")
    return real_encode_chunks(value)


consumers._encode_workspace_matrix_json_chunks = failing_encode_chunks
raise SystemExit(
    cli_module.main(
        ["matrix", os.environ["RUNEVIDENCE_ENCODER_FAILURE_ROOT"], "--json"]
    )
)
"""


def test_a_cell_encoder_failure_mid_stream_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _plain_workspace(root)
    environment = _environment()
    environment["RUNEVIDENCE_ENCODER_FAILURE_ROOT"] = str(root)
    completed = subprocess.run(
        [sys.executable, "-c", _ENCODER_FAILURE_CHILD],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    assert completed.returncode != 0
    header = b'{\n  "format": "rungraph-matrix"'.replace(b"\n", EOL)
    assert completed.stdout.startswith(header)
    assert b'"cells": [' in completed.stdout
    assert b'"metric": "accuracy"' in completed.stdout
    assert b'"state": "value"' in completed.stdout
    assert not completed.stdout.endswith(b"}" + EOL)
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"TypeError: injected matrix cell encoder failure" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout


def test_a_workspace_error_after_the_first_byte_is_reraised(tmp_path: Path):
    """cmd_matrix turns a post-byte WorkspaceError into a RuntimeError."""
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_matrix(root, "workspace")
    assert completed.returncode != 0
    header = b'{\n  "format": "rungraph-matrix"'.replace(b"\n", EOL)
    assert completed.stdout.startswith(header)
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"matrix stream failed after output began" in completed.stderr
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout


def test_mid_cell_failure_prefixes_under_simulated_crlf_stdout(tmp_path: Path):
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_matrix(root, "runtime", crlf=True)
    assert completed.returncode != 0
    assert completed.stdout.startswith(b'{\r\n  "format": "rungraph-matrix"')
    assert not completed.stdout.endswith(b"}\r\n")
    assert b'"format": "rungraph-error"' not in completed.stdout
    assert b"injected matrix mid-cell failure" in completed.stderr


@pytest.mark.skipif(
    os.name != "posix",
    reason="the capped-stdout rows need POSIX RLIMIT_FSIZE",
)
def test_a_capped_stdout_write_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    import resource

    root = tmp_path / "fixture"
    _wide_workspace(root)
    output = tmp_path / "capped-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (CAPPED_STDOUT_LIMIT, CAPPED_STDOUT_LIMIT),
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "runevidence.rungraph_cli", "matrix", str(root), "--json"],
            cwd=str(ROOT),
            env=_environment(),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )
    partial = output.read_bytes()
    assert len(partial) == CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-matrix"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"OSError" in completed.stderr
    assert b"File too large" in completed.stderr
    assert b'"format": "rungraph-error"' not in partial
    assert completed.returncode != 0


@pytest.mark.skipif(
    os.name != "posix",
    reason="the capped-stdout rows need POSIX RLIMIT_FSIZE",
)
def test_a_capped_stdout_flush_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    import resource

    root = tmp_path / "fixture"
    _small_workspace(root)
    output = tmp_path / "capped-flush-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (SMALL_CAPPED_STDOUT_LIMIT, SMALL_CAPPED_STDOUT_LIMIT),
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "runevidence.rungraph_cli", "matrix", str(root), "--json"],
            cwd=str(ROOT),
            env=_environment(),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )
    partial = output.read_bytes()
    assert len(partial) == SMALL_CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-matrix"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"OSError" in completed.stderr
    assert b"File too large" in completed.stderr
    assert b'"format": "rungraph-error"' not in partial
    assert completed.returncode != 0


class _BrokenPipeStream:
    def __init__(self, *, fail_on: str) -> None:
        self.fail_on = fail_on
        self.chunks: list[str] = []
        self.closed = False
        self._fileno: int | None = None

    def write(self, text: str) -> int:
        if self.fail_on == "write":
            raise BrokenPipeError("closed pipe")
        self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        if self.fail_on == "flush":
            raise BrokenPipeError("closed pipe")

    def fileno(self) -> int:
        if self._fileno is None:
            self._fileno = os.open(os.devnull, os.O_WRONLY)
        return self._fileno

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True
        if self._fileno is not None:
            fd = self._fileno
            self._fileno = None
            os.close(fd)

    def reconfigure(self, **kwargs) -> None:
        pass


@pytest.mark.parametrize("failure", ["write", "flush"])
def test_broken_pipe_is_handled_on_workspace_matrix_json_route(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
):
    """A broken output pipe returns the route's handled exit."""
    import runevidence.rungraph_cli as cli_module

    root = tmp_path / "fixture"
    _plain_workspace(root)
    stream = _BrokenPipeStream(fail_on=failure)
    monkeypatch.setattr(sys, "stdout", stream)
    code = cli_module.main(["matrix", str(root), "--json"])
    assert code == 1, failure
    if failure == "write":
        assert stream.chunks == []
    else:
        assert "".join(stream.chunks).endswith("}\n")
    assert stream.closed


def test_matrix_json_stream_lets_broken_pipe_propagate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The private matrix stream surfaces BrokenPipeError to its caller."""
    from runevidence.rungraph_cli import _load_workspace_core
    from runevidence.workspace_consumers import _matrix_json_stream

    root = tmp_path / "fixture"
    _plain_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    for failure in ("write", "flush"):
        stream = _BrokenPipeStream(fail_on=failure)
        with pytest.raises(BrokenPipeError):
            _matrix_json_stream(root, members, out=stream)
    for failure in ("write", "flush"):
        stream = _BrokenPipeStream(fail_on=failure)
        monkeypatch.setattr(sys, "stdout", stream)
        with pytest.raises(BrokenPipeError):
            _matrix_json_stream(root, members)


def test_matrix_json_stream_direct_call_matches_reference(tmp_path: Path):
    from runevidence.rungraph_cli import _load_workspace_core
    from runevidence.workspace_consumers import _matrix_json_stream

    root = tmp_path / "fixture"
    _mixed_values_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    stream = io.StringIO()
    assert _matrix_json_stream(root, members, out=stream) == 0
    reference = _reference(root, latest=False)
    expected = stream.getvalue().replace("\n", os.linesep).encode("utf-8")
    assert expected == reference.stdout


# --- optional out-of-tree base differential -------------------------------


@pytest.fixture(scope="session")
def matrix_base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs when a base tree is provided")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    assert (root / "src" / "runevidence" / "workspace_consumers.py").is_file()
    return root.resolve()


@pytest.mark.parametrize(
    "name,builder,latest,extra",
    RAW_CASES,
    ids=[item[0] for item in RAW_CASES],
)
def test_matrix_json_raw_bytes_match_base_source(
    matrix_base_root: Path,
    tmp_path: Path,
    name: str,
    builder,
    latest: bool,
    extra: tuple[str, ...],
):
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(_matrix_command(root, extra))
    base = _run_raw(_matrix_command(root, extra), source_root=matrix_base_root)
    assert head.returncode == base.returncode, name
    assert head.stdout == base.stdout, (name, head.stdout, base.stdout)
    assert head.stderr == base.stderr, name


# --- workspace matrix text-mode streaming ---------------------------------

_MATRIX_TEXT_REFERENCE = r"""
import json
import sys
from pathlib import Path

from runevidence.workspace import WorkspaceError, _load_workspace_core
from runevidence.workspace_consumers import _matrix_streamed
from runevidence.rungraph_cli import _format_matrix

root = Path(sys.argv[1])
latest = sys.argv[2] == "1"
try:
    root, path, document, members = _load_workspace_core(root)
except WorkspaceError as exc:
    payload = {
        "format": "rungraph-error",
        "version": "0.1",
        "command": "matrix",
        "error": {"code": "workspace", "message": str(exc)},
        "exit_code": 2,
    }
    print(json.dumps(payload, indent=2, sort_keys=False))
    raise SystemExit(2)
print(_format_matrix(_matrix_streamed(root, members, latest=latest)))
raise SystemExit(0)
"""


def _text_reference(root: Path, *, latest: bool) -> subprocess.CompletedProcess:
    return _run_raw(
        [
            sys.executable,
            "-c",
            _MATRIX_TEXT_REFERENCE,
            str(root),
            "1" if latest else "0",
        ]
    )


TEXT_CASES = [
    ("plain-default", _plain_workspace, False),
    ("plain-latest", _plain_workspace, True),
    ("latest-ties", _tie_workspace, True),
    ("mixed-steps-plain", _mixed_steps_workspace, False),
    ("mixed-steps-latest", _mixed_steps_workspace, True),
    ("mixed-values", _mixed_values_workspace, False),
    ("empty-default", _empty_workspace, False),
    ("empty-latest", _empty_workspace, True),
    ("non-ascii", _non_ascii_workspace, False),
    ("reordered-declarations", _reordered_workspace, False),
    ("failing-invalid", lambda root: _write_failing_workspace(root, "invalid"), False),
    ("failing-over-cap", lambda root: _write_failing_workspace(root, "over-cap"), False),
    ("failing-missing", lambda root: _write_failing_workspace(root, "missing"), False),
    ("latest-nonnumeric", _latest_non_numeric_workspace, True),
]


@pytest.mark.parametrize(
    "name,builder,latest",
    TEXT_CASES,
    ids=[item[0] for item in TEXT_CASES],
)
def test_matrix_text_raw_bytes_match_whole_document_reference(
    tmp_path: Path, name: str, builder, latest: bool
):
    root = tmp_path / "fixture"
    builder(root)
    extra = ("--text", "--latest") if latest else ("--text",)
    head = _run_raw(_matrix_command(root, extra))
    reference = _text_reference(root, latest=latest)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "builder,name,latest",
    [
        (_plain_workspace, "default", False),
        (_plain_workspace, "latest", True),
        (_mixed_values_workspace, "mixed-values", False),
        (_reordered_workspace, "reordered", False),
        (_empty_workspace, "empty", False),
        (_non_ascii_workspace, "non-ascii", False),
    ],
)
def test_flagmark_workspace_matrix_text_raw_bytes_match_reference(
    tmp_path: Path, builder, name: str, latest: bool
):
    root = tmp_path / "fixture"
    builder(root)
    extra = ("--text", "--latest") if latest else ("--text",)
    head = _run_raw(_flagmark_matrix_command(root, extra))
    reference = _text_reference(root, latest=latest)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, name
    assert head.stderr == b"", name


def test_matrix_text_raw_bytes_under_simulated_crlf_stdout(tmp_path: Path):
    plain = tmp_path / "plain"
    _plain_workspace(plain)
    latest = tmp_path / "latest"
    _mixed_steps_workspace(latest)
    cases = [
        ("workspace-text", "runevidence.rungraph_cli", ["matrix", str(plain), "--text"], plain, False),
        ("workspace-latest-text", "runevidence.rungraph_cli", ["matrix", str(latest), "--text", "--latest"], latest, True),
        ("flagmark-workspace-text", "runevidence.flagmark_cli", ["workspace", "matrix", str(plain), "--text"], plain, False),
    ]
    for name, module, arguments, root, is_latest in cases:
        normal = _run_raw(_matrix_command(root, ("--text", "--latest") if is_latest else ("--text",)))
        crlf = _run_raw([sys.executable, "-c", _CRLF_WRAPPER, module, *arguments])
        crlf_reference = _run_raw(
            [
                sys.executable,
                "-c",
                "import sys\nsys.stdout.reconfigure(newline='\\r\\n')\n" + _MATRIX_TEXT_REFERENCE,
                str(root),
                "1" if is_latest else "0",
            ]
        )
        assert crlf.returncode == normal.returncode, (name, crlf.stderr)
        assert crlf.stdout == normal.stdout.replace(EOL, b"\r\n"), name
        assert crlf.stdout == crlf_reference.stdout, name
        assert crlf.stderr == b"", name
        assert b"\r\n" in crlf.stdout, name


def test_matrix_text_declaration_order_reads_finish_before_first_byte(tmp_path):
    root = tmp_path / "fixture"
    _reordered_workspace(root)
    code, trace, first_write_trace, output = _trace_run(
        root,
        ["matrix", str(root), "--text"],
        tmp_path / "counts-text.json",
    )
    assert code == 0
    expected_trace = [
        ["read", "m00002"],
        ["parse", "member-c"],
        ["read", "m00000"],
        ["parse", "member-a"],
        ["read", "m00001"],
        ["parse", "member-b"],
    ]
    assert trace == expected_trace
    assert first_write_trace == expected_trace
    reference = _text_reference(root, latest=False)
    assert reference.returncode == 0, reference.stderr
    assert output.startswith("Metrics: accuracy, loss")
    assert output.replace("\n", os.linesep).encode("utf-8") == reference.stdout


def test_matrix_text_resolves_stdout_at_call_time(tmp_path, monkeypatch):
    import runevidence.rungraph_cli as cli_module

    root = tmp_path / "fixture"
    _plain_workspace(root)
    reference = _run_raw(_matrix_command(root, ("--text",))).stdout
    for _ in range(2):
        stream = io.StringIO()
        monkeypatch.setattr(sys, "stdout", stream)
        assert cli_module.main(["matrix", str(root), "--text"]) == 0
        assert stream.getvalue().replace("\n", os.linesep).encode("utf-8") == reference


def test_matrix_text_stream_direct_call_matches_reference(tmp_path):
    from runevidence.rungraph_cli import _load_workspace_core, _matrix_text_stream

    root = tmp_path / "fixture"
    _mixed_values_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    stream = io.StringIO()
    assert _matrix_text_stream(root, members, out=stream) == 0
    expected = stream.getvalue().replace("\n", os.linesep).encode("utf-8")
    assert expected == _run_raw(_matrix_command(root, ("--text",))).stdout


_TEXT_INJECT_CHILD = r"""
import os
import sys

if os.environ.get("RUNEVIDENCE_MATRIX_CRLF") == "1":
    sys.stdout.reconfigure(newline="\r\n")

import runevidence.rungraph_cli as cli_module
from runevidence.workspace import WorkspaceError

mode = os.environ["RUNEVIDENCE_MATRIX_INJECT"]
after = int(os.environ.get("RUNEVIDENCE_MATRIX_INJECT_AFTER", "160"))
real_cells = cli_module._matrix_cells


def injected_cells(*args, **kwargs):
    iterator = real_cells(*args, **kwargs)
    for _ in range(after):
        yield next(iterator)
    if mode == "workspace":
        raise WorkspaceError("injected matrix stream failure")
    raise RuntimeError("injected matrix mid-cell failure")


cli_module._matrix_cells = injected_cells
raise SystemExit(cli_module.main(sys.argv[1:]))
"""


def _injected_text_matrix(root: Path, mode: str, *, crlf: bool = False):
    environment = _environment()
    environment["RUNEVIDENCE_MATRIX_INJECT"] = mode
    if crlf:
        environment["RUNEVIDENCE_MATRIX_CRLF"] = "1"
    return subprocess.run(
        [sys.executable, "-c", _TEXT_INJECT_CHILD, "matrix", str(root), "--text"],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def test_a_text_mid_cell_failure_keeps_partial_stdout_and_no_envelope(tmp_path):
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_text_matrix(root, "runtime")
    assert completed.returncode != 0
    assert completed.stdout.startswith(b"Metrics: ")
    assert b"\n  m00000/run-a metric-000:" in completed.stdout
    assert b"Missing:" not in completed.stdout
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"injected matrix mid-cell failure" in completed.stderr
    assert b"rungraph-error" not in completed.stderr


def test_a_text_workspace_error_after_first_byte_is_reraised(tmp_path):
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_text_matrix(root, "workspace")
    assert completed.returncode != 0
    assert completed.stdout.startswith(b"Metrics: ")
    assert b"Missing:" not in completed.stdout
    assert b"matrix stream failed after output began" in completed.stderr
    assert b"rungraph-error" not in completed.stderr


def test_text_mid_cell_failure_prefix_under_simulated_crlf_stdout(tmp_path):
    root = tmp_path / "fixture"
    _wide_workspace(root)
    completed = _injected_text_matrix(root, "runtime", crlf=True)
    assert completed.returncode != 0
    assert completed.stdout.startswith(b"Metrics: ")
    assert b"\r\n  m00000/run-a metric-000:" in completed.stdout
    assert b"Missing:" not in completed.stdout
    assert b"injected matrix mid-cell failure" in completed.stderr


class _TextBrokenPipeStream:
    def __init__(self, *, fail_on: str) -> None:
        self.fail_on = fail_on
        self.chunks: list[str] = []
        self.closed = False
        self._fileno: int | None = None

    def write(self, text: str) -> int:
        if self.fail_on == "write":
            raise BrokenPipeError("closed pipe")
        self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        if self.fail_on == "flush":
            raise BrokenPipeError("closed pipe")

    def fileno(self) -> int:
        if self._fileno is None:
            self._fileno = os.open(os.devnull, os.O_WRONLY)
        return self._fileno

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True
        if self._fileno is not None:
            fd = self._fileno
            self._fileno = None
            os.close(fd)

    def reconfigure(self, **kwargs) -> None:
        pass


@pytest.mark.parametrize("failure", ["write", "flush"])
def test_broken_pipe_is_handled_on_workspace_matrix_text_route(
    tmp_path, monkeypatch, failure: str
):
    import runevidence.rungraph_cli as cli_module

    root = tmp_path / "fixture"
    _plain_workspace(root)
    stream = _TextBrokenPipeStream(fail_on=failure)
    monkeypatch.setattr(sys, "stdout", stream)
    code = cli_module.main(["matrix", str(root), "--text"])
    assert code == 1, failure
    if failure == "write":
        assert stream.chunks == []
    else:
        assert "".join(stream.chunks).endswith(".\n")
    assert stream.closed


def test_matrix_text_stream_lets_broken_pipe_propagate(tmp_path, monkeypatch):
    from runevidence.rungraph_cli import _load_workspace_core, _matrix_text_stream

    root = tmp_path / "fixture"
    _plain_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    for failure in ("write", "flush"):
        stream = _TextBrokenPipeStream(fail_on=failure)
        with pytest.raises(BrokenPipeError):
            _matrix_text_stream(root, members, out=stream)
    for failure in ("write", "flush"):
        stream = _TextBrokenPipeStream(fail_on=failure)
        monkeypatch.setattr(sys, "stdout", stream)
        with pytest.raises(BrokenPipeError):
            _matrix_text_stream(root, members)


def test_matrix_text_stream_structure_pins():
    import ast
    import inspect

    import runevidence.rungraph_cli as cli_module

    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    def function(name: str) -> ast.FunctionDef:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        raise AssertionError(name)

    def calls(node: ast.AST, name: str) -> list[ast.Call]:
        return [
            item
            for item in ast.walk(node)
            if isinstance(item, ast.Call)
            and (
                (isinstance(item.func, ast.Name) and item.func.id == name)
                or (isinstance(item.func, ast.Attribute) and item.func.attr == name)
            )
        ]

    stream = function("_matrix_text_stream")
    assert len(calls(stream, "_stream_rows")) == 1
    assert len(calls(stream, "_finalize_rows")) == 1
    assert len(calls(stream, "_matrix_metrics")) == 1
    assert len(calls(stream, "_matrix_cells")) == 1
    assert len(calls(stream, "flush")) == 1
    for forbidden in ("_matrix_envelope", "_matrix_streamed", "_format_matrix", "matrix_data", "dumps", "_print_json", "print"):
        assert not calls(stream, forbidden), forbidden
    assert not any(isinstance(node, ast.ListComp) for node in ast.walk(stream))
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "list"
        for node in ast.walk(stream)
    )
    cmd = function("cmd_matrix")
    assert len(calls(cmd, "_matrix_text_stream")) == 1
    assert len(calls(cmd, "_matrix_json_stream")) == 1
    assert not calls(cmd, "_matrix_streamed")
    assert not calls(cmd, "_format_matrix")
    assert "out" in inspect.signature(cli_module._matrix_text_stream).parameters


def test_matrix_text_stream_closed_stdout_propagates(tmp_path):
    from runevidence.rungraph_cli import _load_workspace_core, _matrix_text_stream

    root = tmp_path / "fixture"
    _plain_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    stream = io.StringIO()
    stream.close()
    with pytest.raises(ValueError):
        _matrix_text_stream(root, members, out=stream)


@pytest.mark.parametrize(
    "name,builder,latest",
    TEXT_CASES,
    ids=[item[0] for item in TEXT_CASES],
)
def test_matrix_text_raw_bytes_match_base_source(
    matrix_base_root: Path,
    tmp_path: Path,
    name: str,
    builder,
    latest: bool,
):
    root = tmp_path / "fixture"
    builder(root)
    extra = ("--text", "--latest") if latest else ("--text",)
    head = _run_raw(_matrix_command(root, extra))
    base = _run_raw(_matrix_command(root, extra), source_root=matrix_base_root)
    assert head.returncode == base.returncode, (name, head.stderr)
    assert head.stdout == base.stdout, (name, head.stdout, base.stdout)
    assert head.stderr == base.stderr, name
