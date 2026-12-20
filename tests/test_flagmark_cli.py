"""FlagMark thin dispatcher: delegation equivalence and explicit scopes."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

import runevidence
from runevidence.cli import main as experiment_main
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.rungraph_cli import main as workspace_main

REPO = Path(__file__).resolve().parents[1]
EXAMPLE_EXPERIMENT = REPO / "examples" / "generic-experiment"
EXAMPLE_WORKSPACE = REPO / "examples" / "workspace-study"


def _tree_state(root: Path) -> dict:
    state = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            state[relative] = ("symlink", os.readlink(path))
        elif path.is_dir():
            state[relative] = ("dir",)
        else:
            state[relative] = ("file", path.read_bytes())
    return state


def _rebuild(root: Path, setup) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.parent.mkdir(parents=True, exist_ok=True)
    setup(root)


def _invoke_legacy(main_fn, argv, capsys):
    capsys.readouterr()
    try:
        code = main_fn(argv)
    except SystemExit as exc:
        code = 0 if exc.code is None else exc.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _invoke_flagmark(argv, capsys):
    capsys.readouterr()
    try:
        code = flagmark_main(argv)
    except SystemExit:
        pytest.fail("flagmark main raised SystemExit instead of returning an int")
    captured = capsys.readouterr()
    assert isinstance(code, int)
    return code, captured.out, captured.err


def _run_with_closed_stdout(argv):
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        process = subprocess.Popen(
            [sys.executable, *argv],
            stdout=write_fd,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(write_fd)
    assert process.stderr is not None
    stderr = process.stderr.read()
    process.stderr.close()
    code = process.wait(timeout=30)
    return code, stderr


def _run_with_closed_stdout_fd(argv):
    process = subprocess.Popen(
        [sys.executable, *argv],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        preexec_fn=lambda: os.close(1),
    )
    assert process.stderr is not None
    stderr = process.stderr.read()
    process.stderr.close()
    code = process.wait(timeout=30)
    return code, stderr


def _setup_experiment(root: Path) -> None:
    shutil.copytree(EXAMPLE_EXPERIMENT, root)


def _setup_warning_experiment(root: Path) -> None:
    shutil.copytree(EXAMPLE_EXPERIMENT, root)
    manifest_path = root / "runevidence.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["artifacts"][0]["sha256"] = None
    manifest_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def _setup_empty(root: Path) -> None:
    root.mkdir(parents=True)


def _setup_experiment_init(root: Path) -> None:
    root.mkdir(parents=True)
    (root / "data").mkdir()
    (root / "data" / "train.csv").write_bytes(b"text,label\nhello,1\n")
    (root / "runs" / "train").mkdir(parents=True)
    (root / "runs" / "train" / "metrics.json").write_bytes(b'{"accuracy": 1.0}\n')


def _setup_workspace(root: Path) -> None:
    shutil.copytree(EXAMPLE_WORKSPACE, root)


def _setup_warning_workspace(root: Path) -> None:
    shutil.copytree(EXAMPLE_WORKSPACE, root)
    manifest_path = root / "baseline" / "runevidence.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["evidence"].append(
        {"id": "uncited", "claim": "no support", "supports": [], "contradicts": []}
    )
    manifest_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def _setup_workspace_init(root: Path) -> None:
    shutil.copytree(EXAMPLE_WORKSPACE, root)
    (root / "rungraph.json").unlink()


def _assert_equivalent(
    tmp_path,
    capsys,
    setup,
    legacy_args,
    legacy_main,
    scope,
    *,
    expected_flagmark_out=None,
):
    root = tmp_path / "subject"
    _rebuild(root, setup)
    before = _tree_state(root)
    legacy_argv = legacy_args(root)
    legacy_code, legacy_out, legacy_err = _invoke_legacy(
        legacy_main, legacy_argv, capsys
    )
    legacy_state = _tree_state(root)

    _rebuild(root, setup)
    assert _tree_state(root) == before
    flag_code, flag_out, flag_err = _invoke_flagmark([scope, *legacy_argv], capsys)
    flag_state = _tree_state(root)

    assert flag_code == legacy_code
    if expected_flagmark_out is None:
        assert flag_out.encode("utf-8") == legacy_out.encode("utf-8")
    else:
        assert flag_out == expected_flagmark_out(root)
    assert flag_err.encode("utf-8") == legacy_err.encode("utf-8")
    assert flag_state == legacy_state
    return legacy_code, legacy_out, legacy_err, before, legacy_state


def _expected_warning_strict(root: Path) -> str:
    return (
        f"Checking {root / 'runevidence.json'}\n"
        "WARN  no-digest [train-data]: Artifact 'train-data' has no recorded "
        "sha256, so changes cannot be detected\n"
        "      hint: Record it with `flagmark experiment rehash <folder> "
        "train-data` (or \"sha256\": "
        "\"4241a317add187981167709cede7e7cad5c4f96e7357e3f4d70739c009401110\"); "
        "if its bytes change on every rerun, add --volatile\n"
        "FAIL: 0 errors, 1 warning (exit 1)\n"
    )


def _expected_missing_evidence(root: Path) -> str:
    resolved = (root / "runevidence.json").resolve()
    return (
        f"ERROR manifest-not-found: No manifest at {resolved}\n"
        f"      hint: Create one with: flagmark experiment init {resolved.parent}\n"
        "INVALID: manifest could not be checked (exit 2)\n"
    )


EXPERIMENT_CASES = [
    (
        "clean",
        _setup_experiment,
        lambda root: ["validate", str(root)],
        0,
        "OK:",
        False,
        None,
    ),
    (
        "clean-json",
        _setup_experiment,
        lambda root: ["validate", str(root), "--json"],
        0,
        '"ok": true',
        True,
        None,
    ),
    (
        "warning-strict",
        _setup_warning_experiment,
        lambda root: ["validate", str(root), "--strict"],
        1,
        "no-digest",
        False,
        _expected_warning_strict,
    ),
    (
        "invalid-usage",
        _setup_experiment,
        lambda root: ["validate", "--not-an-option", str(root)],
        2,
        "",
        False,
        None,
    ),
    (
        "missing-evidence",
        _setup_empty,
        lambda root: ["validate", str(root)],
        2,
        "manifest-not-found",
        False,
        _expected_missing_evidence,
    ),
    (
        "missing-evidence-json",
        _setup_empty,
        lambda root: ["validate", str(root), "--json"],
        2,
        '"manifest-not-found"',
        True,
        None,
    ),
]


@pytest.mark.parametrize(
    "setup,args_fn,expected_code,expected_stdout,expect_json,expected_flagmark_out",
    [case[1:] for case in EXPERIMENT_CASES],
    ids=[case[0] for case in EXPERIMENT_CASES],
)
def test_flagmark_experiment_delegates_equivalently(
    tmp_path,
    capsys,
    setup,
    args_fn,
    expected_code,
    expected_stdout,
    expect_json,
    expected_flagmark_out,
):
    code, out, err, _before, _after = _assert_equivalent(
        tmp_path,
        capsys,
        setup,
        args_fn,
        experiment_main,
        "experiment",
        expected_flagmark_out=expected_flagmark_out,
    )
    assert code == expected_code
    if expected_stdout:
        assert expected_stdout in out
    if expect_json:
        assert json.loads(out)["exit_code"] == expected_code
    if expected_code == 2 and not out:
        assert "error:" in err


WORKSPACE_CASES = [
    (
        "clean",
        _setup_workspace,
        lambda root: ["validate", str(root), "--strict"],
        0,
        "OK: exit 0",
        False,
    ),
    (
        "clean-json",
        _setup_workspace,
        lambda root: ["report", str(root), "--json"],
        0,
        '"format": "rungraph-report"',
        True,
    ),
    (
        "warning-strict",
        _setup_warning_workspace,
        lambda root: ["validate", str(root), "--strict"],
        1,
        "FAIL: exit 1",
        False,
    ),
    (
        "invalid-usage",
        _setup_workspace,
        lambda root: ["validate", "--not-an-option", str(root)],
        2,
        "",
        False,
    ),
    (
        "missing-evidence",
        _setup_empty,
        lambda root: ["validate", str(root)],
        2,
        "rungraph-error",
        True,
    ),
    (
        "missing-evidence-json",
        _setup_empty,
        lambda root: ["report", str(root), "--json"],
        2,
        '"exit_code": 2',
        True,
    ),
]


@pytest.mark.parametrize(
    "setup,args_fn,expected_code,expected_stdout,expect_json",
    [case[1:] for case in WORKSPACE_CASES],
    ids=[case[0] for case in WORKSPACE_CASES],
)
def test_flagmark_workspace_delegates_equivalently(
    tmp_path, capsys, setup, args_fn, expected_code, expected_stdout, expect_json
):
    code, out, err, _before, _after = _assert_equivalent(
        tmp_path, capsys, setup, args_fn, workspace_main, "workspace"
    )
    assert code == expected_code
    if expected_stdout:
        assert expected_stdout in out
    if expect_json:
        assert json.loads(out)["exit_code"] == expected_code
    if expected_code == 2 and not out:
        assert "error:" in err


def _expected_init_stdout(root: Path) -> str:
    return (
        f"Wrote {root / 'runevidence.json'}\n"
        "  1 runs, 2 artifacts, 0 results (adapter: generic)\n"
        "Next: add results and evidence claims, then run:\n"
        f"  flagmark experiment validate {root}\n"
    )


def test_flagmark_experiment_init_writes_identical_files(tmp_path, capsys):
    code, _out, _err, before, after = _assert_equivalent(
        tmp_path,
        capsys,
        _setup_experiment_init,
        lambda root: ["init", str(root)],
        experiment_main,
        "experiment",
        expected_flagmark_out=_expected_init_stdout,
    )
    assert code == 0
    assert "runevidence.json" not in before
    assert "runevidence.json" in after
    assert after["runevidence.json"][0] == "file"


def test_flagmark_workspace_init_writes_identical_files(tmp_path, capsys):
    code, _out, _err, before, after = _assert_equivalent(
        tmp_path,
        capsys,
        _setup_workspace_init,
        lambda root: ["init", str(root), "--id", "study", "--name", "Study"],
        workspace_main,
        "workspace",
    )
    assert code == 0
    assert "rungraph.json" not in before
    assert "rungraph.json" in after
    assert after["rungraph.json"][0] == "file"


def test_flagmark_version(capsys):
    code, out, err = _invoke_flagmark(["--version"], capsys)
    assert code == 0
    assert out == f"flagmark {runevidence.__version__}\n"
    assert err == ""


@pytest.mark.parametrize("help_flag", ["--help", "-h"])
def test_flagmark_help_identifies_brand_scopes_and_exit_codes(capsys, help_flag):
    code, out, err = _invoke_flagmark([help_flag], capsys)
    assert code == 0
    assert err == ""
    assert out.startswith("FlagMark:")
    assert "Verify the evidence behind your research." in out
    assert "flagmark experiment validate ./experiment" in out
    assert "flagmark workspace report ./study" in out
    assert (
        "  experiment    Delegate to the runevidence CLI; human hints use FlagMark spellings.\n"
        "  workspace     Delegate to the rungraph CLI; human hints use FlagMark spellings.\n"
    ) in out
    assert "unchanged" not in out.split("Scopes:", 1)[1].split("\n\n", 1)[0]
    assert "Exit codes:" in out
    assert "  0  " in out
    assert "  1  " in out
    assert "  2  " in out


def test_flagmark_missing_scope_refuses(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    before = _tree_state(tmp_path)
    code, out, err = _invoke_flagmark([], capsys)
    assert code == 2
    assert out == ""
    assert "experiment" in err and "workspace" in err
    assert "missing" in err
    assert _tree_state(tmp_path) == before


@pytest.mark.parametrize(
    "argv",
    [
        ["validate", "."],
        ["report", "."],
        ["nonsense"],
        ["--not-a-flag"],
    ],
)
def test_flagmark_unknown_scope_refuses_without_writing(
    tmp_path, monkeypatch, capsys, argv
):
    target = tmp_path / "experiment"
    shutil.copytree(EXAMPLE_EXPERIMENT, target)
    (tmp_path / "sentinel.txt").write_text("keep\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    before = _tree_state(tmp_path)

    code, out, err = _invoke_flagmark(argv, capsys)

    assert code == 2
    assert out == ""
    assert "experiment" in err and "workspace" in err
    assert "unknown command" in err
    assert _tree_state(tmp_path) == before


@pytest.mark.parametrize(
    "scope,legacy_main,legacy_argv",
    [
        ("experiment", experiment_main, ["--help"]),
        ("workspace", workspace_main, ["--help"]),
        ("experiment", experiment_main, ["-h"]),
        ("workspace", workspace_main, ["-h"]),
    ],
)
def test_scope_help_delegates_unchanged(capsys, scope, legacy_main, legacy_argv):
    legacy_code, legacy_out, legacy_err = _invoke_legacy(
        legacy_main, legacy_argv, capsys
    )
    flag_code, flag_out, flag_err = _invoke_flagmark([scope, *legacy_argv], capsys)

    assert flag_code == legacy_code
    assert flag_out.encode("utf-8") == legacy_out.encode("utf-8")
    assert flag_err.encode("utf-8") == legacy_err.encode("utf-8")
    expected_prog = "runevidence" if scope == "experiment" else "rungraph"
    assert flag_out.startswith(f"usage: {expected_prog}")
    assert "FlagMark" not in flag_out


@pytest.mark.skipif(not hasattr(signal, "SIGPIPE"), reason="no SIGPIPE on this platform")
@pytest.mark.parametrize(
    "flag_args,legacy_args",
    [
        (
            ["-m", "runevidence.flagmark_cli", "--help"],
            ["-m", "runevidence.cli", "--help"],
        ),
        (
            ["-m", "runevidence.flagmark_cli", "--version"],
            ["-m", "runevidence.cli", "--version"],
        ),
        (
            ["-m", "runevidence.flagmark_cli", "experiment", "--help"],
            ["-m", "runevidence.cli", "--help"],
        ),
        (
            [
                "-m",
                "runevidence.flagmark_cli",
                "experiment",
                "validate",
                str(EXAMPLE_EXPERIMENT),
                "--json",
            ],
            ["-m", "runevidence.cli", "validate", str(EXAMPLE_EXPERIMENT), "--json"],
        ),
        (
            ["-m", "runevidence.flagmark_cli", "workspace", "--help"],
            ["-m", "runevidence.rungraph_cli", "--help"],
        ),
        (
            [
                "-m",
                "runevidence.flagmark_cli",
                "workspace",
                "report",
                str(EXAMPLE_WORKSPACE),
                "--json",
            ],
            [
                "-m",
                "runevidence.rungraph_cli",
                "report",
                str(EXAMPLE_WORKSPACE),
                "--json",
            ],
        ),
    ],
    ids=[
        "wrapper-help",
        "wrapper-version",
        "experiment-help",
        "experiment-validate-json",
        "workspace-help",
        "workspace-report-json",
    ],
)
def test_closed_stdout_pipe_matches_legacy_sigpipe(flag_args, legacy_args):
    legacy_code, legacy_err = _run_with_closed_stdout(legacy_args)
    flag_code, flag_err = _run_with_closed_stdout(flag_args)

    assert legacy_code == -signal.SIGPIPE
    assert flag_code == legacy_code
    assert legacy_err == b""
    assert flag_err == legacy_err


@pytest.mark.skipif(
    os.name != "posix", reason="closing file descriptor 1 is POSIX pipe behaviour"
)
@pytest.mark.parametrize("flag", ["--help", "-h", "--version"])
def test_closed_stdout_fd_falls_back_to_stderr_like_legacy(flag):
    flag_args = ["-m", "runevidence.flagmark_cli", flag]
    legacy_args = ["-m", "runevidence.cli", flag]
    flag_normal = subprocess.run(
        [sys.executable, *flag_args], capture_output=True, timeout=30
    )
    legacy_normal = subprocess.run(
        [sys.executable, *legacy_args], capture_output=True, timeout=30
    )
    assert flag_normal.returncode == 0
    assert flag_normal.stderr == b""
    assert flag_normal.stdout
    assert legacy_normal.returncode == 0
    assert legacy_normal.stderr == b""
    assert legacy_normal.stdout

    flag_code, flag_err = _run_with_closed_stdout_fd(flag_args)
    legacy_code, legacy_err = _run_with_closed_stdout_fd(legacy_args)

    assert flag_code == legacy_code == 0
    assert flag_err == flag_normal.stdout
    assert legacy_err == legacy_normal.stdout


@pytest.mark.parametrize(
    "scope,delegate_module",
    [
        ("experiment", "runevidence.cli"),
        ("workspace", "runevidence.rungraph_cli"),
    ],
)
def test_string_system_exit_prints_message_and_returns_one(
    capsys, monkeypatch, scope, delegate_module
):
    def fake_main(argv):
        assert list(argv) == ["validate", "somewhere"]
        raise SystemExit("delegate refused")

    monkeypatch.setattr(f"{delegate_module}.main", fake_main)

    code, out, err = _invoke_flagmark([scope, "validate", "somewhere"], capsys)

    assert code == 1
    assert out == ""
    assert err == "delegate refused\n"


@pytest.mark.parametrize(
    "exit_value,expected_code,expected_err",
    [
        (True, 1, ""),
        (False, 0, ""),
        ({"reason": "refused"}, 1, "{'reason': 'refused'}\n"),
    ],
    ids=["true", "false", "object"],
)
def test_system_exit_bool_and_non_int_codes(
    capsys, monkeypatch, exit_value, expected_code, expected_err
):
    def fake_main(argv):
        raise SystemExit(exit_value)

    monkeypatch.setattr("runevidence.cli.main", fake_main)

    code, out, err = _invoke_flagmark(["experiment", "validate", "somewhere"], capsys)

    assert type(code) is int
    assert code == expected_code
    assert out == ""
    assert err == expected_err


def test_legacy_commands_behaviour_is_unchanged(experiment, capsys):
    assert experiment_main(["validate", str(experiment)]) == 0
    out = capsys.readouterr().out
    assert "OK:" in out

    assert experiment_main(["--version"]) == 0
    out = capsys.readouterr().out
    assert out == f"runevidence {runevidence.__version__}\n"

    assert experiment_main(["validate"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "usage: runevidence" in captured.err

    assert workspace_main(["validate", str(EXAMPLE_WORKSPACE), "--strict"]) == 0
    out = capsys.readouterr().out
    assert "OK: exit 0" in out

    with pytest.raises(SystemExit) as excinfo:
        workspace_main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: rungraph")

    with pytest.raises(SystemExit) as excinfo:
        workspace_main(["validate", "--not-an-option"])
    assert excinfo.value.code == 2
    captured = capsys.readouterr()
    assert "usage: rungraph" in captured.err
