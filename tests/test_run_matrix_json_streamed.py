"""Streamed single-manifest matrix JSON wiring and parity tests."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence.cli import main
from runevidence.manifest import dump_manifest, load_manifest
from runevidence.models import Manifest, Project, Result, Run
from runevidence.run_matrix import (
    MatrixError,
    _write_metric_matrix_json,
    format_metric_matrix,
    metric_matrix,
)


def _manifest() -> Manifest:
    return Manifest(
        project=Project(id="demo", name="Demo"),
        runs=(
            Run(id="run-b", name="B\u00e9ta\nfake"),
            Run(id="run-a", name="Alpha"),
        ),
        results=(
            Result(id="r1", run_id="run-a", name="loss @ 5", value=0.9),
            Result(id="r2", run_id="run-a", name="loss @ 10", value=0.5),
            Result(id="r3", run_id="run-a", name="accuracy", value=0.8),
            Result(id="r4", run_id="run-b", name="loss @ 20", value=0.4),
            Result(
                id="r5",
                run_id="run-b",
                name="note",
                value="x" * 5000 + "\u2603\n\"\\",
            ),
            Result(id="r6", run_id="run-b", name="nothing", value=None),
            Result(id="r7", run_id="run-b", name="yes", value=True),
        ),
        artifacts=(),
    )


def _write_root(tmp_path: Path, manifest: Manifest) -> Path:
    root = tmp_path / "experiment"
    root.mkdir()
    (root / "runevidence.json").write_text(
        dump_manifest(manifest), encoding="utf-8", newline="\n"
    )
    return root


def _reference(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


class _CountingStream(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.write_calls = 0
        self.flush_calls = 0

    def write(self, value: str) -> int:
        self.write_calls += 1
        return super().write(value)

    def flush(self) -> None:
        self.flush_calls += 1
        super().flush()


class _BrokenStream(io.StringIO):
    def __init__(self, fail_after: int = 1) -> None:
        super().__init__()
        self.fail_after = fail_after
        self.write_calls = 0

    def write(self, value: str) -> int:
        if self.write_calls >= self.fail_after:
            raise BrokenPipeError("closed pipe")
        self.write_calls += 1
        return super().write(value)


class _BrokenStdout:
    def __init__(self, fail_on: str = "write") -> None:
        self.fail_on = fail_on
        self.chunks: list[str] = []
        self.closed = False
        self._fileno = None

    def write(self, value: str) -> int:
        if self.fail_on == "write":
            raise BrokenPipeError("closed pipe")
        self.chunks.append(value)
        return len(value)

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


def test_writer_matches_whole_document_json_for_contract_data():
    manifest = _manifest()
    data = metric_matrix(manifest, manifest_path="detached")
    stream = io.StringIO()
    _write_metric_matrix_json(data, out=stream)
    assert stream.getvalue() == _reference(data)
    assert stream.getvalue().endswith("\n")
    assert "\\u00e9" in stream.getvalue()


def test_writer_resolves_stdout_at_call_time_and_flushes(monkeypatch):
    data = {"format": "runevidence-matrix-v1", "runs": [], "metrics": []}
    stream = _CountingStream()
    monkeypatch.setattr("sys.stdout", stream)
    _write_metric_matrix_json(data)
    assert stream.getvalue() == _reference(data)
    assert stream.flush_calls == 1

    closed = io.StringIO()
    closed.close()
    with pytest.raises(ValueError):
        _write_metric_matrix_json(data, out=closed)


def test_writer_batches_large_document_and_discloses_partial_errors():
    data = {
        "runs": [
            {"run_id": f"run-{index:05d}", "values": [{"metric": "loss", "value": index}]}
            for index in range(1200)
        ]
    }
    stream = _CountingStream()
    _write_metric_matrix_json(data, out=stream)
    assert stream.getvalue() == _reference(data)
    assert stream.flush_calls == 1
    assert stream.write_calls <= len(stream.getvalue()) // 4096 + 6

    prefix_stub = {"a": list(range(2000)), "x": float("nan")}
    partial = io.StringIO()
    with pytest.raises(ValueError):
        _write_metric_matrix_json(prefix_stub, out=partial)
    assert partial.getvalue().startswith("{\n  \"a\": [\n")

    root_nan = io.StringIO()
    with pytest.raises(ValueError):
        _write_metric_matrix_json({"a": 1, "x": float("nan")}, out=root_nan)
    assert root_nan.getvalue() == ""

    broken = _BrokenStream()
    with pytest.raises(BrokenPipeError):
        _write_metric_matrix_json(data, out=broken)
    assert broken.getvalue().startswith("{")

    class _FlushBroken(io.StringIO):
        def flush(self) -> None:
            raise BrokenPipeError("closed pipe")

    with pytest.raises(BrokenPipeError):
        _write_metric_matrix_json(data, out=_FlushBroken())


def test_cli_matrix_json_matches_reference_for_edge_cases(tmp_path, monkeypatch):
    root = _write_root(tmp_path, _manifest())
    loaded = load_manifest(root / "runevidence.json")
    cases = [
        (),
        ("--run", "run-b", "--run", "run-a", "--metric", "loss", "--metric", "accuracy"),
        ("--latest",),
        ("--metric", "absent"),
    ]
    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    (empty_root / "runevidence.json").write_text(
        dump_manifest(Manifest(project=Project(id="p", name="P"), runs=(), results=(), artifacts=())),
        encoding="utf-8",
    )
    empty_loaded = load_manifest(empty_root / "runevidence.json")
    duplicate_root = tmp_path / "duplicate"
    duplicate_root.mkdir()
    (duplicate_root / "runevidence.json").write_text(
        dump_manifest(
            Manifest(
                project=Project(id="p", name="P"),
                runs=(Run(id="dup"), Run(id="dup")),
                results=(),
                artifacts=(),
            )
        ),
        encoding="utf-8",
    )
    for gate in (True, False):
        monkeypatch.setattr("runevidence.cli._STREAM_METRIC_MATRIX_JSON", gate)
        for extra in cases:
            stream = io.StringIO()
            monkeypatch.setattr("sys.stdout", stream)
            assert main(["matrix", str(root), "--json", *extra]) == 0
            data = metric_matrix(
                loaded.manifest,
                manifest_path=str(loaded.path),
                selected_runs=(
                    ["run-b", "run-a"] if "--run" in extra else None
                ),
                selected_metrics=(
                    ["loss", "accuracy"] if "--metric" in extra and "absent" not in extra
                    else ["absent"] if "--metric" in extra else None
                ),
                latest="--latest" in extra,
            )
            assert stream.getvalue() == _reference(data)

        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(empty_root), "--json"]) == 0
        assert stream.getvalue() == _reference(
            metric_matrix(empty_loaded.manifest, manifest_path=str(empty_loaded.path))
        )

        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(duplicate_root), "--json"]) == 2
        assert json.loads(stream.getvalue()) == {
            "ok": False,
            "exit_code": 2,
            "error": "duplicate run ID 'dup'; refusing ambiguous matrix",
        }

def _exec_env(source_root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    parts = [str(source_root / "src")]
    existing = environment.get("PYTHONPATH")
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def test_cli_unknown_run_and_no_metrics_match_reference(tmp_path, monkeypatch):
    root = _write_root(tmp_path, _manifest())
    no_metrics = tmp_path / "no-metrics"
    no_metrics.mkdir()
    (no_metrics / "runevidence.json").write_text(
        dump_manifest(
            Manifest(
                project=Project(id="p", name="P"),
                runs=(Run(id="a", name="A"),),
                results=(),
                artifacts=(),
            )
        ),
        encoding="utf-8",
    )
    loaded = load_manifest(no_metrics / "runevidence.json")
    expected = metric_matrix(loaded.manifest, manifest_path=str(loaded.path))
    for gate in (True, False):
        monkeypatch.setattr("runevidence.cli._STREAM_METRIC_MATRIX_JSON", gate)
        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(root), "--json", "--run", "absent"]) == 2
        assert stream.getvalue() == json.dumps(
            {"ok": False, "exit_code": 2, "error": "run 'absent' not found"},
            indent=2,
        ) + "\n"

        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(no_metrics), "--json"]) == 0
        assert stream.getvalue() == _reference(expected)

def test_cli_tensorboard_string_json_text_and_plain_text_unchanged(tmp_path, monkeypatch):
    root = tmp_path / "tb06"
    root.mkdir()
    document = {
        "schema_version": "0.6",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "name": "run"}],
        "artifacts": [
            {
                "id": "a",
                "path": "logs/e.tfevents",
                "sha256": "a" * 64,
                "size_bytes": 1,
                "run_id": "r",
            }
        ],
        "results": [
            {
                "id": "res",
                "run_id": "r",
                "name": "cfg @ 0 (text)",
                "value": "hello",
                "artifact_id": "a",
                "locator": {
                    "kind": "tensorboard-string",
                    "tag": "cfg",
                    "step": 0,
                    "occurrence": 0,
                },
            }
        ],
        "evidence": [],
    }
    (root / "runevidence.json").write_text(
        json.dumps(document, separators=(",", ":")), encoding="utf-8"
    )
    loaded = load_manifest(root / "runevidence.json")
    expected = metric_matrix(loaded.manifest, manifest_path=str(loaded.path))
    assert expected["runs"][0]["values"][0]["text"] is True
    plain = _write_root(tmp_path, _manifest())
    plain_loaded = load_manifest(plain / "runevidence.json")
    plain_expected = metric_matrix(
        plain_loaded.manifest, manifest_path=str(plain_loaded.path)
    )
    for gate in (True, False):
        monkeypatch.setattr("runevidence.cli._STREAM_METRIC_MATRIX_JSON", gate)
        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(root), "--json"]) == 0
        assert stream.getvalue() == _reference(expected)

        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(root)]) == 0
        assert stream.getvalue() == format_metric_matrix(expected) + "\n"

        stream = io.StringIO()
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["matrix", str(plain)]) == 0
        assert stream.getvalue() == format_metric_matrix(plain_expected) + "\n"

def test_cli_matrix_json_crlf_simulation(tmp_path):
    root = _write_root(tmp_path, _manifest())
    source_root = Path(__file__).resolve().parents[1]
    normal = subprocess.run(
        [sys.executable, "-m", "runevidence.cli", "matrix", str(root), "--json"],
        cwd=str(source_root), env=_exec_env(source_root),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False,
    )
    assert normal.returncode == 0 and normal.stderr == b""
    for gate in (True, False):
        wrapper = (
            "import sys\n"
            "sys.stdout.reconfigure(newline='\\r\\n')\n"
            "import runevidence.cli as cli\n"
            f"cli._STREAM_METRIC_MATRIX_JSON = {gate!r}\n"
            "raise SystemExit(cli.main(sys.argv[1:]))\n"
        )
        crlf = subprocess.run(
            [sys.executable, "-c", wrapper, "matrix", str(root), "--json"],
            cwd=str(source_root), env=_exec_env(source_root),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False,
        )
        assert crlf.returncode == 0 and crlf.stderr == b""
        assert crlf.stdout == normal.stdout.replace(os.linesep.encode(), b"\r\n")
        assert b"\r\n" in crlf.stdout

@pytest.mark.parametrize("gate", [True, False])
def test_cli_matrix_json_broken_pipe_through_main(tmp_path, monkeypatch, gate):
    root = _write_root(tmp_path, _manifest())
    monkeypatch.setattr("runevidence.cli._STREAM_METRIC_MATRIX_JSON", gate)
    failures = ("write", "flush") if gate else ("write",)
    for failure in failures:
        stream = _BrokenStdout(fail_on=failure)
        monkeypatch.setattr(sys, "stdout", stream)
        assert main(["matrix", str(root), "--json"]) == 1
        assert stream.closed
        if gate and failure == "write":
            assert stream.chunks == []

    if os.name == "posix":
        large = tmp_path / "large"
        large.mkdir()
        runs = [{"id": f"run-{index:03d}", "name": f"Run {index}"} for index in range(100)]
        results = [
            {
                "id": f"r-{run_index:03d}-{metric_index:03d}",
                "run_id": f"run-{run_index:03d}",
                "name": f"metric-{metric_index:03d}",
                "value": float(metric_index),
            }
            for run_index in range(100)
            for metric_index in range(100)
        ]
        (large / "runevidence.json").write_text(
            json.dumps(
                {
                    "schema_version": "0.2",
                    "project": {"id": "p", "name": "P"},
                    "runs": runs,
                    "results": results,
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        source_root = Path(__file__).resolve().parents[1]
        wrapper = (
            "import sys\n"
            "import runevidence.cli as cli\n"
            f"cli._STREAM_METRIC_MATRIX_JSON = {gate!r}\n"
            "raise SystemExit(cli.main(sys.argv[1:]))\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", wrapper, "matrix", str(large), "--json"],
            cwd=str(source_root), env=_exec_env(source_root),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        assert process.stdout is not None and process.stderr is not None
        assert process.stdout.readline()
        process.stdout.close()
        stderr = process.stderr.read()
        code = process.wait(timeout=30)
        assert code != 0
        assert b"BrokenPipeError" not in stderr
        assert b"Traceback (most recent call last)" not in stderr

def test_streaming_gate_matches_runtime_version():
    import runevidence.cli as cli_module
    import runevidence.run_matrix as run_matrix_module

    expected = sys.version_info < (3, 13)
    assert run_matrix_module._STREAM_METRIC_MATRIX_JSON == expected
    assert cli_module._STREAM_METRIC_MATRIX_JSON == expected
