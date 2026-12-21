"""Writer atomicity, backup and crash boundaries for author-batch.

These complement the shared writer-lock, backup-helper and save_raw tests
with direct author-batch coverage of backup failure, a stale manifest race at
save time, staged replacement failure and an isolated pre-save crash retry.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence import cli
from runevidence import manifest as manifest_module
from runevidence.cli import main

REPO = Path(__file__).resolve().parents[1]
MANIFEST = "runevidence.json"
BATCH_FORMAT = "runevidence-author-batch-v1"


def make_root(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "exp"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "summary.json").write_text(
        '{"metrics": {"accuracy": 0.75}}\n', encoding="utf-8", newline="\n"
    )
    document = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [],
    }
    (root / MANIFEST).write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    batch = {
        "format": BATCH_FORMAT,
        "runs": [{"id": "run-a", "name": "training run"}],
        "artifacts": [{"id": "summary", "path": "docs/summary.json"}],
        "results": [
            {
                "id": "accuracy",
                "run_id": "run-a",
                "name": "accuracy",
                "value": 0.75,
                "artifact_id": "summary",
                "locator": "/metrics/accuracy",
            }
        ],
        "evidence": [
            {
                "id": "claim-a",
                "claim": "The summary records accuracy 0.75.",
                "supports": ["accuracy"],
                "contradicts": [],
            }
        ],
    }
    batch_path = root / "batch.json"
    batch_path.write_text(json.dumps(batch) + "\n", encoding="utf-8", newline="\n")
    return root, str(batch_path)


def _temp_names(folder: Path) -> list[str]:
    return [
        path.name
        for path in folder.iterdir()
        if path.name.endswith(".tmp") or path.name.startswith(f".{MANIFEST}.")
    ]


@pytest.mark.parametrize("as_json", [False, True])
def test_batch_backup_failure_refuses_and_leaves_no_partial_backup(
    tmp_path: Path, capsys, monkeypatch, as_json
):
    root, batch_path = make_root(tmp_path)
    before = (root / MANIFEST).read_bytes()

    def disk_full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", disk_full)
    argv = ["author-batch", str(root), "--file", batch_path]
    if as_json:
        argv.append("--json")
    assert main(argv) == 2
    out = capsys.readouterr().out
    if as_json:
        document = json.loads(out)
        assert document["format"] == BATCH_FORMAT
        assert document["ok"] is False
        assert document["exit_code"] == 2
        assert "backup" not in document
    else:
        assert "Nothing was written." in out
    assert (root / MANIFEST).read_bytes() == before
    assert not (root / (MANIFEST + ".bak")).exists()
    assert _temp_names(root) == []


def test_batch_stale_manifest_race_inside_save_raw_keeps_intervening_manifest_and_backup(
    tmp_path: Path, capsys, monkeypatch
):
    root, batch_path = make_root(tmp_path)
    old = (root / MANIFEST).read_bytes()
    intervening_doc = json.loads(old)
    intervening_doc["project"]["name"] = "Concurrent writer"
    intervening = (
        json.dumps(intervening_doc, indent=2) + "\n"
    ).encode("utf-8")
    real_save_raw = cli.save_raw

    def racing_save(raw, target, *, expected_bytes):
        target.write_bytes(intervening)
        return real_save_raw(raw, target, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", racing_save)
    assert main(
        ["author-batch", str(root), "--file", batch_path, "--json"]
    ) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert document["exit_code"] == 2
    assert "Manifest changed since it was loaded" in document["error"]
    assert Path(document["backup"]).name == MANIFEST + ".bak"
    assert (root / MANIFEST).read_bytes() == intervening
    assert (root / (MANIFEST + ".bak")).read_bytes() == old
    assert sorted(
        path.name for path in root.iterdir() if path.name.startswith(MANIFEST + ".bak")
    ) == [MANIFEST + ".bak"]
    assert _temp_names(root) == []


def test_batch_staged_replacement_failure_keeps_manifest_backup_and_cleans_temp(
    tmp_path: Path, capsys, monkeypatch
):
    root, batch_path = make_root(tmp_path)
    old = (root / MANIFEST).read_bytes()

    def fail_replace(source, destination, *args, **kwargs):
        raise OSError(errno.EIO, "injected staged replacement failure")

    monkeypatch.setattr(manifest_module.os, "replace", fail_replace)
    assert main(
        ["author-batch", str(root), "--file", batch_path, "--json"]
    ) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert document["exit_code"] == 2
    assert "injected staged replacement failure" in document["error"]
    assert Path(document["backup"]).name == MANIFEST + ".bak"
    assert (root / MANIFEST).read_bytes() == old
    assert (root / (MANIFEST + ".bak")).read_bytes() == old
    assert _temp_names(root) == []


def test_batch_crash_before_save_leaves_manifest_and_backup_and_retry_reuses_backup(
    tmp_path: Path, capsys
):
    root, batch_path = make_root(tmp_path)
    old = (root / MANIFEST).read_bytes()
    code = (
        "import os\n"
        "from runevidence import cli\n"
        "def crash(*args, **kwargs):\n"
        "    os._exit(97)\n"
        "cli.save_raw = crash\n"
        "raise SystemExit(cli.main([\n"
        f"    'author-batch', {str(root)!r}, '--file', {batch_path!r}, '--json'\n"
        "]))\n"
    )
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    completed = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 97
    assert (root / MANIFEST).read_bytes() == old
    assert (root / (MANIFEST + ".bak")).read_bytes() == old
    assert not (root / (MANIFEST + ".bak.2")).exists()
    assert _temp_names(root) == []

    assert main(
        ["author-batch", str(root), "--file", batch_path, "--json"]
    ) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["written"] is True
    assert Path(document["backup"]).name == MANIFEST + ".bak"
    assert (root / MANIFEST).read_bytes() != old
    assert (root / (MANIFEST + ".bak")).read_bytes() == old
    assert not (root / (MANIFEST + ".bak.2")).exists()
    assert _temp_names(root) == []
