"""POSIX admission, retarget and special-target behavior for pin-bind."""

from __future__ import annotations

import builtins
import contextlib
import errno
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("fcntl")

from runevidence import cli
from runevidence import directory_publication as dp
from runevidence.cli import main
from runevidence.manifest import dump_raw

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="POSIX folder admission lock evidence is Linux-only",
)

REPO = Path(__file__).resolve().parents[1]
MANIFEST = "runevidence.json"
PLAN_FORMAT = "runevidence-provenance-pin-binding-plan-v1"
RESULT_FORMAT = "runevidence-provenance-pin-bind-v1"
BUSY_TEXT = (
    "ERROR (BUSY): another RunEvidence writer is updating the manifest. "
    "Nothing was written."
)
LOCK_UNAVAILABLE_TEXT = (
    "ERROR (LOCK_UNAVAILABLE): the manifest folder could not be locked. "
    "Nothing was written."
)
HOLDER = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, {src!r})
    from runevidence.directory_publication import builtin_writer_admission_lock
    with builtin_writer_admission_lock(sys.argv[1]):
        sys.stdout.write("locked\\n")
        sys.stdout.flush()
        sys.stdin.read()
    """
)
ARTIFACT_BYTES = b'{"decision": {"median": 0.5}}\n'


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_text(document: object) -> str:
    return json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2) + "\n"


def _refusal_json(code: str, message: str) -> str:
    return _json_text(
        {
            "format": RESULT_FORMAT,
            "ok": False,
            "code": code,
            "error": message,
            "exit_code": 2,
        }
    )


def busy_json() -> str:
    return _refusal_json(
        "BUSY",
        "another RunEvidence writer is updating the manifest. Nothing was written.",
    )


def lock_unavailable_json() -> str:
    return _refusal_json(
        "LOCK_UNAVAILABLE",
        "the manifest folder could not be locked. Nothing was written.",
    )


def manifest_invalid_json() -> str:
    return _refusal_json(
        "MANIFEST_INVALID",
        "The manifest could not be loaded; nothing was written.",
    )


def _doc(name: str = "Project") -> dict:
    digest = _sha(ARTIFACT_BYTES)
    return {
        "schema_version": "0.2",
        "project": {"id": "proj", "name": name},
        "runs": [
            {
                "id": "run-a",
                "name": "Run A",
                "metadata": {
                    "role": "analysis-summary",
                    "analysis_summary": {
                        "source_artifacts": ["art-plan"],
                        "contributing_runs": [],
                        "notes": "keep",
                    },
                    "provenance_pins": [
                        {"name": "pin-a", "sha256": digest, "notes": "keep"}
                    ],
                },
            }
        ],
        "artifacts": [
            {
                "id": "art-plan",
                "path": "data/plan.json",
                "kind": "config",
                "sha256": digest,
                "size_bytes": len(ARTIFACT_BYTES),
            }
        ],
        "results": [],
        "evidence": [],
    }


def make_exp(
    tmp_path: Path, folder_name: str = "exp", **kwargs
) -> tuple[Path, Path, bytes]:
    folder = tmp_path / folder_name
    folder.mkdir(parents=True)
    path = folder / MANIFEST
    data = dump_raw(_doc(**kwargs)).encode("utf-8")
    path.write_bytes(data)
    artifact = folder / "data" / "plan.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(ARTIFACT_BYTES)
    return folder, path, data


def write_plan(
    path: Path,
    manifest_bytes: bytes,
    *,
    run_id: str = "run-a",
    pin_name: str = "pin-a",
    artifact_id: str = "art-plan",
    expected: str | None = None,
) -> Path:
    document = {
        "format": PLAN_FORMAT,
        "run_id": run_id,
        "pin_name": pin_name,
        "artifact_id": artifact_id,
        "expected_manifest_sha256": (
            _sha(manifest_bytes) if expected is None else expected
        ),
    }
    path.write_text(
        json.dumps(document, ensure_ascii=True, separators=(",", ":")),
        encoding="utf-8",
        newline="\n",
    )
    return path


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(argv)
    return code, out.getvalue()


def backups(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(MANIFEST + ".bak"))


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.name: p.read_bytes()
        for p in sorted(folder.iterdir())
        if p.is_file()
    }


@contextlib.contextmanager
def hold(target: Path):
    with dp.builtin_writer_admission_lock(target) as locked:
        yield locked


def start_holder(folder: Path) -> subprocess.Popen:
    code = HOLDER.format(src=str(REPO / "src"))
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", code, str(folder)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    line = proc.stdout.readline().strip()
    if line != "locked":
        proc.kill()
        _, err = proc.communicate(timeout=30)
        raise AssertionError(f"lock holder did not start: {line!r} {err!r}")
    return proc


def stop_holder(proc: subprocess.Popen) -> None:
    try:
        proc.stdin.close()
    except OSError:
        pass
    proc.wait(timeout=30)


def retarget_alias(alias: Path, destination: str) -> None:
    candidate = alias.with_name(alias.name + ".new")
    try:
        candidate.unlink()
    except FileNotFoundError:
        pass
    candidate.symlink_to(destination, target_is_directory=True)
    os.rename(candidate, alias)


def test_preview_works_under_held_lock_and_apply_refuses_busy_without_write(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", old)
    holder = start_holder(folder)
    try:
        for extra in ([], ["--dry-run"], ["--json"], ["--dry-run", "--json"]):
            assert main(
                ["pin-bind", str(folder), "--plan", str(plan_path), *extra]
            ) == 0
            capsys.readouterr()
            assert path.read_bytes() == old
            assert backups(folder) == []

        assert main(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
        ) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == busy_json()
        assert "ERROR (" not in json.loads(captured.out)["error"]
        assert str(folder) not in captured.out

        assert main(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply"]
        ) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == BUSY_TEXT + "\n"
        assert captured.out.count("ERROR (") == 1
        assert path.read_bytes() == old
        assert backups(folder) == []
    finally:
        stop_holder(holder)

    code, out = run_cli(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    )
    assert code == 0, out
    assert json.loads(out)["written"] is True
    assert path.read_bytes() != old
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_held_lock_killed_releases_on_process_death(tmp_path):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", old)
    holder = start_holder(folder)
    try:
        code, out = run_cli(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
        )
        assert (code, out) == (2, busy_json())
        assert path.read_bytes() == old
        holder.send_signal(signal.SIGKILL)
        holder.wait(timeout=30)
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=30)

    with hold(folder):
        pass
    code, out = run_cli(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    )
    assert code == 0, out
    assert json.loads(out)["written"] is True
    assert path.read_bytes() != old
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_same_process_busy_and_legacy_unlocked_path_does_not_contend(
    tmp_path, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", old)

    with hold(folder):
        code, out = run_cli(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
        )
        assert (code, out) == (2, busy_json())
        assert path.read_bytes() == old
        assert backups(folder) == []

        monkeypatch.setattr(cli, "_directory_flock_available", lambda: False)
        code, out = run_cli(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
        )
        assert code == 0, out
        assert "BUSY" not in out
        assert json.loads(out)["written"] is True
        assert path.read_bytes() != old
        assert backups(folder) == [f"{MANIFEST}.bak"]


@pytest.mark.parametrize("cause", ["import-failure", "lock-failed", "flock-error"])
@pytest.mark.parametrize("as_json", [True, False])
def test_lock_unavailable_precedes_manifest_read_and_messages_are_closed(
    tmp_path, capsys, monkeypatch, cause, as_json
):
    folder, path, _ = make_exp(
        tmp_path, folder_name="CANARY_LOCK_FOLDER_77aa"
    )
    path.write_bytes(b"{not valid manifest CANARY_MANIFEST_SECRET")
    before = snapshot(folder)
    plan_path = tmp_path / "canary-plan.json"
    write_plan(plan_path, b"not-a-manifest")

    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
    ) == 2
    assert capsys.readouterr().out == manifest_invalid_json()

    def denied_load(*args, **kwargs):
        raise AssertionError("lock unavailable path read the manifest")

    monkeypatch.setattr(cli, "load_manifest", denied_load)
    if cause == "import-failure":
        real_import = builtins.__import__

        def blocked(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "directory_publication" and level in (0, 1):
                raise ImportError("injected directory_publication import failure")
            if name == "runevidence.directory_publication" and level in (0, 1):
                raise ImportError("injected directory_publication import failure")
            return real_import(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", blocked)
    elif cause == "lock-failed":

        def raise_lock_failed(*args, **kwargs):
            @contextlib.contextmanager
            def failing_lock():
                raise dp.DirectoryPublicationError("lock-failed")
                yield

            return failing_lock()

        monkeypatch.setattr(dp, "builtin_writer_admission_lock", raise_lock_failed)
    else:

        def bad_flock(fd, operation):
            raise OSError(errno.EIO, "CANARY_FLOCK_SECRET")

        monkeypatch.setattr(dp.fcntl, "flock", bad_flock)

    argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--apply"]
    if as_json:
        argv.append("--json")
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    if as_json:
        assert captured.out == lock_unavailable_json()
        assert "ERROR (" not in json.loads(captured.out)["error"]
    else:
        assert captured.out == LOCK_UNAVAILABLE_TEXT + "\n"
        assert captured.out.count("ERROR (") == 1
    assert "CANARY" not in captured.out
    assert str(folder) not in captured.out
    assert "Traceback" not in captured.out
    assert snapshot(folder) == before
    assert backups(folder) == []


def test_retarget_after_load_writes_only_the_locked_target(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "race"
    folder_a, path_a, old_a = make_exp(root, "A", name="A")
    folder_b, path_b, old_b = make_exp(root, "B", name="B")
    alias = root / "alias"
    alias.symlink_to("A", target_is_directory=True)
    plan_path = write_plan(tmp_path / "plan.json", old_a)
    real_load = cli.load_manifest
    retargeted: list[int] = []

    def load(path):
        loaded = real_load(path)
        if not retargeted:
            retargeted.append(1)
            retarget_alias(alias, "B")
        return loaded

    monkeypatch.setattr(cli, "load_manifest", load)
    assert main(
        ["pin-bind", str(alias), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["written"] is True
    assert path_a.read_bytes() != old_a
    assert path_b.read_bytes() == old_b
    assert backups(folder_a) == [f"{MANIFEST}.bak"]
    assert backups(folder_b) == []
    assert alias.is_symlink()


def test_persistent_resolution_churn_refuses_lock_unavailable_without_write(
    tmp_path, monkeypatch
):
    root = tmp_path / "churn"
    folder_a, path_a, old_a = make_exp(root, "A", name="A")
    folder_b, path_b, old_b = make_exp(root, "B", name="B")
    alias = root / "alias"
    alias.symlink_to("A", target_is_directory=True)
    plan_path = write_plan(tmp_path / "plan.json", old_a)
    calls: list[int] = []

    def boundary(target_path, parent):
        calls.append(1)
        retarget_alias(alias, "B" if len(calls) % 2 else "A")

    monkeypatch.setattr(dp, "_boundary_before_writer_lock_open", boundary)
    code, out = run_cli(
        ["pin-bind", str(alias), "--plan", str(plan_path), "--apply", "--json"]
    )
    assert (code, out) == (2, lock_unavailable_json())
    assert len(calls) == dp.WRITER_LOCK_ATTEMPTS
    assert path_a.read_bytes() == old_a
    assert path_b.read_bytes() == old_b
    assert backups(folder_a) == [] and backups(folder_b) == []
    with hold(folder_a):
        pass
    with hold(folder_b):
        pass


@pytest.mark.parametrize("target_kind", ["directory", "directory-symlink", "fifo"])
def test_directory_and_special_manifest_targets_are_refused_without_write(
    tmp_path, target_kind
):
    root = tmp_path / f"CANARY_SPECIAL_{target_kind}"
    folder = root / "exp"
    folder.mkdir(parents=True)
    manifest_path = folder / MANIFEST
    other = root / "other"
    other.mkdir()
    keep = other / "keep.txt"
    keep.write_bytes(b"other folder bytes\n")
    if target_kind == "directory":
        manifest_path.mkdir()
        (manifest_path / "inner.txt").write_bytes(b"inner bytes\n")
    elif target_kind == "directory-symlink":
        manifest_path.symlink_to(other, target_is_directory=True)
    else:
        os.mkfifo(manifest_path)
    plan_path = write_plan(
        tmp_path / "plan.json",
        b"unused",
        run_id="run-a",
        pin_name="pin-a",
        artifact_id="art-plan",
        expected="0" * 64,
    )
    before_folder = snapshot(folder) if target_kind != "fifo" else None
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.cli",
            "pin-bind",
            str(folder),
            "--plan",
            str(plan_path),
            "--apply",
            "--json",
        ],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert completed.returncode == 2
    assert completed.stdout == lock_unavailable_json()
    assert completed.stderr == ""
    assert "CANARY" not in completed.stdout
    assert keep.read_bytes() == b"other folder bytes\n"
    if target_kind == "directory-symlink":
        assert manifest_path.is_symlink()
    if target_kind == "directory":
        assert (manifest_path / "inner.txt").read_bytes() == b"inner bytes\n"
    if before_folder is not None:
        assert snapshot(folder) == before_folder
    assert backups(folder) == []
    assert backups(other) == []


def test_legacy_unlocked_path_when_directory_flock_unavailable(
    tmp_path, monkeypatch, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", old)
    monkeypatch.setattr(cli, "_directory_flock_available", lambda: False)
    monkeypatch.setattr(
        cli,
        "_writer_lock",
        lambda target, *, enabled=True, follow_manifest_symlink=True: contextlib.nullcontext(target),
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    out = capsys.readouterr().out
    assert "BUSY" not in out
    assert json.loads(out)["written"] is True
    applied = path.read_bytes()
    assert applied != old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    old_plan = write_plan(tmp_path / "old.json", old)
    assert main(
        ["pin-bind", str(folder), "--plan", str(old_plan), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_json(
        "STALE_MANIFEST",
        "The manifest changed since the plan was prepared; nothing was written. "
        "No backup was made.",
    )
    assert path.read_bytes() == applied
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_legacy_unlocked_save_raw_stale_check_maps_to_save_failed(
    tmp_path, monkeypatch, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", old)
    monkeypatch.setattr(cli, "_directory_flock_available", lambda: False)
    monkeypatch.setattr(
        cli,
        "_writer_lock",
        lambda target, *, enabled=True, follow_manifest_symlink=True: contextlib.nullcontext(target),
    )
    intervening = dump_raw(_doc(name="Intervening")).encode("utf-8")
    real_save_raw = cli.save_raw

    def racing_save(raw, target, *, expected_bytes):
        target.write_bytes(intervening)
        return real_save_raw(raw, target, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", racing_save)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _json_text(
        {
            "format": RESULT_FORMAT,
            "ok": False,
            "code": "SAVE_FAILED",
            "error": (
                "The manifest could not be replaced. The previous manifest is "
                f"saved in {MANIFEST}.bak."
            ),
            "exit_code": 2,
            "backup": f"{MANIFEST}.bak",
        }
    )
    assert list(json.loads(out)) == [
        "format", "ok", "code", "error", "exit_code", "backup",
    ]
    assert path.read_bytes() == intervening
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
