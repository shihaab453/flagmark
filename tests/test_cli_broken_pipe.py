"""A closed output reader must not produce an unhandled traceback."""

from __future__ import annotations

import errno
import json
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence import cli, output_pipe, rungraph_cli


def test_validate_survives_a_closed_output_pipe(tmp_path: Path):
    artifacts = [
        {
            "id": f"missing-{index}",
            "path": f"missing/{index}.csv",
            "sha256": "0" * 64,
            "size_bytes": 1,
        }
        for index in range(2000)
    ]
    (tmp_path / "runevidence.json").write_text(
        json.dumps(
            {
                "schema_version": "0.1",
                "project": {"id": "p", "name": "p"},
                "artifacts": artifacts,
            }
        ),
        encoding="utf-8",
    )

    process = subprocess.Popen(
        [sys.executable, "-m", "runevidence.cli", "validate", str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    assert process.stdout.readline()
    process.stdout.close()
    stderr = process.stderr.read()
    code = process.wait(timeout=30)

    assert code != 0
    assert b"BrokenPipeError" not in stderr
    assert b"Traceback (most recent call last)" not in stderr


@pytest.mark.parametrize("module", [cli, rungraph_cli])
def test_windows_einval_on_a_closed_pipe_exits_quietly(module, monkeypatch):
    # Windows reports a closed reader as EINVAL or as a broken pipe, depending
    # on timing, so the process test above only sees this now and then.
    def closed(argv=None):
        raise OSError(errno.EINVAL, "Invalid argument")

    monkeypatch.setattr(module, "_main", closed)
    monkeypatch.setattr(module, "_broken_pipe", lambda: 7)
    monkeypatch.setattr(output_pipe.os, "name", "nt")
    monkeypatch.setattr(output_pipe, "_stdout_is_pipe", lambda: True)
    assert module.main(["validate"]) == 7


@pytest.mark.parametrize(
    ("error", "is_pipe"),
    [
        (OSError(errno.EINVAL, "Invalid argument", "data.csv"), True),
        (OSError(errno.ENOSPC, "No space left on device"), True),
        (OSError(errno.EINVAL, "Invalid argument"), False),
    ],
    ids=["names-a-file", "another-errno", "stdout-is-not-a-pipe"],
)
def test_other_os_errors_are_not_hidden(error, is_pipe, monkeypatch):
    monkeypatch.setattr(output_pipe.os, "name", "nt")
    monkeypatch.setattr(output_pipe, "_stdout_is_pipe", lambda: is_pipe)
    assert not output_pipe.is_closed_output_pipe(error)
