"""Bounded streaming for large JSON strings in the runs JSON writer."""

from __future__ import annotations

import io
import json

import pytest

from runevidence.cli import (
    _encode_runs_json,
    _encode_runs_json_chunks,
    _write_runs_json,
    main,
)
from runevidence.manifest import dump_manifest, load_manifest
from runevidence.models import Manifest, Project, Result, Run
from runevidence.rungraph_cli import main as graph_main
from runevidence.run_inventory import (
    _STREAM_LARGE_STRING_MIN_CHARS,
    _write_runs_json_document,
    runs_manifest,
)
from runevidence.workspace import load_workspace
from runevidence.workspace_consumers import matrix_data, runs_data


class _RecordingStream(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.write_lengths: list[int] = []
        self.write_count = 0
        self.flush_count = 0

    def write(self, value: str) -> int:
        self.write_count += 1
        self.write_lengths.append(len(value))
        return super().write(value)

    def flush(self) -> None:
        self.flush_count += 1
        super().flush()


def _document(metadata: object) -> dict:
    return {
        "format": "runevidence-runs-v1",
        "version": "0.1",
        "manifest": "detached",
        "metadata": True,
        "summaries": False,
        "runs": [
            {
                "member": "",
                "run": "run-a",
                "name": "Run A",
                "started_at": None,
                "params": {},
                "conditions": None,
                "counts": {"artifacts": 0, "results": 1},
                "metadata": metadata,
            }
        ],
        "exit_code": 0,
    }


def _reference(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


def test_large_string_metadata_writes_exact_json_in_bounded_chunks(monkeypatch):
    large = "x" * (70000 * 2 + 17)
    for metadata in (
        {"note": large},
        {"rows": [large]},
        {"nested": {"a": [1, 2, {"text": large}], "b": True, "c": None}},
    ):
        data = _document(metadata)
        expected = _reference(data)
        stream = _RecordingStream()
        monkeypatch.setattr("sys.stdout", stream)
        _write_runs_json(data)
        assert stream.getvalue() == expected
        assert stream.flush_count == 1
        assert max(stream.write_lengths) < len(large)
        assert "_runevidence_stream_" not in stream.getvalue()


def test_large_string_escapes_and_chunk_boundaries_match_encoder():
    unit = 'a"\\\n\r\t\x00\u00e9\u2603\U0001F600'
    large = (unit * ((70000 * 2 // len(unit)) + 3))[: 70000 * 2 + 97]
    assert len(large) > 65536 * 2
    data = _document({"text": large, "list": [large, "short"]})
    stream = _RecordingStream()
    _write_runs_json_document(
        stream,
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=data["exit_code"],
        encode=_encode_runs_json,
        encode_chunks=_encode_runs_json_chunks,
        stream_large_strings=True,
    )
    assert stream.getvalue() == _reference(data)
    assert stream.flush_count == 1


def test_large_string_key_and_threshold_boundary_are_exact():
    boundary = "y" * (_STREAM_LARGE_STRING_MIN_CHARS - 1)
    just_over = "z" * _STREAM_LARGE_STRING_MIN_CHARS
    for metadata in (
        {"key": boundary},
        {"key": just_over},
        {"k" * _STREAM_LARGE_STRING_MIN_CHARS: "value"},
    ):
        data = _document(metadata)
        stream = io.StringIO()
        _write_runs_json_document(
            stream,
            header=(
                ("format", data["format"]),
                ("version", data["version"]),
                ("manifest", data["manifest"]),
                ("metadata", data["metadata"]),
                ("summaries", data["summaries"]),
            ),
            rows=data["runs"],
            exit_code=data["exit_code"],
            encode=_encode_runs_json,
            encode_chunks=_encode_runs_json_chunks,
            stream_large_strings=True,
        )
        assert stream.getvalue() == _reference(data)


def test_stream_flag_off_preserves_existing_writer_path():
    large = "m" * (_STREAM_LARGE_STRING_MIN_CHARS + 5)
    data = _document({"note": large})
    stream = io.StringIO()
    _write_runs_json_document(
        stream,
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=data["exit_code"],
        encode=_encode_runs_json,
        encode_chunks=_encode_runs_json_chunks,
    )
    assert stream.getvalue() == _reference(data)


def test_large_string_writer_surfaces_nonfinite_float_value_error():
    data = _document({"note": "x" * _STREAM_LARGE_STRING_MIN_CHARS, "bad": float("nan")})
    stream = io.StringIO()
    with pytest.raises(ValueError):
        _write_runs_json_document(
            stream,
            header=(
                ("format", data["format"]),
                ("version", data["version"]),
                ("manifest", data["manifest"]),
                ("metadata", data["metadata"]),
                ("summaries", data["summaries"]),
            ),
            rows=data["runs"],
            exit_code=data["exit_code"],
            encode=_encode_runs_json,
            encode_chunks=_encode_runs_json_chunks,
            stream_large_strings=True,
        )


def test_streamed_large_string_forced_prefix_collision(monkeypatch):
    import runevidence.run_inventory as run_inventory_module

    calls = []

    def fake_urandom(size: int) -> bytes:
        calls.append(size)
        return bytes([0]) * 16 if len(calls) == 1 else bytes([1]) * 16

    monkeypatch.setattr(run_inventory_module.os, "urandom", fake_urandom)
    colliding_prefix = "__runevidence_stream_" + "00" * 16 + "_"
    large = "x" * (_STREAM_LARGE_STRING_MIN_CHARS + 10)
    metadata = {"note": large, "other": "prefix " + colliding_prefix + " tail"}
    data = _document(metadata)
    stream = io.StringIO()
    _write_runs_json_document(
        stream,
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=data["exit_code"],
        encode=_encode_runs_json,
        encode_chunks=_encode_runs_json_chunks,
        stream_large_strings=True,
    )
    assert stream.getvalue() == _reference(data)
    assert len(calls) == 2
    assert metadata["note"] is large


def test_workspace_encoder_nan_beside_large_string_matches_reference():
    from runevidence.workspace_consumers import (
        _encode_workspace_runs_json,
        _encode_workspace_runs_json_chunks,
    )

    large = "w" * (_STREAM_LARGE_STRING_MIN_CHARS + 1)
    data = _document({"note": large, "bad": float("nan")})
    stream = io.StringIO()
    _write_runs_json_document(
        stream,
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=0,
        encode=_encode_workspace_runs_json,
        encode_chunks=_encode_workspace_runs_json_chunks,
        stream_large_strings=True,
    )
    expected = json.dumps(data, indent=2, ensure_ascii=True, allow_nan=True) + "\n"
    assert stream.getvalue() == expected
    assert "NaN" in stream.getvalue()


def test_streamed_large_string_closed_and_broken_stdout():
    large = "b" * (_STREAM_LARGE_STRING_MIN_CHARS + 3)
    data = _document({"note": large})
    common = dict(
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=data["exit_code"],
        encode=_encode_runs_json,
        encode_chunks=_encode_runs_json_chunks,
        stream_large_strings=True,
    )
    closed = io.StringIO()
    closed.close()
    with pytest.raises(ValueError):
        _write_runs_json_document(closed, **common)

    class _FailAfter(io.StringIO):
        def __init__(self, allowed: int) -> None:
            super().__init__()
            self.allowed = allowed
            self.writes = 0

        def write(self, value: str) -> int:
            if self.writes >= self.allowed:
                raise BrokenPipeError("closed pipe")
            self.writes += 1
            return super().write(value)

    broken = _FailAfter(allowed=25)
    with pytest.raises(BrokenPipeError):
        _write_runs_json_document(broken, **common)
    assert broken.writes == 25
    assert broken.getvalue()


def test_many_large_strings_in_one_row_complete_linearly():
    import time

    large = "k" * _STREAM_LARGE_STRING_MIN_CHARS
    data = _document({"rows": [large] * 4000})
    expected = _reference(data)
    common = dict(
        header=(
            ("format", data["format"]),
            ("version", data["version"]),
            ("manifest", data["manifest"]),
            ("metadata", data["metadata"]),
            ("summaries", data["summaries"]),
        ),
        rows=data["runs"],
        exit_code=data["exit_code"],
        encode=_encode_runs_json,
        encode_chunks=_encode_runs_json_chunks,
    )
    off_stream = io.StringIO()
    started = time.perf_counter()
    _write_runs_json_document(off_stream, **common)
    off_elapsed = time.perf_counter() - started
    stream = io.StringIO()
    started = time.perf_counter()
    _write_runs_json_document(stream, stream_large_strings=True, **common)
    on_elapsed = time.perf_counter() - started
    assert off_stream.getvalue() == expected
    assert stream.getvalue() == expected
    assert on_elapsed <= max(off_elapsed * 5.0, 0.5)


class _CliBrokenStdout:
    def __init__(self, fail_on: str = "write") -> None:
        self.fail_on = fail_on
        self.closed = False
        self.writes = 0
        self._fileno = None

    def write(self, value: str) -> int:
        if self.fail_on == "write":
            raise BrokenPipeError("closed pipe")
        self.writes += 1
        return len(value)

    def flush(self) -> None:
        if self.fail_on == "flush":
            raise BrokenPipeError("closed pipe")

    def fileno(self) -> int:
        if self._fileno is None:
            import os

            self._fileno = os.open(os.devnull, os.O_WRONLY)
        return self._fileno

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True
        if self._fileno is not None:
            import os

            fd = self._fileno
            self._fileno = None
            os.close(fd)

    def reconfigure(self, **kwargs) -> None:
        pass


def _write_manifest(root, metadata):
    root.mkdir(parents=True, exist_ok=True)
    manifest = Manifest(
        project=Project(id="p", name="P"),
        runs=(Run(id="run-a", name="Run A", metadata=metadata),),
        results=(Result(id="r1", run_id="run-a", name="loss", value=1.0),),
        artifacts=(),
    )
    (root / "runevidence.json").write_text(dump_manifest(manifest), encoding="utf-8")
    return manifest


def _write_workspace(root, metadata):
    _write_manifest(root / "member", metadata)
    (root / "rungraph.json").write_text(
        json.dumps(
            {
                "format": "rungraph-workspace",
                "version": "0.1",
                "id": "study",
                "name": "Study",
                "members": [{"id": "m00000", "path": "member"}],
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("kind", ["dict", "list"])
def test_cli_single_and_workspace_large_metadata_bytes_match_reference(
    tmp_path, monkeypatch, kind
):
    large = "s" * (_STREAM_LARGE_STRING_MIN_CHARS + 257)
    metadata = {"note": large} if kind == "dict" else {"rows": [large, "short"]}
    single = tmp_path / "single"
    _write_manifest(single, metadata)
    loaded = load_manifest(single / "runevidence.json")
    expected = json.dumps(
        runs_manifest(
            loaded.manifest,
            manifest_path=str(loaded.path),
            include_metadata=True,
        ),
        indent=2,
        ensure_ascii=True,
        allow_nan=False,
    ) + "\n"
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    assert main(["runs", str(single), "--metadata", "--json"]) == 0
    assert stream.getvalue() == expected

    workspace = tmp_path / "workspace"
    _write_workspace(workspace, metadata)
    loaded_ws = load_workspace(workspace)
    expected_ws = json.dumps(
        runs_data(loaded_ws, include_metadata=True),
        indent=2,
        ensure_ascii=True,
        allow_nan=True,
    ) + "\n"
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    assert graph_main(["runs", str(workspace), "--metadata", "--json"]) == 0
    assert stream.getvalue() == expected_ws


@pytest.mark.parametrize("route", ["single", "workspace"])
@pytest.mark.parametrize("failure", ["write", "flush"])
def test_cli_streamed_large_string_broken_pipe_both_routes(
    tmp_path, monkeypatch, route, failure
):
    large = "j" * (_STREAM_LARGE_STRING_MIN_CHARS + 11)
    if route == "single":
        root = tmp_path / "single"
        _write_manifest(root, {"note": large})
        arguments = ["runs", str(root), "--metadata", "--json"]
        runner = main
    else:
        root = tmp_path / "workspace"
        _write_workspace(root, {"note": large})
        arguments = ["runs", str(root), "--metadata", "--json"]
        runner = graph_main
    stream = _CliBrokenStdout(fail_on=failure)
    monkeypatch.setattr("sys.stdout", stream)
    assert runner(arguments) == 1
    assert stream.closed


@pytest.mark.parametrize("route", ["single", "workspace"])
def test_cli_streamed_large_string_closed_stdout_both_routes(
    tmp_path, monkeypatch, route
):
    large = "c" * (_STREAM_LARGE_STRING_MIN_CHARS + 13)
    if route == "single":
        root = tmp_path / "single"
        _write_manifest(root, {"note": large})
        arguments = ["runs", str(root), "--metadata", "--json"]
        runner = main
    else:
        root = tmp_path / "workspace"
        _write_workspace(root, {"note": large})
        arguments = ["runs", str(root), "--metadata", "--json"]
        runner = graph_main
    stream = io.StringIO()
    stream.close()
    monkeypatch.setattr("sys.stdout", stream)
    with pytest.raises(ValueError):
        runner(arguments)


def test_workspace_matrix_json_keeps_default_non_streaming_path(tmp_path, monkeypatch):
    import runevidence.run_inventory as run_inventory_module

    root = tmp_path / "workspace"
    _write_workspace(root, {"rows": ["q" * (_STREAM_LARGE_STRING_MIN_CHARS + 5)]})
    expected = json.dumps(
        matrix_data(load_workspace(root)),
        indent=2,
        ensure_ascii=True,
        allow_nan=True,
    ) + "\n"

    def fail(*args, **kwargs):
        raise AssertionError("matrix JSON must keep stream_large_strings false")

    monkeypatch.setattr(run_inventory_module, "_prepare_streamed_row", fail)
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    assert graph_main(["matrix", str(root), "--json"]) == 0
    assert stream.getvalue() == expected
