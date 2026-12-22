"""Q09 summary contract tests for the composite FlagMark Action.

These tests pin the canonical summary goldens from
``docs/action-summary-rfc.md``, the sanitizer and redaction rules, validation
JSON bounds and consistency checks, safe step summary handling, buffered
``GITHUB_OUTPUT`` writes, partial-write overrides, correction failure logs and
broken-pipe behaviour. The runtime harness runs on Linux POSIX with bash and
``git``; direct builder and consistency tests run on any Python 3.10 or newer
host.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from test_action_verify import (
    ACTION,
    ACTION_DIR,
    EXPECTED_VERSION,
    LAUNCHER,
    REQUIRES_HARNESS,
    REQUIRES_POSIX,
    ROOT,
    _make_action_venv,
    _direct_env,
    _runtime_env,
    _run_launcher,
    _read_outputs,
    _metadata_lines,
    _snapshot,
    _write_entry,
    _installed_flagmark_or_skip,
)

GOLDEN_FILE = Path(__file__).with_name("q09_action_goldens.json")
GOLDEN = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
CORRECTION_LINE = (
    "_Correction: Action output failed while writing the summary or outputs; "
    "final Action status is error (exit 2)._\n"
)
CORRECTION_BYTES = CORRECTION_LINE.encode("utf-8")
OVERRIDE_25 = b"exit-code=2\nstatus=error\n"
OVERRIDE_25_SHA = "4ae08294dfa5d4843e7c27226b693bdf977bc49a15c5e52dbc02f90afd84fc95"
OVERRIDE_26_SHA = "33f1b5d63698fa978af6f386692dea8c69b4e2f60663213963afe23cdef08be1"
CAPTURE_LIMIT_REASON = "Validation JSON exceeded the 2097152 byte capture limit."
MALFORMED_JSON_REASON = "Validation output was not complete JSON."
CONSISTENCY_REASON = (
    "Validation JSON was missing required fields, inconsistent, or had an unexpected format."
)
FRAME_RE = re.compile(
    r"^::stop-commands::([0-9a-f]{64})\n(.*?)\n::\1::\n", re.MULTILINE | re.DOTALL
)


@pytest.fixture
def runner_env(tmp_path: Path):
    workspace = tmp_path / "workspace"
    (workspace / "examples").mkdir(parents=True)
    for example in ("generic-experiment", "workspace-study"):
        shutil.copytree(ROOT / "examples" / example, workspace / "examples" / example)
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    return workspace, runner_temp, home


def _load_launcher_module():
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("flagmark_q09_launcher", LAUNCHER)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = previous


def _frames(stdout: str) -> list[tuple[str, str]]:
    return [(match.group(1), match.group(2)) for match in FRAME_RE.finditer(stdout)]


def _summary_frames(stdout: str) -> list[str]:
    return [
        content
        for _token, content in _frames(stdout)
        if content.startswith("# FlagMark verification summary")
    ]


def _correction_frames(stdout: str) -> list[str]:
    return [content for _token, content in _frames(stdout) if content == CORRECTION_LINE]


def _assert_canonical_summary(stdout: str, name: str) -> str:
    summaries = _summary_frames(stdout)
    assert len(summaries) == 1, f"expected one summary frame, got {len(summaries)}"
    assert summaries[0] == GOLDEN[name]
    assert summaries[0].encode("utf-8") == GOLDEN[name].encode("utf-8")
    assert len(summaries[0].encode("utf-8")) <= 32768
    tokens = [token for token, _content in _frames(stdout)]
    assert len(tokens) == len(set(tokens))
    for token in tokens:
        assert stdout.count(token) == 2
    return summaries[0]


def _write_json_entry(
    venv: Path,
    python: Path,
    document: dict,
    *,
    exit_code: int = 0,
    assurance_exit: int = 0,
    stderr_payload: str = "",
    script_name: str = "q09_json_entry.py",
) -> Path:
    payload = json.dumps(document)
    script_text = (
        "import os\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    print('Assurance categories:', flush=True)\n"
        "    print('  declared unverified provenance pins: 1', flush=True)\n"
        f"    if {stderr_payload!r}:\n"
        f"        sys.stderr.write({stderr_payload!r})\n"
        "        sys.stderr.flush()\n"
        f"    raise SystemExit(int(os.environ.get('Q09_ASSURANCE_EXIT', {assurance_exit!r})))\n"
        f"sys.stdout.write({payload!r} + '\\n')\n"
        "sys.stdout.flush()\n"
        f"if {stderr_payload!r}:\n"
        f"    sys.stderr.write({stderr_payload!r})\n"
        "    sys.stderr.flush()\n"
        f"raise SystemExit(int(os.environ.get('Q09_VALIDATE_EXIT', {exit_code!r})))\n"
    )
    return _write_entry(venv, python, script_text=script_text, script_name=script_name)


def _write_raw_entry(
    venv: Path,
    python: Path,
    stdout_text: str,
    *,
    exit_code: int = 0,
    assurance_exit: int = 0,
    script_name: str = "q09_raw_entry.py",
) -> Path:
    script_text = (
        "import os\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    print('Assurance categories:', flush=True)\n"
        f"    raise SystemExit(int(os.environ.get('Q09_ASSURANCE_EXIT', {assurance_exit!r})))\n"
        f"sys.stdout.write({stdout_text!r})\n"
        "sys.stdout.flush()\n"
        f"raise SystemExit(int(os.environ.get('Q09_VALIDATE_EXIT', {exit_code!r})))\n"
    )
    return _write_entry(venv, python, script_text=script_text, script_name=script_name)


def _clean_experiment_document() -> dict:
    return {
        "manifest": "/fake/runevidence.json",
        "ok": True,
        "exit_code": 0,
        "counts": {"error": 0, "warning": 0, "info": 0},
        "findings": [],
    }


def _findings_experiment_document() -> dict:
    return {
        "manifest": "/fake/runevidence.json",
        "ok": False,
        "exit_code": 1,
        "counts": {"error": 1, "warning": 0, "info": 0},
        "findings": [
            {
                "code": "claim-at-risk",
                "severity": "error",
                "message": "Claim 'claim-demo' rests on changed evidence",
                "subject": "claim-demo",
                "path": None,
                "hint": "Claim: 'Demo claim.'",
            }
        ],
    }


def _error_experiment_document() -> dict:
    return {
        "manifest": "/fake/runevidence.json",
        "ok": False,
        "exit_code": 2,
        "counts": {"error": 1, "warning": 0, "info": 0},
        "findings": [
            {
                "code": "manifest-not-found",
                "severity": "error",
                "message": "No manifest at fixture",
                "subject": None,
                "path": None,
                "hint": None,
            }
        ],
    }


def _workspace_document(
    members: list[dict] | None = None,
    claims: list[dict] | None = None,
    impact: list[dict] | None = None,
    exit_code: int = 0,
) -> dict:
    return {
        "format": "rungraph-validate",
        "version": "0.1",
        "check_policy": {"directory_artifacts": False},
        "baseline": None,
        "members": members or [],
        "claims": claims or [],
        "impact": impact or [],
        "exit_code": exit_code,
    }


def _copy_example(workspace: Path, example: str, relative: str) -> Path:
    destination = workspace / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "examples" / example, destination)
    return destination


def _wrapper_script(tmp_path: Path, name: str = "q09_wrapper.py") -> Path:
    wrapper = tmp_path / name
    wrapper.write_text(
        textwrap.dedent(
            """\
            import importlib.util
            import json
            import os
            import sys

            launcher_path = sys.argv[1]
            mode = os.environ.get("Q09_WRAPPER_MODE", "")
            sys.dont_write_bytecode = True
            spec = importlib.util.spec_from_file_location("q09_launcher_wrap", launcher_path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["q09_launcher_wrap"] = module
            spec.loader.exec_module(module)

            real_open = os.open
            real_write = os.write
            real_close = os.close
            output_path = os.path.abspath(os.environ.get("GITHUB_OUTPUT", "") or "/nonexistent-output")
            step_raw = os.environ.get("GITHUB_STEP_SUMMARY", "")
            step_path = os.path.abspath(step_raw) if step_raw else ""
            record_path = os.environ.get("Q09_RECORD_PATH", "")
            state = {
                "output_fds": set(),
                "step_fds": set(),
                "output_calls": 0,
                "step_calls": 0,
                "recorded": [],
            }

            def fake_open(path, flags, *args, **kwargs):
                fd = real_open(path, flags, *args, **kwargs)
                try:
                    absolute = os.path.abspath(path)
                except (TypeError, ValueError):
                    absolute = ""
                if absolute == output_path:
                    state["output_fds"].add(fd)
                if step_path and absolute == step_path:
                    state["step_fds"].add(fd)
                return fd

            def fake_close(fd):
                state["output_fds"].discard(fd)
                state["step_fds"].discard(fd)
                return real_close(fd)

            def fake_write(fd, data):
                if fd in state["output_fds"]:
                    call = state["output_calls"]
                    state["output_calls"] += 1
                    if mode == "record-output":
                        state["recorded"].append(data)
                    if mode == "count-mismatch-full-write" and call == 0:
                        real_write(fd, data)
                        return max(0, len(data) - 1)
                    if mode == "output-fail" and call == 0:
                        raise OSError(5, "injected output write failure")
                    if mode in {
                        "output-fail-stdout-correction-fail",
                        "output-fail-step-correction-fail",
                        "output-fail-all-corrections-fail",
                    } and call == 0:
                        raise OSError(5, "injected output write failure")
                    if mode in {"output-fail-all-corrections-fail"} and call >= 1:
                        raise OSError(5, "injected override write failure")
                    if mode == "partial-first-line" and call == 0:
                        prefix = b"exit-code=0\\n"
                        return real_write(fd, prefix[: len(data)])
                    if mode in {"partial-midline", "midline-override-fail"} and call == 0:
                        prefix = b"exit-code=0\\nflagmark-version=0.2"
                        return real_write(fd, prefix[: len(data)])
                    if mode == "partial-after-status-fail-override" and call == 0:
                        prefix = b"exit-code=0\\nflagmark-version=0.2.0a2\\n"
                        return real_write(fd, prefix[: len(data)])
                    if mode == "partial-final-lf-fail-override" and call == 0:
                        return real_write(fd, data[:-1])
                    if mode in {
                        "partial-override-short",
                        "partial-override-then-raise",
                    } and call == 0:
                        raise OSError(5, "injected output write failure")
                    if mode == "partial-override-short" and call == 1:
                        return real_write(fd, data[:10])
                    if mode == "partial-override-then-raise" and call == 1:
                        real_write(fd, data[:10])
                        raise OSError(5, "injected override write failure")
                    if mode in {
                        "partial-after-status-fail-override",
                        "midline-override-fail",
                        "partial-final-lf-fail-override",
                    } and call >= 1:
                        raise OSError(5, "injected override write failure")
                if fd in state["step_fds"]:
                    call = state["step_calls"]
                    state["step_calls"] += 1
                    if mode in {"step-partial-fail", "step-partial-fail-no-correction"}:
                        if call == 0:
                            part = data[: max(1, len(data) // 2)]
                            return real_write(fd, part)
                        if call == 1:
                            raise OSError(5, "injected step summary failure")
                return real_write(fd, data)

            os.open = fake_open
            os.write = fake_write
            os.close = fake_close

            if mode == "startup-nul":
                environment = dict(os.environ)
                environment["GITHUB_OUTPUT"] = "unsafe\\x00output.txt"
                os.environ = environment
            if mode == "output-fail-stdout-correction-fail":
                real_emit = module._emit_framed_bytes
                calls = {"count": 0}

                def emit_once(data):
                    calls["count"] += 1
                    if calls["count"] >= 2:
                        return False
                    return real_emit(data)

                module._emit_framed_bytes = emit_once
            if mode == "output-fail-step-correction-fail":
                module._append_step_summary_correction = lambda *args, **kwargs: False
            if mode == "output-fail-all-corrections-fail":
                real_emit = module._emit_framed_bytes
                calls = {"count": 0}

                def emit_once(data):
                    calls["count"] += 1
                    if calls["count"] >= 2:
                        return False
                    return real_emit(data)

                module._emit_framed_bytes = emit_once
                module._append_step_summary_correction = lambda *args, **kwargs: False
            if mode == "step-partial-fail-no-correction":
                module._append_step_summary_correction = lambda *args, **kwargs: False

            try:
                code = module.main()
            finally:
                if record_path:
                    recorded_payload = json.dumps(
                        [item.decode("utf-8", "replace") for item in state["recorded"]]
                    )
                    fd = real_open(record_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
                    try:
                        real_write(fd, recorded_payload.encode("utf-8"))
                    finally:
                        real_close(fd)
            raise SystemExit(code)
            """
        ),
        encoding="utf-8",
    )
    return wrapper


def _run_wrapped(
    python: Path,
    wrapper: Path,
    env: dict[str, str],
    workspace: Path,
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(python), "-I", str(wrapper), str(LAUNCHER)],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


@REQUIRES_HARNESS
def test_q09_golden_real_fixture_summaries(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q09-golden-venv")
    clean_experiment = _copy_example(workspace, "generic-experiment", "fixtures/clean-experiment")
    changed = _copy_example(workspace, "generic-experiment", "fixtures/changed-baseline-metric")
    baseline_metrics = changed / "runs" / "baseline" / "metrics.json"
    baseline_metrics.write_text(
        baseline_metrics.read_text(encoding="utf-8").replace('"accuracy": 0.5', '"accuracy": 0.4'),
        encoding="utf-8",
    )
    missing = _copy_example(workspace, "generic-experiment", "fixtures/missing-manifest")
    (missing / "runevidence.json").unlink()
    clean_workspace = _copy_example(workspace, "workspace-study", "fixtures/clean-workspace")
    corrupt = _copy_example(workspace, "workspace-study", "fixtures/corrupt-member-workspace")
    (corrupt / "tuned" / "runevidence.json").write_text("{bad json", encoding="utf-8")
    invalid = _copy_example(workspace, "workspace-study", "fixtures/invalid-workspace")
    (invalid / "rungraph.json").write_text("{bad json", encoding="utf-8")

    cases = [
        ("clean-experiment", "experiment", "fixtures/clean-experiment", 0, "clean"),
        ("changed-baseline-metric", "experiment", "fixtures/changed-baseline-metric", 1, "findings"),
        ("missing-manifest", "experiment", "fixtures/missing-manifest", 2, "error"),
        ("clean-workspace", "workspace", "fixtures/clean-workspace", 0, "clean"),
        (
            "corrupt-member-workspace",
            "workspace",
            "fixtures/corrupt-member-workspace",
            1,
            "findings",
        ),
        ("invalid-workspace", "workspace", "fixtures/invalid-workspace", 2, "error"),
    ]
    before = _snapshot(workspace)
    for name, scope, path, exit_code, status in cases:
        output = tmp_path / f"output-{name}.txt"
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            scope=scope,
            path=path,
        )
        result = _run_launcher(python, env, workspace)
        assert result.returncode == exit_code, result.stdout + result.stderr
        assert _read_outputs(output) == {
            "exit-code": str(exit_code),
            "status": status,
            "flagmark-version": EXPECTED_VERSION,
        }
        summary = _assert_canonical_summary(result.stdout, name)
        assert str(tmp_path) not in summary
        if name == "changed-baseline-metric":
            assert "claim-tuning-helps" in summary
            assert "claim-tuned-perfect" not in summary
            assert "run-baseline" not in summary and "run-tuned" not in summary
            assert (
                "| baseline-metrics | fixtures/changed-baseline-metric/runs/baseline/metrics.json |"
                in summary
            )
            assert "](" not in summary
        if name == "missing-manifest":
            assert "&lt;workspace&gt;" in summary
            assert "fixtures/missing-manifest/runevidence.json" in summary
        assert "OK: 0 errors" not in result.stdout
        if name == "invalid-workspace":
            assert '"format": "rungraph-error"' in result.stdout
        elif scope == "workspace":
            assert '"format": "rungraph-validate"' in result.stdout
        else:
            assert '"manifest"' in result.stdout
    workspace_file_output = tmp_path / "output-workspace-file.txt"
    workspace_file_result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            workspace_file_output,
            scope="workspace",
            path="fixtures/clean-workspace/rungraph.json",
        ),
        workspace,
    )
    assert workspace_file_result.returncode == 0, (
        workspace_file_result.stdout + workspace_file_result.stderr
    )
    workspace_file_summary = _summary_frames(workspace_file_result.stdout)[0]
    assert (
        "| baseline | fixtures/clean-workspace/baseline | 0 | 0 | none |"
        in workspace_file_summary
    )
    assert "](" not in workspace_file_summary
    assert "rungraph.json/baseline" not in workspace_file_summary
    assert _snapshot(workspace) == before
    assert clean_experiment.is_dir() and clean_workspace.is_dir()


@REQUIRES_HARNESS
def test_q09_workspace_duplicate_member_claim_ids_real_cli(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q09-duplicate-claims-venv")
    root = _copy_example(workspace, "workspace-study", "fixtures/duplicate-claims")
    for member, old_id in (("baseline", "claim-baseline"), ("tuned", "claim-tuned")):
        manifest_path = root / member / "runevidence.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for evidence in manifest["evidence"]:
            if evidence["id"] == old_id:
                evidence["id"] = "same-claim"
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

    clean_output = tmp_path / "duplicate-claims-clean-output.txt"
    clean = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            clean_output,
            scope="workspace",
            path="fixtures/duplicate-claims",
        ),
        workspace,
    )
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert _read_outputs(clean_output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    clean_summary = _summary_frames(clean.stdout)[0]
    assert CONSISTENCY_REASON not in clean_summary
    assert (
        "| baseline | fixtures/duplicate-claims/baseline | 0 | 0 | none |"
        in clean_summary
    )
    assert (
        "| tuned | fixtures/duplicate-claims/tuned | 0 | 0 | none |"
        in clean_summary
    )
    assert "## Affected claims\n\nNone." in clean_summary

    workspace_doc = root / "rungraph.json"
    document = json.loads(workspace_doc.read_text(encoding="utf-8"))
    document["claims"][0]["id"] = "same-claim"
    workspace_doc.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    metrics = root / "tuned" / "metrics.json"
    metrics.write_text(
        metrics.read_text(encoding="utf-8").replace('"accuracy": 0.9', '"accuracy": 0.8'),
        encoding="utf-8",
    )
    findings_output = tmp_path / "duplicate-claims-findings-output.txt"
    findings = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            findings_output,
            scope="workspace",
            path="fixtures/duplicate-claims",
        ),
        workspace,
    )
    assert findings.returncode == 1, findings.stdout + findings.stderr
    assert _read_outputs(findings_output) == {
        "exit-code": "1",
        "status": "findings",
        "flagmark-version": EXPECTED_VERSION,
    }
    findings_summary = _summary_frames(findings.stdout)[0]
    assert CONSISTENCY_REASON not in findings_summary
    assert "- same-claim (member tuned): at-risk" in findings_summary
    assert "- same-claim (workspace): at-risk" in findings_summary
    assert "result-value-mismatch" in findings_summary


@REQUIRES_HARNESS
def test_q09_golden_usage_error_and_startup_invalid_output(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q09-usage-venv", entry_kind="none")
    output = tmp_path / "usage-output.txt"
    capture = tmp_path / "usage-pip.json"
    step_summary = tmp_path / "usage-step.md"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        scope="bogus",
        extra={
            "CAPTURE_PATH": str(capture),
            "GITHUB_STEP_SUMMARY": str(step_summary),
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "scope must be exactly experiment or workspace; exit code 2." in result.stderr
    assert not capture.exists()
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }
    _assert_canonical_summary(result.stdout, "usage-error")
    assert step_summary.read_text(encoding="utf-8") == GOLDEN["usage-error"]

    for index, (label, value) in enumerate(
        (
            ("empty", ""),
            ("relative", "relative-output.txt"),
            ("inside", str(workspace / "github-output.txt")),
        )
    ):
        unsafe_step = tmp_path / f"unsafe-step-{index}.md"
        env_unsafe = _direct_env(
            workspace,
            runner_temp,
            home,
            tmp_path / f"unused-{label}.txt",
            extra={"CAPTURE_PATH": str(capture), "GITHUB_STEP_SUMMARY": str(unsafe_step)},
        )
        env_unsafe["GITHUB_OUTPUT"] = value
        result_unsafe = _run_launcher(python, env_unsafe, workspace)
        assert result_unsafe.returncode == 2
        assert (
            "GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2."
            in result_unsafe.stderr
        )
        assert "Could not write the Action step summary; exit code 2." in result_unsafe.stderr
        _assert_canonical_summary(result_unsafe.stdout, "startup-invalid-output")
        assert not unsafe_step.exists()
        assert "FlagMark Action: OS=" not in result_unsafe.stdout
        assert not capture.exists()
    assert not (workspace / "github-output.txt").exists()

    wrapper = _wrapper_script(tmp_path)
    unsafe_step = tmp_path / "nul-step.md"
    env_nul = _direct_env(
        workspace,
        runner_temp,
        home,
        tmp_path / "nul-output.txt",
        extra={
            "Q09_WRAPPER_MODE": "startup-nul",
            "GITHUB_STEP_SUMMARY": str(unsafe_step),
        },
    )
    nul = _run_wrapped(python, wrapper, env_nul, workspace)
    assert nul.returncode == 2
    assert (
        "GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2."
        in nul.stderr
    )
    assert "Could not write the Action step summary; exit code 2." in nul.stderr
    _assert_canonical_summary(nul.stdout, "startup-invalid-output")
    assert not unsafe_step.exists()


@REQUIRES_HARNESS
def test_q09_golden_assurance_failure_partial_and_tricky(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-synthetic-venv", entry_kind="none")
    (workspace / "fixtures" / "clean-experiment").mkdir(parents=True)
    tricky_root = workspace / "fixtures" / "tricky"
    tricky_file = tricky_root / "runs" / "é 测试" / "metrics.json"
    tricky_file.parent.mkdir(parents=True)
    tricky_file.write_text('{"accuracy": 0.75}\n', encoding="utf-8")

    _write_json_entry(
        venv,
        python,
        _clean_experiment_document(),
        exit_code=0,
        assurance_exit=2,
        script_name="q09_assurance_entry.py",
    )
    output = tmp_path / "assurance-output.txt"
    assurance = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/clean-experiment",
        ),
        workspace,
    )
    assert assurance.returncode == 2, assurance.stdout + assurance.stderr
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert "FlagMark assurance diagnostic failed; exit code 2." in assurance.stderr
    _assert_canonical_summary(assurance.stdout, "assurance-failed")

    _write_raw_entry(
        venv,
        python,
        '{"manifest": "x", "ok": tr',
        exit_code=0,
        script_name="q09_partial_entry.py",
    )
    output_partial = tmp_path / "partial-output.txt"
    partial = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_partial,
            path="fixtures/clean-experiment",
        ),
        workspace,
    )
    assert partial.returncode == 2, partial.stdout + partial.stderr
    assert _read_outputs(output_partial)["status"] == "error"
    assert MALFORMED_JSON_REASON in partial.stderr
    partial_summary = _assert_canonical_summary(partial.stdout, "partial-output")
    assert "Assurance diagnostic: completed (non-gating)" in partial_summary
    assert "## Findings" not in partial_summary
    assert "## Affected claims" not in partial_summary

    _write_raw_entry(
        venv,
        python,
        '{"manifest": "x", "ok": tr',
        exit_code=0,
        assurance_exit=2,
        script_name="q09_assurance_partial_entry.py",
    )
    output_both = tmp_path / "assurance-partial-output.txt"
    both = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_both,
            path="fixtures/clean-experiment",
        ),
        workspace,
    )
    assert both.returncode == 2, both.stdout + both.stderr
    assert _read_outputs(output_both) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
    both_summary = _summary_frames(both.stdout)[0]
    assert "- Assurance diagnostic: failed" in both_summary
    assert (
        "Validation exited 0, but the non-gating assurance diagnostic failed."
        in both_summary
    )
    assert "FlagMark assurance diagnostic failed; exit code 2." in both_summary
    assert MALFORMED_JSON_REASON not in both_summary
    assert "could not verify a complete and consistent result" not in both_summary
    assert "## Findings" not in both_summary

    tricky_document = {
        "manifest": str(tricky_root / "runevidence.json"),
        "ok": False,
        "exit_code": 1,
        "counts": {"error": 5, "warning": 0, "info": 0},
        "findings": [
            {
                "code": "hash-mismatch",
                "severity": "error",
                "message": (
                    "Artifact 'bad|id' changed: <script>alert(1)</script> "
                    "[link](javascript:alert(1)) ::error:: \x1b[31mred\x1b[0m "
                    "line1\nline2 @user `code` *em* _u_ ~s~ #h "
                    "www.example.invalid/path WWW.EXAMPLE.INVALID"
                ),
                "subject": "artifact-<img src=x onerror=alert(1)>|@user:`x`",
                "path": "runs/é 测试/metrics.json",
                "hint": (
                    "Hint with | pipe and [brackets] and "
                    "http://example.invalid/path and \\ backslash"
                ),
            },
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": (
                    "Result records 1.0 but /eval/accuracy contains 0.75; "
                    "/metrics/test/accuracy locator stays readable; absolute "
                    "/home/runner/work/repo/file.txt and C:\\Users\\runner\\file.txt and "
                    "\\\\server\\share\\file"
                ),
                "subject": "r" * 160,
                "path": "runs/" + "long/" * 60 + "metrics.json",
                "hint": None,
            },
            {
                "code": "claim-at-risk",
                "severity": "error",
                "message": "Claim 'claim-\u202eid' rests on changed evidence",
                "subject": "claim-\u202eid-\u200b-\u0007",
                "path": None,
                "hint": "Claim: 'é 测试 | <b>x</b> [y](https://evil.invalid)'",
            },
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": (
                    "Autolink probes: user@example.invalid user\\@example.invalid "
                    "user\\@example\\.invalid user&#64;example.invalid "
                    "mailto:user@example.invalid mailto\\:user@example.invalid "
                    "xmpp:user@example.invalid xmpp\\:user@example.invalid"
                ),
                "subject": "autolink-cases",
                "path": None,
                "hint": None,
            },
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": "Truncation suffix " + "a" * 279 + "wwwtail",
                "subject": "truncation-suffix-www",
                "path": None,
                "hint": None,
            },
        ],
    }
    _write_json_entry(venv, python, tricky_document, exit_code=1, script_name="q09_tricky_entry.py")
    output_tricky = tmp_path / "tricky-output.txt"
    tricky = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_tricky,
            path="fixtures/tricky",
        ),
        workspace,
    )
    assert tricky.returncode == 1, tricky.stdout + tricky.stderr
    assert _read_outputs(output_tricky)["status"] == "findings"
    tricky_summary = _assert_canonical_summary(tricky.stdout, "tricky-strings")
    assert len(tricky_summary.encode("utf-8")) == 2708
    assert hashlib.sha256(tricky_summary.encode("utf-8")).hexdigest() == (
        "d16ac9aa315b6d8b4f55d15f75178cc125832af859c9439f3677e9a4457476aa"
    )
    assert "@" not in tricky_summary
    assert "\\x40" in tricky_summary
    assert "www\\." in tricky_summary and "WWW\\." in tricky_summary
    assert "www." not in tricky_summary and "WWW." not in tricky_summary
    assert "www..." not in tricky_summary
    assert "www\\..." in tricky_summary
    assert "\x1b" not in tricky_summary
    assert "\u202e" not in tricky_summary and "\u200b" not in tricky_summary
    assert "\\u202e" in tricky_summary and "\\u200b" in tricky_summary
    assert "/metrics/test/accuracy" in tricky_summary
    assert "fixtures/tricky/runs/é 测试/metrics.json" in tricky_summary
    assert "](fixtures/tricky/runs/" not in tricky_summary
    assert "](fixtures%2F" not in tricky_summary
    assert len(re.findall(r"(?<!\\)\]\(", tricky_summary)) == 0
    assert "http\\://example.invalid/path" in tricky_summary
    assert "mailto\\:user\\x40example.invalid" in tricky_summary
    assert "xmpp\\:user\\x40example.invalid" in tricky_summary
    assert "user&amp;\\#64;example.invalid" in tricky_summary
    assert not any(line.startswith("::") for line in tricky_summary.splitlines())
    assert "\n\n\n" not in tricky_summary


@REQUIRES_HARNESS
def test_q09_truncation_goldens_and_bounds(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-trunc-venv", entry_kind="none")
    (workspace / "fixtures" / "changed-baseline-metric").mkdir(parents=True)

    long_findings = []
    for index in range(60):
        long_findings.append(
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": (
                    f"Result 'result-{index}' records 1.0 but value.json at "
                    f"/eval/accuracy contains 0.{index:02d} " + "x" * 400
                ),
                "subject": f"result-{index:03d}-" + "s" * 120,
                "path": "runs/long/metrics.json",
                "hint": "h" * 400,
            }
        )
    long_document = {
        "manifest": "/fake/runevidence.json",
        "ok": False,
        "exit_code": 1,
        "counts": {"error": 60, "warning": 0, "info": 0},
        "findings": long_findings,
    }
    _write_json_entry(
        venv, python, long_document, exit_code=1, script_name="q09_long_trunc_entry.py"
    )
    long_output = tmp_path / "long-output.txt"
    long_result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            long_output,
            path="fixtures/changed-baseline-metric",
        ),
        workspace,
    )
    assert long_result.returncode == 1
    long_summary = _assert_canonical_summary(long_result.stdout, "truncation")
    assert len(long_summary.encode("utf-8")) == 32373
    assert long_summary.encode("utf-8").decode("utf-8") == long_summary
    assert long_summary.splitlines()[-1] == (
        "_Summary truncated: omitted 22 finding(s); see the job log for the complete output._"
    )
    assert len(long_summary.splitlines()) == len(GOLDEN["truncation"].splitlines())

    compact_findings = []
    for index in range(55):
        compact_findings.append(
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": f"Result 'r{index}' records 1 but value.json contains 0",
                "subject": f"result-{index}",
                "path": "runs/tuned/metrics.json",
                "hint": None,
            }
        )
    compact_target = workspace / "fixtures" / "changed-baseline-metric" / "runs" / "tuned" / "metrics.json"
    compact_target.parent.mkdir(parents=True)
    compact_target.write_text('{"accuracy": 1}\n', encoding="utf-8")
    compact_document = {
        "manifest": "/fake/runevidence.json",
        "ok": False,
        "exit_code": 1,
        "counts": {"error": 55, "warning": 0, "info": 0},
        "findings": compact_findings,
    }
    _write_json_entry(
        venv, python, compact_document, exit_code=1, script_name="q09_compact_trunc_entry.py"
    )
    compact_output = tmp_path / "compact-output.txt"
    compact_result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            compact_output,
            path="fixtures/changed-baseline-metric",
        ),
        workspace,
    )
    assert compact_result.returncode == 1
    compact_summary = _assert_canonical_summary(compact_result.stdout, "truncation-compact")
    assert len(compact_summary.encode("utf-8")) == 8962
    assert compact_summary.splitlines()[-1] == (
        "_Summary truncated: omitted 5 finding(s); see the job log for the complete output._"
    )

    members = []
    for index in range(30):
        members.append(
            {
                "id": f"member-{index}",
                "path": f"member-{index}",
                "schema_version": "0.1",
                "load_error": None,
                "counts": {"error": 1, "warning": 0},
                "findings": [
                    {
                        "code": "result-value-mismatch",
                        "severity": "error",
                        "message": f"Member {index} mismatch",
                        "subject": f"result-{index}",
                        "path": None,
                    }
                ],
            }
        )
    claims = [
        {
            "id": f"claim-{index}",
            "member": None,
            "text": "Claim text",
            "labels": ["at-risk"],
            "label": "at-risk",
        }
        for index in range(30)
    ]
    workspace_doc = _workspace_document(members=members, claims=claims, exit_code=1)
    _write_json_entry(
        venv, python, workspace_doc, exit_code=1, script_name="q09_rowcap_entry.py"
    )
    rowcap_output = tmp_path / "rowcap-output.txt"
    rowcap_result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            rowcap_output,
            scope="workspace",
            path="fixtures/rowcap-workspace",
        ),
        workspace,
    )
    assert rowcap_result.returncode == 1
    rowcap_summaries = _summary_frames(rowcap_result.stdout)
    assert len(rowcap_summaries) == 1
    rowcap = rowcap_summaries[0]
    assert len(rowcap.encode("utf-8")) <= 32768
    assert rowcap.splitlines()[-1] == (
        "_Summary truncated: omitted 5 workspace member(s), 5 affected claim(s); "
        "see the job log for the complete output._"
    )
    assert "| member-24 | fixtures/rowcap-workspace/member-24 |" in rowcap
    assert "| member-25 | fixtures/rowcap-workspace/member-25 |" not in rowcap
    assert "- claim-24 (workspace): at-risk" in rowcap
    assert "- claim-25 (workspace): at-risk" not in rowcap

    module = _load_launcher_module()
    long_unicode_findings = []
    for index in range(50):
        long_unicode_findings.append(
            {
                "code": "result-value-mismatch",
                "severity": "error",
                "message": ("测试é" * 120) + f" {index}",
                "subject": f"subject-{index}",
                "path": None,
                "hint": None,
            }
        )
    unicode_bundle = {
        "workspace_real": str(tmp_path),
        "workspace_raw": str(tmp_path),
        "target_rel": "fixtures/unicode",
        "experiment_base_rel": "fixtures/unicode",
        "scope": "experiment",
        "path": "fixtures/unicode",
        "strict": True,
        "flagmark_version": EXPECTED_VERSION,
        "action_exit_code": 1,
        "action_status": "findings",
        "assurance_status": "not_run",
        "failure_reason": None,
        "validation": {
            "ran": True,
            "returncode": 1,
            "stdout": json.dumps(
                {
                    "manifest": "/fake/runevidence.json",
                    "ok": False,
                    "exit_code": 1,
                    "counts": {"error": 50, "warning": 0, "info": 0},
                    "findings": long_unicode_findings,
                }
            ),
        },
    }
    unicode_summary = module._build_summary(unicode_bundle)
    unicode_bytes = unicode_summary.encode("utf-8")
    assert len(unicode_bytes) <= 32768
    assert unicode_bytes.decode("utf-8") == unicode_summary
    assert unicode_summary.splitlines()[-1].startswith("_Summary truncated: omitted ")
    assert "finding(s)" in unicode_summary.splitlines()[-1]


def test_q09_sanitizer_and_safe_link_helpers(tmp_path: Path, monkeypatch) -> None:
    module = _load_launcher_module()
    assert CORRECTION_LINE.encode("utf-8") == CORRECTION_BYTES
    assert len(CORRECTION_BYTES) == 112
    assert hashlib.sha256(CORRECTION_BYTES).hexdigest() == (
        "efbf171ad5ea60812cc0c513d657dcbef0d47fefa75644bb741513b1cedcd2fb"
    )
    assert len(OVERRIDE_25) == 25
    assert hashlib.sha256(OVERRIDE_25).hexdigest() == OVERRIDE_25_SHA
    assert hashlib.sha256(b"\n" + OVERRIDE_25).hexdigest() == OVERRIDE_26_SHA

    assert module._safe_text("www.example.com", 120) == "www\\.example.com"
    assert module._safe_text("WWW.EXAMPLE.COM", 120) == "WWW\\.EXAMPLE.COM"
    assert module._safe_text("www...", 120) == "www\\..."
    assert module._safe_text("x" * 117 + "wwwZ", 120).endswith("www\\...")
    assert module._safe_text("x" * 120 + "tail", 120) == "x" * 120 + "..."
    assert module._safe_text("user@example.invalid", 120) == "user\\x40example.invalid"
    assert module._safe_text("user\\@example.invalid", 120) == "user\\\\\\x40example.invalid"
    assert module._safe_text("user\\@example\\.invalid", 120) == "user\\\\\\x40example\\\\.invalid"
    assert module._safe_text("user&#64;example.invalid", 120) == "user&amp;\\#64;example.invalid"
    assert module._safe_text("mailto\\:user@example", 120) == "mailto\\\\\\:user\\x40example"
    assert module._safe_text("xmpp:user@example", 120) == "xmpp\\:user\\x40example"
    assert module._safe_text("<b>x</b> & \"quote\"", 120) == "&lt;b&gt;x&lt;/b&gt; &amp; \"quote\""
    assert module._safe_text("a_b*c[d]e#f!g|h~i`j:k\\l", 120) == (
        "a\\_b\\*c\\[d\\]e\\#f\\!g\\|h\\~i\\`j\\:k\\\\l"
    )
    assert module._safe_text("line1\nline2\t\x07\x1b", 120) == (
        "line1\\x0aline2\\x09\\x07\\x1b"
    )
    assert module._safe_text("bidi\u202e zero\u200b", 120) == "bidi\\u202e zero\\u200b"
    assert module._safe_text("e\u0301 测试", 120) == "é 测试"
    assert module._safe_text("lead\r\ncontrol", 120) == "lead\\x0d\\x0acontrol"
    assert module._safe_text("\U0001f600", 120) == "\U0001f600"
    assert module._safe_text("\ud800", 120) == "\\ud800"
    assert module._safe_text("',\x85", 120) == "',\\x85"

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    existing_dir = workspace / "exp" / "runs" / "é 测试"
    existing_dir.mkdir(parents=True)
    existing_file = existing_dir / "metrics.json"
    existing_file.write_text("{}\n", encoding="utf-8")
    space_file = workspace / "exp" / "with space.json"
    space_file.write_text("{}\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    escape_link = workspace / "exp" / "escape"
    try:
        escape_link.symlink_to(outside, target_is_directory=True)
        symlink_supported = True
    except OSError:
        symlink_supported = False

    workspace_real = str(workspace)
    exact_paths: list[str] = []
    assert module._render_path(
        "runs/é 测试/metrics.json", workspace_real, exact_paths, "exp"
    ) == "exp/runs/é 测试/metrics.json"
    assert module._render_path("with space.json", workspace_real, exact_paths, "exp") == (
        "exp/with space.json"
    )
    assert module._render_path("runs/missing.json", workspace_real, exact_paths, "exp") == (
        "exp/runs/missing.json"
    )
    assert module._render_path("../outside", workspace_real, exact_paths, "exp") == (
        "exp/../outside"
    )
    assert module._render_path("runs\\file.json", workspace_real, exact_paths, "exp") == (
        "exp/runs\\\\file.json"
    )
    assert module._render_path("https://example.invalid/x", workspace_real, exact_paths, "exp") == (
        "exp/https\\://example.invalid/x"
    )
    untrusted_absolute_paths = (
        "C:\\Temp\\x",
        "\\\\server\\share\\x",
        "//server/share/x",
        "\\\\?\\C:\\x",
        "\\\\.\\C:\\x",
        "//?/C:/x",
        "//./C:/x",
        "/home/runner/secret.txt",
    )
    for raw_path in untrusted_absolute_paths:
        assert module._render_path(raw_path, workspace_real, exact_paths, "exp") == (
            "<redacted-path>"
        )
    with monkeypatch.context() as patched:

        def forbidden(*args, **kwargs):
            raise AssertionError(f"unexpected filesystem probe: {args!r}")

        patched.setattr(module.os.path, "realpath", forbidden)
        patched.setattr(module.os.path, "exists", forbidden)
        patched.setattr(module.os, "stat", forbidden)
        patched.setattr(module.os, "lstat", forbidden)
        for raw_path in untrusted_absolute_paths:
            assert module._render_path(raw_path, workspace_real, exact_paths, "exp") == (
                "<redacted-path>"
            )
        assert module._render_path(
            "runs/é 测试/metrics.json", workspace_real, exact_paths, "exp"
        ) == "exp/runs/é 测试/metrics.json"
    assert module._render_path("", workspace_real, exact_paths, "exp") == "<redacted-path>"
    assert module._render_path(None, workspace_real, exact_paths, "exp") == "none"
    assert module._render_path(
        str(existing_file), workspace_real, exact_paths
    ) == "exp/runs/é 测试/metrics.json"
    assert module._render_path(str(outside / "secret.txt"), workspace_real, exact_paths) == (
        "<redacted-path>"
    )
    assert str(outside / "secret.txt") in exact_paths
    if symlink_supported:
        assert module._render_path("escape/secret.txt", workspace_real, exact_paths, "exp") == (
            "exp/escape/secret.txt"
        )
        assert "](" not in module._render_path(
            "escape/secret.txt", workspace_real, exact_paths, "exp"
        )
    assert module._render_path("control\x01file", workspace_real, exact_paths, "exp") == (
        "<redacted-path>"
    )
    assert module._render_path(
        "metrics.json", workspace_real, exact_paths, "exp", "runs/é 测试"
    ) == "exp/runs/é 测试/metrics.json"

    redacted = module._redact_text(
        "path /home/runner/work/repo/file.txt and C:\\Users\\runner\\file.txt and "
        "\\\\server\\share\\file and /eval/accuracy and /metrics/test/accuracy",
        [(workspace_real, "<workspace>")],
        exact_paths,
    )
    assert "/home/runner/work/repo/file.txt" not in redacted
    assert "C:\\Users\\runner\\file.txt" not in redacted
    assert "\\\\server\\share\\file" not in redacted
    assert redacted.count("<absolute-path>") == 3
    assert "/eval/accuracy" in redacted
    assert "/metrics/test/accuracy" in redacted
    runner_temp = str(tmp_path / "runner-temp")
    runner_redacted = module._redact_text(
        f"work root {runner_temp}/work/run and runner {runner_temp} and workspace {workspace_real}/file",
        [(workspace_real, "<workspace>"), (runner_temp, "<runner-temp>")],
        [],
    )
    assert runner_temp not in runner_redacted
    assert "<runner-temp>" in runner_redacted
    assert "<workspace>" in runner_redacted

    delimiter_cases = (
        ("config=/home/runner/secret.txt", "config=<absolute-path>"),
        ("path:/home/runner/secret.txt", "path:<absolute-path>"),
        (",/home/runner/secret.txt", ",<absolute-path>"),
        ("`/home/runner/secret.txt`", "`<absolute-path>`"),
        ("=/opt/secret.txt", "=<absolute-path>"),
        ('"/Users/runner/secret.txt"', '"<absolute-path>"'),
        ("(/var/runner/secret.txt)", "(<absolute-path>)"),
        ("{/tmp/runner/secret.txt}", "{<absolute-path>}"),
        ("=C:\\Users\\runner\\secret.txt", "=<absolute-path>"),
        ("=\\\\server.invalid\\share\\x", "=<absolute-path>"),
        ("=\\\\?\\C:\\secret", "=<absolute-path>"),
        ("=\\\\.\\C:\\secret", "=<absolute-path>"),
        ("=//server.invalid/share/x", "=<absolute-path>"),
        ("=//?/C:/secret", "=<absolute-path>"),
        ("=//./C:/secret", "=<absolute-path>"),
    )
    for raw_text, expected in delimiter_cases:
        assert module._redact_text(raw_text, [], []) == expected
    pointer_text = module._redact_text(
        "locators /eval/accuracy /metrics/test/accuracy stay; "
        "named /data/0/loss /data/0/secret and config=/home/runner/secret.txt",
        [],
        [],
    )
    assert "/eval/accuracy" in pointer_text
    assert "/metrics/test/accuracy" in pointer_text
    assert "/data/0/loss" not in pointer_text
    assert "/data/0/secret" not in pointer_text
    assert pointer_text == (
        "locators /eval/accuracy /metrics/test/accuracy stay; "
        "named <absolute-path> <absolute-path> and config=<absolute-path>"
    )


def test_q09_path_rendering_never_probes_untrusted_absolute_paths(
    tmp_path: Path, monkeypatch
) -> None:
    module = _load_launcher_module()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    untrusted_paths = (
        "\\\\server.invalid\\share\\x",
        "//server.invalid/share/x",
        "\\\\?\\C:\\secret",
        "\\\\.\\C:\\secret",
        "//?/C:/secret",
        "//./C:/secret",
        "/home/runner/secret.txt",
        "/opt/secret.txt",
        "C:\\Users\\runner\\secret.txt",
    )
    exact_paths: list[str] = []
    calls: list[object] = []
    real_realpath = os.path.realpath
    real_exists = os.path.exists
    real_stat = os.stat
    real_lstat = os.lstat

    def forbidden_if_untrusted(name: str, original):
        def wrapped(path, *args, **kwargs):
            text = os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else str(path)
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            if text in untrusted_paths:
                calls.append((name, text))
                raise AssertionError(f"unexpected filesystem probe: {name} {text!r}")
            return original(path, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(
        module.os.path, "realpath", forbidden_if_untrusted("realpath", real_realpath)
    )
    monkeypatch.setattr(
        module.os.path, "exists", forbidden_if_untrusted("exists", real_exists)
    )
    monkeypatch.setattr(module.os, "stat", forbidden_if_untrusted("stat", real_stat))
    monkeypatch.setattr(module.os, "lstat", forbidden_if_untrusted("lstat", real_lstat))
    for raw_path in untrusted_paths:
        assert module._render_path(raw_path, str(workspace), exact_paths, "exp") == (
            "<redacted-path>"
        )
    assert calls == []
    assert exact_paths == list(untrusted_paths)


def test_q09_summary_redacts_all_fields_and_preserves_pointers(tmp_path: Path) -> None:
    module = _load_launcher_module()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    findings_member = [
        {
            "code": "code=/home/runner/code",
            "severity": "error",
            "message": (
                "config=/home/runner/secret.txt path:/home/runner/second.txt "
                ",/opt/third.txt `/var/runner/fourth.txt` =C:\\Users\\runner\\secret.txt "
                "\\\\server.invalid\\share\\x /eval/accuracy /metrics/test/accuracy "
                "/data/0/loss /data/0/secret"
            ),
            "subject": "subject=/home/runner/subject.txt",
            "path": "runs/metrics.json",
            "hint": "hint=/tmp/runner/hint.txt and /opt/secret.txt",
        },
        {
            "code": "other",
            "severity": "error",
            "message": "value.json at /eval/accuracy and /data/0/secret",
            "subject": "plain",
            "path": "/home/runner/secret-finding.txt",
            "hint": None,
        },
    ]
    parsed_document = {
        "format": "rungraph-validate",
        "version": "0.1",
        "check_policy": {"directory_artifacts": False},
        "baseline": None,
        "members": [
            {
                "id": "member=/home/runner/member-id",
                "path": "/opt/member-path",
                "schema_version": "0.1",
                "load_error": "load=/tmp/runner/load-error.txt and C:\\Users\\runner\\load.txt",
                "counts": {"error": 2, "warning": 0},
                "findings": findings_member,
            }
        ],
        "claims": [
            {
                "id": "claim=/home/runner/claim-id",
                "member": "member=/home/runner/member-id",
                "text": "claim text /home/runner/claim.txt",
                "labels": ["/home/runner/label"],
                "label": "/home/runner/label",
            }
        ],
        "impact": [],
        "exit_code": 1,
    }
    bundle = {
        "workspace_real": str(workspace),
        "workspace_raw": str(workspace),
        "runner_temp": str(tmp_path / "runner-temp"),
        "work_root": str(tmp_path / "work-root"),
        "install_dir": str(tmp_path / "install"),
        "run_dir": str(tmp_path / "run"),
        "target_rel": "fixtures/ws",
        "experiment_base_rel": "fixtures/ws",
        "scope": "workspace",
        "path": "fixtures/ws",
        "strict": True,
        "flagmark_version": EXPECTED_VERSION,
        "action_exit_code": 1,
        "action_status": "findings",
        "assurance_status": "not_run",
        "failure_reason": None,
        "validation": {
            "ran": True,
            "returncode": 1,
            "stdout": b"",
            "capture_overflow": False,
        },
        "evaluation": ("workspace", parsed_document, None),
    }
    summary = module._build_summary(bundle)
    for leaked in (
        "/home/runner",
        "/opt/member-path",
        "/opt/third.txt",
        "/opt/secret.txt",
        "/tmp/runner",
        "/var/runner",
        "C:\\Users\\runner\\secret.txt",
        "C:\\Users\\runner\\load.txt",
        "server.invalid",
        "=C:",
    ):
        assert leaked not in summary, f"leaked {leaked!r} in {summary!r}"
    assert "fixtures/ws/runs/metrics.json" in summary
    assert "fixtures/ws/&lt;redacted-path&gt;/runs" not in summary
    assert "fixtures/ws/<redacted-path>/runs" not in summary
    assert "/eval/accuracy" in summary
    assert "/metrics/test/accuracy" in summary
    assert "/data/0/loss" not in summary
    assert "/data/0/secret" not in summary
    assert "/data/" not in summary
    assert summary.count("&lt;absolute-path&gt;") >= 8
    assert "<redacted-path>" in summary
    assert str(workspace) not in summary
    assert str(tmp_path / "runner-temp") not in summary

    error_document = {
        "format": "rungraph-error",
        "version": "0.1",
        "command": "validate",
        "error": {
            "code": "code=/home/runner/error-code",
            "message": "config=/home/runner/error.txt at /eval/accuracy and /data/0/secret",
        },
        "exit_code": 2,
    }
    error_bundle = {
        **bundle,
        "action_exit_code": 2,
        "action_status": "error",
        "validation": {
            "ran": True,
            "returncode": 2,
            "stdout": b"",
            "capture_overflow": False,
        },
        "evaluation": ("workspace-error", error_document, None),
    }
    error_summary = module._build_summary(error_bundle)
    assert "/home/runner" not in error_summary
    assert "config=&lt;absolute-path&gt; at /eval/accuracy and &lt;absolute-path&gt;" in error_summary
    assert "code=&lt;absolute-path&gt;" in error_summary

    failure_bundle = {
        **bundle,
        "action_exit_code": 2,
        "action_status": "error",
        "failure_reason": "config=/home/runner/failure.txt and /opt/failure.txt",
        "validation": {
            "ran": False,
            "returncode": None,
            "stdout": b"",
            "capture_overflow": False,
        },
        "evaluation": (None, None, None),
    }
    failure_summary = module._build_summary(failure_bundle)
    assert "/home/runner" not in failure_summary
    assert "/opt/failure.txt" not in failure_summary
    assert "config=&lt;absolute-path&gt; and &lt;absolute-path&gt;" in failure_summary


def test_q09_full_summary_probe_never_touches_untrusted_paths(
    tmp_path: Path, monkeypatch
) -> None:
    module = _load_launcher_module()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    untrusted_paths = (
        "\\\\server.invalid\\share\\x",
        "//server.invalid/share/x",
        "\\\\?\\C:\\secret",
        "\\\\.\\C:\\secret",
        "/home/runner/secret.txt",
        "/opt/secret.txt",
        "/tmp/runner/hint.txt",
        "C:\\Users\\runner\\secret.txt",
    )
    parsed_document = {
        "format": "rungraph-validate",
        "version": "0.1",
        "check_policy": {"directory_artifacts": False},
        "baseline": None,
        "members": [
            {
                "id": "member=/home/runner/member-id",
                "path": untrusted_paths[0],
                "schema_version": "0.1",
                "load_error": f"load={untrusted_paths[6]} and ={untrusted_paths[7]}",
                "counts": {"error": 1, "warning": 0},
                "findings": [
                    {
                        "code": "code=/home/runner/code",
                        "severity": "error",
                        "message": (
                            f"subject={untrusted_paths[4]} hint={untrusted_paths[5]} "
                            "config=//server.invalid/share/x =C:\\Users\\runner\\secret.txt"
                        ),
                        "subject": f"subject={untrusted_paths[4]}",
                        "path": untrusted_paths[2],
                        "hint": f"hint={untrusted_paths[3]}",
                    }
                ],
            }
        ],
        "claims": [],
        "impact": [],
        "exit_code": 1,
    }
    bundle = {
        "workspace_real": str(workspace),
        "workspace_raw": str(workspace),
        "runner_temp": str(tmp_path / "runner-temp"),
        "work_root": str(tmp_path / "work-root"),
        "install_dir": str(tmp_path / "install"),
        "run_dir": str(tmp_path / "run"),
        "target_rel": "fixtures/ws",
        "experiment_base_rel": "fixtures/ws",
        "scope": "workspace",
        "path": "fixtures/ws",
        "strict": True,
        "flagmark_version": EXPECTED_VERSION,
        "action_exit_code": 1,
        "action_status": "findings",
        "assurance_status": "not_run",
        "failure_reason": None,
        "validation": {
            "ran": True,
            "returncode": 1,
            "stdout": b"",
            "capture_overflow": False,
        },
        "evaluation": ("workspace", parsed_document, None),
    }
    real_realpath = os.path.realpath
    real_exists = os.path.exists
    real_stat = os.stat
    real_lstat = os.lstat
    probe_calls: list[tuple[str, str]] = []
    marker_list = (
        *untrusted_paths,
        "server.invalid",
        "\\\\?\\",
        "\\\\.\\",
        "/home/runner",
        "/opt/",
        "/tmp/runner",
        "C:\\Users\\runner\\secret",
    )

    def guard(name: str, original):
        def wrapped(path, *args, **kwargs):
            text = os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else str(path)
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            if any(marker in text for marker in marker_list):
                probe_calls.append((name, text))
                raise AssertionError(f"{name} probed untrusted path {text!r}")
            return original(path, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(module.os.path, "realpath", guard("realpath", real_realpath))
    monkeypatch.setattr(module.os.path, "exists", guard("exists", real_exists))
    monkeypatch.setattr(module.os, "stat", guard("stat", real_stat))
    monkeypatch.setattr(module.os, "lstat", guard("lstat", real_lstat))
    summary = module._build_summary(bundle)
    assert probe_calls == []
    for marker in (
        "server.invalid",
        "\\\\?\\",
        "\\\\.\\",
        "/home/runner",
        "/opt/secret",
        "/tmp/runner",
        "C:\\Users\\runner\\secret.txt",
    ):
        assert marker not in summary
    assert "could not verify a complete and consistent result" not in summary
    assert "&lt;absolute-path&gt;" in summary
    assert "<redacted-path>" in summary


def test_q09_validation_consistency_matrix() -> None:
    module = _load_launcher_module()
    consistent = module.CONSISTENCY_REASON
    assert consistent == CONSISTENCY_REASON

    def evaluate(document: object, scope: str, returncode: int, strict: bool = True):
        validation = {
            "ran": True,
            "returncode": returncode,
            "stdout": json.dumps(document),
            "capture_overflow": False,
        }
        return module._evaluate_validation(scope, strict, validation)

    base_experiment = {
        "manifest": "/fake/runevidence.json",
        "ok": True,
        "exit_code": 0,
        "counts": {"error": 0, "warning": 0, "info": 0},
        "findings": [],
    }
    assert evaluate(base_experiment, "experiment", 0)[0] == "experiment"

    def finding(code: str = "x", severity: str = "error", **overrides):
        entry = {
            "code": code,
            "severity": severity,
            "message": "message",
            "subject": None,
            "path": None,
            "hint": None,
        }
        entry.update(overrides)
        return entry

    experiment_cases = []
    case = copy.deepcopy(base_experiment)
    case["counts"]["error"] = 1
    case["findings"] = [finding()]
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["counts"]["warning"] = 1
    case["findings"] = [finding("w", "warning")]
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["ok"] = False
    case["exit_code"] = 1
    experiment_cases.append((case, 1, True))
    case = copy.deepcopy(base_experiment)
    case["ok"] = False
    case["exit_code"] = 1
    case["counts"]["warning"] = 1
    case["findings"] = [finding("w", "warning")]
    experiment_cases.append((case, 1, False))
    case = copy.deepcopy(base_experiment)
    del case["manifest"]
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["ok"] = 1
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["exit_code"] = 1
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["counts"]["error"] = -1
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["counts"]["info"] = 1
    experiment_cases.append((case, 0, True))
    case = copy.deepcopy(base_experiment)
    case["findings"] = [{"code": "x", "severity": "error", "message": "m"}]
    experiment_cases.append((case, 0, True))
    for document, returncode, strict in experiment_cases:
        assert evaluate(document, "experiment", returncode, strict) == (
            None,
            None,
            consistent,
        )

    warning_doc = copy.deepcopy(base_experiment)
    warning_doc["counts"]["warning"] = 1
    warning_doc["findings"] = [finding("w", "warning")]
    assert evaluate(warning_doc, "experiment", 0, False)[0] == "experiment"
    valid_error = copy.deepcopy(base_experiment)
    valid_error["ok"] = False
    valid_error["exit_code"] = 2
    valid_error["counts"]["error"] = 1
    valid_error["findings"] = [finding()]
    assert evaluate(valid_error, "experiment", 2)[0] == "experiment"

    base_workspace = {
        "format": "rungraph-validate",
        "version": "0.1",
        "check_policy": {"directory_artifacts": False},
        "baseline": None,
        "members": [
            {
                "id": "m1",
                "path": "m1",
                "schema_version": "0.1",
                "load_error": None,
                "counts": {"error": 0, "warning": 0},
                "findings": [],
            }
        ],
        "claims": [
            {
                "id": "c1",
                "member": "m1",
                "text": "claim",
                "labels": ["supported"],
                "label": "supported",
            }
        ],
        "impact": [],
        "exit_code": 0,
    }
    assert evaluate(base_workspace, "workspace", 0)[0] == "workspace"

    duplicate_claim_ids = copy.deepcopy(base_workspace)
    duplicate_claim_ids["members"].append(
        {
            "id": "m2",
            "path": "m2",
            "schema_version": "0.1",
            "load_error": None,
            "counts": {"error": 0, "warning": 0},
            "findings": [],
        }
    )
    duplicate_claim_ids["claims"].extend(
        [
            {
                "id": "c1",
                "member": "m2",
                "text": "second member claim",
                "labels": ["supported"],
                "label": "supported",
            },
            {
                "id": "c1",
                "member": None,
                "text": "workspace claim with the same id",
                "labels": ["supported"],
                "label": "supported",
            },
        ]
    )
    duplicate_claim_ids["impact"] = [
        {
            "member": "m1",
            "subject": "s",
            "node": "n",
            "code": "c",
            "claims": ["c1", "c1", "c1"],
        }
    ]
    assert evaluate(duplicate_claim_ids, "workspace", 0)[0] == "workspace"
    fewer_impact_claims = copy.deepcopy(duplicate_claim_ids)
    fewer_impact_claims["impact"][0]["claims"] = ["c1", "c1"]
    assert evaluate(fewer_impact_claims, "workspace", 0)[0] == "workspace"
    too_many_impact_claims = copy.deepcopy(duplicate_claim_ids)
    too_many_impact_claims["impact"][0]["claims"] = ["c1", "c1", "c1", "c1"]
    assert evaluate(too_many_impact_claims, "workspace", 0) == (
        None,
        None,
        consistent,
    )

    workspace_rejections = []
    case = copy.deepcopy(base_workspace)
    case["claims"].append(copy.deepcopy(case["claims"][0]))
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    workspace_claim = {
        "id": "c1",
        "member": None,
        "text": "workspace claim",
        "labels": ["supported"],
        "label": "supported",
    }
    case["claims"].append(copy.deepcopy(workspace_claim))
    case["claims"].append(copy.deepcopy(workspace_claim))
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["claims"][0]["member"] = "missing"
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["claims"][0]["member"] = ""
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["exit_code"] = 1
    workspace_rejections.append((case, 1, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["load_error"] = "broken"
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["counts"]["warning"] = 1
    case["members"][0]["findings"] = [finding("w", "warning", hint=None)]
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["version"] = "0.2"
    workspace_rejections.append((case, 0, True))
    for key in ("error", "warning"):
        case = copy.deepcopy(base_workspace)
        del case["members"][0]["counts"][key]
        workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["counts"]["error"] = -1
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["counts"]["error"] = 1
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["load_error"] = "broken"
    case["members"][0]["counts"]["error"] = 1
    case["members"][0]["findings"] = [finding(hint=None)]
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["members"][0]["load_error"] = "broken"
    case["exit_code"] = 1
    case["claims"][0] = {
        "id": "c1",
        "member": "m1",
        "text": "claim",
        "labels": ["at-risk"],
        "label": "at-risk",
    }
    assert evaluate(case, "workspace", 1)[0] == "workspace"
    for labels, label in (
        (["supported", "supported"], "supported"),
        (["bogus"], "bogus"),
        (["supported", "uncited"], "uncited"),
        ([], "supported"),
    ):
        case = copy.deepcopy(base_workspace)
        case["exit_code"] = 1
        case["members"][0]["load_error"] = "broken"
        case["claims"][0]["labels"] = labels
        case["claims"][0]["label"] = label
        workspace_rejections.append((case, 1, True))
    case = copy.deepcopy(base_workspace)
    case["claims"][0]["labels"] = []
    case["claims"][0]["label"] = "uncited"
    case["exit_code"] = 1
    case["members"][0]["load_error"] = "broken"
    assert evaluate(case, "workspace", 1)[0] == "workspace"
    case = copy.deepcopy(base_workspace)
    case["impact"] = [
        {"member": "missing", "subject": "s", "node": "n", "code": "c", "claims": []}
    ]
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["impact"] = [
        {"member": "m1", "subject": "s", "node": "n", "code": "c", "claims": ["missing"]}
    ]
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["impact"] = [
        {"member": "m1", "subject": "", "node": "n", "code": "c", "claims": []}
    ]
    workspace_rejections.append((case, 0, True))
    case = copy.deepcopy(base_workspace)
    case["impact"] = [
        {"member": "m1", "subject": "s", "node": "n", "code": "c", "claims": ["c1", "c1"]}
    ]
    workspace_rejections.append((case, 0, True))
    for document, returncode, strict in workspace_rejections:
        assert evaluate(document, "workspace", returncode, strict) == (
            None,
            None,
            consistent,
        )

    warning_workspace = copy.deepcopy(base_workspace)
    warning_workspace["members"][0]["counts"]["warning"] = 1
    warning_workspace["members"][0]["findings"] = [finding("w", "warning", hint=None)]
    assert evaluate(warning_workspace, "workspace", 0, False)[0] == "workspace"
    warning_workspace_exit_one = copy.deepcopy(warning_workspace)
    warning_workspace_exit_one["exit_code"] = 1
    assert evaluate(warning_workspace_exit_one, "workspace", 1, True)[0] == "workspace"

    workspace_error = {
        "format": "rungraph-error",
        "version": "0.1",
        "command": "validate",
        "error": {"code": "workspace", "message": "broken"},
        "exit_code": 2,
    }
    assert evaluate(workspace_error, "workspace", 2)[0] == "workspace-error"
    bad_error = copy.deepcopy(workspace_error)
    bad_error["error"]["code"] = ""
    assert evaluate(bad_error, "workspace", 2) == (None, None, consistent)
    bad_error = copy.deepcopy(workspace_error)
    bad_error["exit_code"] = 1
    assert evaluate(bad_error, "workspace", 1) == (None, None, consistent)
    assert evaluate(["not", "a", "dict"], "experiment", 1) == (None, None, consistent)

    overflow = {
        "ran": True,
        "returncode": 1,
        "stdout": b"{}",
        "capture_overflow": True,
    }
    assert module._evaluate_validation("experiment", True, overflow) == (
        None,
        None,
        CAPTURE_LIMIT_REASON,
    )
    malformed = {
        "ran": True,
        "returncode": 0,
        "stdout": '{"broken": ',
        "capture_overflow": False,
    }
    assert module._evaluate_validation("experiment", True, malformed) == (
        None,
        None,
        MALFORMED_JSON_REASON,
    )


@REQUIRES_HARNESS
def test_q09_step_summary_contract(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-step-venv", entry_kind="none")
    _write_json_entry(
        venv, python, _clean_experiment_document(), exit_code=0, script_name="q09_step_entry.py"
    )
    (workspace / "fixtures" / "clean-experiment").mkdir(parents=True)
    golden_bytes = GOLDEN["clean-experiment"].encode("utf-8")

    def run_clean(label: str, step_value: str | None, *, mode: str | None = None):
        output = tmp_path / f"output-{label}.txt"
        extra: dict[str, str] = {}
        if step_value is not None:
            extra["GITHUB_STEP_SUMMARY"] = step_value
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/clean-experiment",
            extra=extra,
        )
        if mode is None:
            return _run_launcher(python, env, workspace), output
        env["Q09_WRAPPER_MODE"] = mode
        wrapper = _wrapper_script(tmp_path)
        return _run_wrapped(python, wrapper, env, workspace), output

    unset = tmp_path / "not-used.md"
    result, output = run_clean("unset", None)
    assert result.returncode == 0
    assert _read_outputs(output)["status"] == "clean"
    _assert_canonical_summary(result.stdout, "clean-experiment")
    assert not unset.exists()

    result, output = run_clean("empty", "")
    assert result.returncode == 0
    _assert_canonical_summary(result.stdout, "clean-experiment")

    normal = tmp_path / "normal-step.md"
    normal.write_text("existing=line\n", encoding="utf-8")
    result, output = run_clean("normal", str(normal))
    assert result.returncode == 0
    assert normal.read_text(encoding="utf-8") == "existing=line\n" + GOLDEN["clean-experiment"]
    _assert_canonical_summary(result.stdout, "clean-experiment")

    relative_error = workspace / "relative-summary.md"
    result, output = run_clean("relative", "relative-summary.md")
    assert result.returncode == 2
    assert not relative_error.exists()
    assert "Could not write the Action step summary; exit code 2." in result.stderr
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
    relative_summary = _summary_frames(result.stdout)[0]
    assert "- Action status: error (exit code 2)" in relative_summary
    assert "## Failure" in relative_summary
    assert "Could not write the Action step summary; exit code 2." in relative_summary

    inside = workspace / "inside-summary.md"
    result, output = run_clean("inside", str(inside))
    assert result.returncode == 2
    assert not inside.exists()
    assert _read_outputs(output)["status"] == "error"
    assert "- Action status: error (exit code 2)" in _summary_frames(result.stdout)[0]

    symlink_target = tmp_path / "symlink-target.md"
    symlink_target.write_text("unchanged\n", encoding="utf-8")
    symlink_path = tmp_path / "symlink-step.md"
    try:
        symlink_path.symlink_to(symlink_target)
        symlink_supported = True
    except OSError:
        symlink_supported = False
    if symlink_supported:
        result, output = run_clean("symlink", str(symlink_path))
        assert result.returncode == 2
        assert symlink_target.read_text(encoding="utf-8") == "unchanged\n"
        assert symlink_path.is_symlink()
        assert _read_outputs(output)["status"] == "error"

    directory_step = tmp_path / "directory-step"
    directory_step.mkdir()
    result, output = run_clean("directory", str(directory_step))
    assert result.returncode == 2
    assert directory_step.is_dir()
    assert _read_outputs(output)["status"] == "error"

    missing_parent = tmp_path / "missing-parent" / "sub" / "summary.md"
    result, output = run_clean("missing-parent", str(missing_parent))
    assert result.returncode == 2
    assert not missing_parent.exists()
    assert _read_outputs(output)["status"] == "error"

    boundary = tmp_path / "boundary-step.md"
    filler_size = 1048576 - 256 - len(golden_bytes)
    boundary.write_bytes(b"x" * filler_size)
    result, output = run_clean("boundary", str(boundary), mode="output-fail")
    assert result.returncode == 2
    boundary_bytes = boundary.read_bytes()
    assert len(boundary_bytes) <= 1048576
    assert boundary_bytes[:filler_size] == b"x" * filler_size
    assert boundary_bytes[filler_size : filler_size + len(golden_bytes)] == golden_bytes
    assert boundary_bytes.endswith(CORRECTION_BYTES)
    assert boundary_bytes.endswith(b"\n" + CORRECTION_BYTES)
    assert len(boundary_bytes) == filler_size + len(golden_bytes) + 1 + len(CORRECTION_BYTES)
    outputs_bytes = Path(output).read_bytes()
    assert outputs_bytes == OVERRIDE_25
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)

    over = tmp_path / "over-cap-step.md"
    over.write_bytes(b"x" * (filler_size + 1))
    result, output = run_clean("over-cap", str(over))
    assert result.returncode == 2
    assert over.stat().st_size == filler_size + 1
    assert "Could not write the Action step summary; exit code 2." in result.stderr
    assert _read_outputs(output)["status"] == "error"
    over_summary = _summary_frames(result.stdout)[0]
    assert "- Action status: error (exit code 2)" in over_summary
    assert "## Findings" in over_summary

    step_partial = tmp_path / "step-partial.md"
    step_partial.write_text("prefix\n", encoding="utf-8")
    result, output = run_clean("step-partial", str(step_partial), mode="step-partial-fail")
    assert result.returncode == 2
    step_partial_text = step_partial.read_text(encoding="utf-8")
    assert step_partial_text.startswith("prefix\n")
    assert step_partial_text.endswith(CORRECTION_LINE)
    assert normal.read_text(encoding="utf-8") == "existing=line\n" + GOLDEN["clean-experiment"]
    assert "Could not write the Action step summary; exit code 2." in result.stderr
    assert _read_outputs(output)["status"] == "error"

    step_partial_no_corr = tmp_path / "step-partial-no-corr.md"
    step_partial_no_corr.write_text("prefix\n", encoding="utf-8")
    result, output = run_clean(
        "step-partial-no-corr",
        str(step_partial_no_corr),
        mode="step-partial-fail-no-correction",
    )
    assert result.returncode == 2
    assert "Could not append the Action step summary correction; exit code 2." in result.stderr
    assert "Could not write the Action step summary; exit code 2." in result.stderr
    assert _read_outputs(output)["status"] == "error"
    assert step_partial_no_corr.read_text(encoding="utf-8").startswith("prefix\n")


@REQUIRES_HARNESS
def test_q09_github_output_buffered_payload_and_failure_overrides(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-output-venv", entry_kind="none")
    _write_json_entry(
        venv, python, _clean_experiment_document(), exit_code=0, script_name="q09_output_entry.py"
    )
    (workspace / "fixtures" / "clean-experiment").mkdir(parents=True)
    wrapper = _wrapper_script(tmp_path)

    def run_mode(
        label: str, mode: str, *, step: bool = True, initial: bytes = b""
    ):
        output = tmp_path / f"output-{label}.txt"
        if initial:
            output.write_bytes(initial)
        extra: dict[str, str] = {"Q09_WRAPPER_MODE": mode}
        step_path = tmp_path / f"step-{label}.md"
        if step:
            step_path.write_text("prefix\n", encoding="utf-8")
            extra["GITHUB_STEP_SUMMARY"] = str(step_path)
        record = tmp_path / f"record-{label}.json"
        extra["Q09_RECORD_PATH"] = str(record)
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/clean-experiment",
            extra=extra,
        )
        result = _run_wrapped(python, wrapper, env, workspace)
        return result, output, step_path, record

    result, output, step_path, record = run_mode("record", "record-output")
    assert result.returncode == 0
    assert _read_outputs(output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    recorded = json.loads(record.read_text(encoding="utf-8"))
    assert recorded == [
        f"exit-code=0\nflagmark-version={EXPECTED_VERSION}\nstatus=clean\n"
    ]
    assert len(recorded) == 1
    assert output.read_text(encoding="utf-8").endswith(
        f"exit-code=0\nflagmark-version={EXPECTED_VERSION}\nstatus=clean\n"
    )
    assert step_path.read_text(encoding="utf-8") == "prefix\n" + GOLDEN["clean-experiment"]

    result, output, step_path, _record = run_mode(
        "count-mismatch", "count-mismatch-full-write"
    )
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert b"status=error" in output.read_bytes()
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode("fail", "output-fail")
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert hashlib.sha256(output.read_bytes()).hexdigest() == OVERRIDE_25_SHA
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert len(_correction_frames(result.stdout)) == 1
    assert _summary_frames(result.stdout) == [GOLDEN["clean-experiment"]]
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)
    assert step_path.read_text(encoding="utf-8").startswith("prefix\n" + GOLDEN["clean-experiment"])

    result, output, step_path, _record = run_mode("first-line", "partial-first-line")
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert hashlib.sha256(output.read_bytes()).hexdigest() == OVERRIDE_25_SHA
    assert b"status=clean" not in output.read_bytes()
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    initial_tail = b"existing=no-newline"
    result, output, step_path, _record = run_mode(
        "first-line-existing", "partial-first-line", initial=initial_tail
    )
    assert result.returncode == 2
    expected_existing = initial_tail + b"\n" + OVERRIDE_25
    assert output.read_bytes() == expected_existing
    assert output.read_bytes().startswith(initial_tail)
    assert hashlib.sha256(output.read_bytes()[-26:]).hexdigest() == OVERRIDE_26_SHA
    assert b"status=clean" not in output.read_bytes()
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode("midline", "partial-midline")
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert b"status=clean" not in output.read_bytes()
    assert b"flagmark-version=0.2\n" not in output.read_bytes()
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode(
        "after-status-no-override", "partial-after-status-fail-override"
    )
    assert result.returncode == 2
    contents = output.read_bytes()
    assert contents == b""
    assert b"exit-code=0" not in contents
    assert b"status=clean" not in contents
    assert b"status=error" not in contents
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert "Could not append GITHUB_OUTPUT error overrides; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode(
        "midline-no-override", "midline-override-fail"
    )
    assert result.returncode == 2
    contents = output.read_bytes()
    assert contents == b""
    assert b"status=clean" not in contents
    assert b"status=error" not in contents
    assert b"flagmark-version=0.2" not in contents
    assert "Could not append GITHUB_OUTPUT error overrides; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode(
        "final-lf-no-override", "partial-final-lf-fail-override"
    )
    assert result.returncode == 2
    contents = output.read_bytes()
    assert contents == b""
    assert b"exit-code=0" not in contents
    assert b"status=clean" not in contents
    assert b"status=error" not in contents
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert "Could not append GITHUB_OUTPUT error overrides; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    initial_line = b"existing=line\n"
    result, output, step_path, _record = run_mode(
        "final-lf-existing", "partial-final-lf-fail-override", initial=initial_line
    )
    assert result.returncode == 2
    assert output.read_bytes() == initial_line
    assert b"exit-code=0" not in output.read_bytes()
    assert b"status=clean" not in output.read_bytes()
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert "Could not append GITHUB_OUTPUT error overrides; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    for label, mode in (
        ("override-short", "partial-override-short"),
        ("override-raise", "partial-override-then-raise"),
    ):
        result, output, step_path, _record = run_mode(label, mode)
        assert result.returncode == 2
        contents = output.read_bytes()
        assert contents == b""
        assert b"exit-code=2" not in contents
        assert b"status=error" not in contents
        assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
        assert "Could not append GITHUB_OUTPUT error overrides; exit code 2." in result.stderr
        assert _correction_frames(result.stdout)
        assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode(
        "stdout-correction-fail", "output-fail-stdout-correction-fail"
    )
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert "Could not write the Action output correction; exit code 2." in result.stderr
    assert _correction_frames(result.stdout) == []
    assert step_path.read_text(encoding="utf-8").endswith("\n" + CORRECTION_LINE)

    result, output, step_path, _record = run_mode(
        "step-correction-fail", "output-fail-step-correction-fail"
    )
    assert result.returncode == 2
    assert output.read_bytes() == OVERRIDE_25
    assert "Could not write GITHUB_OUTPUT; exit code 2." in result.stderr
    assert "Could not append the Action step summary correction; exit code 2." in result.stderr
    assert _correction_frames(result.stdout)
    assert step_path.read_text(encoding="utf-8") == "prefix\n" + GOLDEN["clean-experiment"]

    result, output, step_path, _record = run_mode(
        "all-corrections-fail", "output-fail-all-corrections-fail"
    )
    assert result.returncode == 2
    assert output.exists() and output.read_bytes() == b""
    assert b"status=clean" not in output.read_bytes()
    for message in (
        "Could not write GITHUB_OUTPUT; exit code 2.",
        "Could not write the Action output correction; exit code 2.",
        "Could not append the Action step summary correction; exit code 2.",
        "Could not append GITHUB_OUTPUT error overrides; exit code 2.",
    ):
        assert message in result.stderr
    assert _correction_frames(result.stdout) == []
    assert step_path.read_text(encoding="utf-8") == "prefix\n" + GOLDEN["clean-experiment"]


@REQUIRES_HARNESS
def test_q09_validation_capture_limit_and_malformed_states(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-limit-venv", entry_kind="none")
    oversize_script = (
        "import os\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    print('Assurance categories:', flush=True)\n"
        "    raise SystemExit(0)\n"
        "prefix = '{\"manifest\": \"/fake/runevidence.json\", \"ok\": false, \"exit_code\": 1, '\n"
        "sys.stdout.write(prefix)\n"
        "sys.stdout.write('\"pad\": \"' + 'A' * 2097152 + '\"}')\n"
        "sys.stdout.write('\\nTAIL_MARKER\\n')\n"
        "sys.stdout.flush()\n"
        "raise SystemExit(1)\n"
    )
    _write_entry(venv, python, script_text=oversize_script, script_name="q09_oversize_entry.py")
    output = tmp_path / "oversize-output.txt"
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/oversize",
        ),
        workspace,
    )
    assert result.returncode == 2
    assert _read_outputs(output)["status"] == "error"
    assert "TAIL_MARKER" in result.stdout
    summary = _summary_frames(result.stdout)[0]
    assert len(summary.encode("utf-8")) <= 32768
    assert "- Validation CLI exit code: 1" in summary
    assert CAPTURE_LIMIT_REASON in summary
    assert "## Findings" not in summary
    assert "## Affected claims" not in summary
    assert CAPTURE_LIMIT_REASON in result.stderr
    assert "TAIL_MARKER" not in summary

    malformed_script = (
        "import os\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    print('Assurance categories:', flush=True)\n"
        "    raise SystemExit(0)\n"
        "sys.stdout.write('{\"manifest\": \"x\", \"ok\": tr')\n"
        "sys.stdout.flush()\n"
        "raise SystemExit(int(os.environ.get('Q09_VALIDATE_EXIT', '0')))\n"
    )
    _write_entry(venv, python, script_text=malformed_script, script_name="q09_malformed_entry.py")
    for exit_code in (0, 1, 2):
        output_malformed = tmp_path / f"malformed-output-{exit_code}.txt"
        result_malformed = _run_launcher(
            python,
            _direct_env(
                workspace,
                runner_temp,
                home,
                output_malformed,
                path="fixtures/malformed",
                extra={"Q09_VALIDATE_EXIT": str(exit_code)},
            ),
            workspace,
        )
        assert result_malformed.returncode == 2
        assert _read_outputs(output_malformed) == {
            "exit-code": "2",
            "status": "error",
            "flagmark-version": EXPECTED_VERSION,
        }
        malformed_summary = _summary_frames(result_malformed.stdout)[0]
        assert f"- Validation CLI exit code: {exit_code}" in malformed_summary
        assert MALFORMED_JSON_REASON in malformed_summary
        assert (
            f"Validation exited {exit_code}, but the Action could not verify a complete and consistent result."
            in malformed_summary
        )
        assert "Validation could not check the evidence" not in malformed_summary
        assert "## Findings" not in malformed_summary
        assert "## Affected claims" not in malformed_summary
        assert MALFORMED_JSON_REASON in result_malformed.stderr
        if exit_code == 0:
            assert (
                "- Assurance diagnostic: completed (non-gating)" in malformed_summary
            )

    inconsistent = {
        "manifest": "/fake/runevidence.json",
        "ok": False,
        "exit_code": 1,
        "counts": {"error": 0, "warning": 0, "info": 0},
        "findings": [],
    }
    _write_json_entry(
        venv, python, inconsistent, exit_code=1, script_name="q09_inconsistent_entry.py"
    )
    output_inconsistent = tmp_path / "inconsistent-output.txt"
    result_inconsistent = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_inconsistent,
            path="fixtures/inconsistent",
        ),
        workspace,
    )
    assert result_inconsistent.returncode == 2
    assert _read_outputs(output_inconsistent)["status"] == "error"
    inconsistent_summary = _summary_frames(result_inconsistent.stdout)[0]
    assert "- Validation CLI exit code: 1" in inconsistent_summary
    assert CONSISTENCY_REASON in inconsistent_summary
    assert "## Findings" not in inconsistent_summary
    assert "## Affected claims" not in inconsistent_summary
    assert CONSISTENCY_REASON in result_inconsistent.stderr


@REQUIRES_HARNESS
def test_q09_broken_pipe_closed_stdout_during_summary(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-broken-venv", entry_kind="none")
    (workspace / "fixtures" / "clean-experiment").mkdir(parents=True)
    close_wrapper = tmp_path / "q09_close_stdout.py"
    close_wrapper.write_text(
        textwrap.dedent(
            """\
            import importlib.util
            import os
            import sys

            launcher_path = sys.argv[1]
            sys.dont_write_bytecode = True
            spec = importlib.util.spec_from_file_location("q09_launcher_close", launcher_path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["q09_launcher_close"] = module
            spec.loader.exec_module(module)
            fd = int(os.environ["Q09_CLOSE_FD"])
            mode = os.environ.get("Q09_CLOSE_MODE", "after-step-summary")
            if mode == "after-step-summary":
                real_append = module._append_step_summary

                def append_and_close(path, data, workspace_real):
                    result = real_append(path, data, workspace_real)
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    return result

                module._append_step_summary = append_and_close
            else:
                real_emit = module._emit_framed_bytes

                def emit_and_close(data):
                    if data.startswith(b"# FlagMark verification summary"):
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                    return real_emit(data)

                module._emit_framed_bytes = emit_and_close
            raise SystemExit(module.main())
            """
        ),
        encoding="utf-8",
    )

    def run_closed(
        label: str,
        document: dict | None,
        exit_code: int,
        *,
        raw_stdout: str | None = None,
        step_summary: bool,
    ) -> tuple[int, str, Path, Path | None]:
        if raw_stdout is None:
            assert document is not None
            _write_json_entry(
                venv,
                python,
                document,
                exit_code=exit_code,
                script_name=f"q09_close_{label}_entry.py",
            )
        else:
            _write_raw_entry(
                venv,
                python,
                raw_stdout,
                exit_code=exit_code,
                script_name=f"q09_close_{label}_entry.py",
            )
        output = tmp_path / f"close-output-{label}.txt"
        step_path = tmp_path / f"close-step-{label}.md"
        read_fd, write_fd = os.pipe()
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/clean-experiment",
            extra={
                "Q09_CLOSE_FD": str(read_fd),
                "Q09_CLOSE_MODE": "after-step-summary" if step_summary else "on-summary",
            },
        )
        if step_summary:
            step_path.write_text("", encoding="utf-8")
            env["GITHUB_STEP_SUMMARY"] = str(step_path)
        process = subprocess.Popen(
            [str(python), "-I", str(close_wrapper), str(LAUNCHER)],
            cwd=str(workspace),
            env=env,
            stdout=write_fd,
            stderr=subprocess.PIPE,
            text=True,
            pass_fds=(read_fd,),
        )
        os.close(write_fd)
        os.close(read_fd)
        try:
            _stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=10)
            raise AssertionError("launcher hung after closed stdout reader")
        return process.returncode, stderr, output, step_path if step_summary else None

    for label, document, exit_code in (
        ("clean", _clean_experiment_document(), 0),
        ("findings", _findings_experiment_document(), 1),
        ("error", _error_experiment_document(), 2),
    ):
        returncode, stderr, output, step_path = run_closed(
            label, document, exit_code, step_summary=True
        )
        assert returncode == 2, stderr
        assert "Traceback" not in stderr
        assert "Exception ignored" not in stderr
        assert "BrokenPipeError" not in stderr
        assert _read_outputs(output) == {
            "exit-code": "2",
            "status": "error",
            "flagmark-version": EXPECTED_VERSION,
        }
        assert step_path is not None
        step_text = step_path.read_text(encoding="utf-8")
        assert step_text.endswith(CORRECTION_LINE)
        assert step_text.endswith("\n" + CORRECTION_LINE)
        if label == "clean":
            assert step_text.startswith(GOLDEN["clean-experiment"])
        elif label == "findings":
            assert "- Action status: findings (exit code 1)" in step_text
        else:
            assert "- Action status: error (exit code 2)" in step_text

    returncode, stderr, output, _step = run_closed(
        "clean-no-step", _clean_experiment_document(), 0, step_summary=False
    )
    assert returncode == 2
    assert "Traceback" not in stderr
    assert "Exception ignored" not in stderr
    assert "BrokenPipeError" not in stderr
    assert _read_outputs(output)["status"] == "error"


def test_q09_docs_and_action_metadata_describe_summary_contract() -> None:
    action_text = ACTION.read_text(encoding="utf-8")
    metadata = json.loads(
        json.dumps(
            {
                "has_runs": "runs:" in action_text,
                "has_summary_description": "bounded Markdown summary" in action_text,
            }
        )
    )
    assert metadata["has_runs"] and metadata["has_summary_description"]
    docs = (ROOT / "docs" / "ci-verification.md").read_text(encoding="utf-8")
    normalized = " ".join(docs.split())
    for needle in (
        "docs/action-summary-rfc.md",
        "validate --json",
        "OK: 0 errors",
        "GITHUB_STEP_SUMMARY",
        "32768",
        "2097152",
        "1048576",
        "256",
        "\\x40",
        "www",
        "status` last",
        "last-value-wins",
        "mid-line",
        "hosted run",
        "plain",
        "Validation output was not complete JSON.",
        "Validation JSON was missing required fields, inconsistent, or had an unexpected format.",
        "Validation JSON exceeded the 2097152 byte capture limit.",
        "Could not write the Action step summary; exit code 2.",
        "Could not append the Action step summary correction; exit code 2.",
        "Could not write the Action output correction; exit code 2.",
        "Could not write GITHUB_OUTPUT; exit code 2.",
        "Could not append GITHUB_OUTPUT error overrides; exit code 2.",
        "GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2.",
        "Correction: Action output failed while writing the summary or outputs; final Action status is error (exit 2).",
        "named prefixes",
        "JSON Pointer",
        "no clean status",
        "safe token boundaries",
        "device spellings",
        "parent directory",
        "hosted consumer verification",
        "sanitized plain relative path text",
        "no Markdown link",
        "resolves relative Markdown hrefs against the run URL",
        "missing or non-clean",
        "fixed assurance failure reason takes precedence",
        "Could not write the Action step summary; exit code 2.",
    ):
        assert needle in normalized, f"docs/ci-verification.md is missing {needle!r}"
    for stale in (
        "hosted run check for relative links is still pending",
        "If the pending check shows broken relative links",
        "Relative links render only when",
    ):
        assert stale not in normalized, f"docs/ci-verification.md still says {stale!r}"
    launcher_text = LAUNCHER.read_text(encoding="utf-8")
    for needle in (
        "MAX_JSON_CAPTURE_BYTES",
        "MAX_SUMMARY_BYTES",
        "MAX_STEP_SUMMARY_FILE_BYTES",
        "STEP_SUMMARY_CORRECTION_RESERVE",
        "O_NOFOLLOW",
        "O_APPEND",
        "os.write(fd, payload)",
        "threading.Thread",
    ):
        assert needle in launcher_text
    for forbidden in (
        "urllib",
        "requests",
        "socket",
        "http.client",
        "pull_request_target",
        "gh pr comment",
        "git push",
    ):
        assert forbidden not in launcher_text
    assert "secrets." not in launcher_text.replace("secrets.token_hex(32)", "")
    assert "GITHUB_TOKEN" not in launcher_text


@REQUIRES_HARNESS
def test_q09_concurrent_tee_drains_large_stdout_and_stderr(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q09-tee-venv", entry_kind="none")
    (workspace / "fixtures" / "clean-experiment").mkdir(parents=True)
    normal_script = (
        "import json\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    print('Assurance categories:', flush=True)\n"
        "    raise SystemExit(0)\n"
        "sys.stderr.write('E' * 600000 + '\\nSTDERR_TAIL\\n')\n"
        "sys.stderr.flush()\n"
        "document = {\n"
        "    'manifest': '/fake/runevidence.json',\n"
        "    'ok': True,\n"
        "    'exit_code': 0,\n"
        "    'counts': {'error': 0, 'warning': 0, 'info': 0},\n"
        "    'findings': [],\n"
        "}\n"
        "print(json.dumps(document), flush=True)\n"
        "raise SystemExit(0)\n"
    )
    _write_entry(venv, python, script_text=normal_script, script_name="q09_tee_normal.py")
    output = tmp_path / "tee-normal-output.txt"
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="fixtures/clean-experiment",
        ),
        workspace,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "STDERR_TAIL" in result.stdout
    assert _read_outputs(output)["status"] == "clean"
    _assert_canonical_summary(result.stdout, "clean-experiment")

    broken_venv, broken_python, _ = _make_action_venv(
        tmp_path, "q09-tee-broken-venv", entry_kind="none"
    )
    done = tmp_path / "tee-child-done.txt"
    broken_script = (
        "import sys\n"
        "import time\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "sys.stdout.write('VALIDATION_START\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(0.3)\n"
        "sys.stdout.write('S' * 700000 + '\\n')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('E' * 700000 + '\\n')\n"
        "sys.stderr.flush()\n"
        f"open({str(done)!r}, 'w', encoding='utf-8').write('done')\n"
        "raise SystemExit(0)\n"
    )
    _write_entry(
        broken_venv,
        broken_python,
        script_text=broken_script,
        script_name="q09_tee_broken.py",
    )
    output_broken = tmp_path / "tee-broken-output.txt"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output_broken,
        path="fixtures/clean-experiment",
    )
    process = subprocess.Popen(
        [str(broken_python), "-I", str(LAUNCHER)],
        cwd=str(workspace),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        start_new_session=True,
    )
    try:
        saw_start = False
        deadline_lines = 0
        while deadline_lines < 80:
            line = process.stdout.readline()
            deadline_lines += 1
            if not line:
                break
            if "VALIDATION_START" in line:
                saw_start = True
                break
        assert saw_start, "child validation output did not stream"
        process.stdout.close()
        returncode = process.wait(timeout=30)
        child_stderr = process.stderr.read()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
    assert returncode == 2
    assert done.exists()
    assert "Traceback" not in child_stderr
    assert "Exception ignored" not in child_stderr
    assert "BrokenPipeError" not in child_stderr
    assert _read_outputs(output_broken)["status"] == "error"
