"""Contract and controlled-harness tests for the composite FlagMark Action.

The shipped Action is a composite Action under ``.github/actions`` with a fixed
Python launcher. It is not referenced by the repository workflows, so it does
not run automatically in this repository. These nodes pin its metadata shape,
the fixed documentation contract, launcher input and process isolation, exit
mapping, outputs, metadata logging, stop-commands framing, source-revision
checks and shadowing resistance.

The runtime harness runs on Linux POSIX with bash and ``git``; macOS is
excluded from the runtime harness because the launcher intentionally rejects
darwin, while the patched-darwin fail-closed test still runs on POSIX hosts.
Metadata, static documents and parser checks run wherever PyYAML is
available. The local harness does not use ``act`` and does not perform a
hosted Windows run.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

yaml = pytest.importorskip(
    "yaml",
    reason=(
        "PyYAML comes from the adapter packages that the CI test job installs "
        "before pytest; a local install of the dev extra alone does not "
        "provide it"
    ),
    exc_type=ImportError,
)

ROOT = Path(__file__).resolve().parents[1]
ACTION_DIR = ROOT / ".github" / "actions" / "flagmark-verify"
ACTION = ACTION_DIR / "action.yml"
LAUNCHER = ACTION_DIR / "launcher.py"
DOCS = ROOT / "docs" / "ci-verification.md"
README = ROOT / "README.md"
PUBLIC_TEXT = ROOT / "scripts" / "check_public_text.py"

EXPECTED_VERSION = "0.2.0a2"
EXPECTED_REPO_URL = "https://github.com/shihaab453/flagmark.git"
INPUT_ENV = {
    "FLAGMARK_INPUT_SCOPE": "${{ inputs.scope }}",
    "FLAGMARK_INPUT_PATH": "${{ inputs.path }}",
    "FLAGMARK_INPUT_STRICT": "${{ inputs.strict }}",
    "FLAGMARK_INPUT_VERSION": "${{ inputs.version }}",
    "FLAGMARK_INPUT_SOURCE_REVISION": "${{ inputs['source-revision'] }}",
}
FIXED_RUN = (
    "set +x\n"
    'exec python -I "$GITHUB_ACTION_PATH/launcher.py"\n'
)
FORBIDDEN_LAUNCHER_TEXT = (
    "shell=True",
    "eval(",
    "exec(",
    "os.system(",
    "python -m flagmark",
    '"-m", "flagmark',
    '"-m", "runevidence',
    "GITHUB_TOKEN",
    "INPUT_TOKEN",
    "print(os.environ",
    "continue-on-error",
    "GITHUB_ACTION_PATH",
)

CANARY_MARKER = "fixture-executed"
DYLD_TEST_VARIABLE = (
    "DYLD_FLAGMARK_TEST" if sys.platform == "darwin" else "DYLD_INSERT_LIBRARIES"
)
HAS_POSIX_BASH = (
    os.name == "posix"
    and sys.platform != "darwin"
    and shutil.which("bash") is not None
    and shutil.which("git") is not None
)
REQUIRES_HARNESS = pytest.mark.skipif(
    not HAS_POSIX_BASH,
    reason=(
        "the local Action harness executes POSIX bash and git on Linux; "
        "darwin is not supported by the launcher"
    ),
)
REQUIRES_POSIX = pytest.mark.skipif(
    os.name != "posix",
    reason="the patched-runtime check uses POSIX venv and bash-shell fixtures",
)


def _action_text() -> str:
    return ACTION.read_text(encoding="utf-8")


def _action_metadata() -> dict:
    data = yaml.safe_load(_action_text())
    assert isinstance(data, dict)
    return data


def _action_problems(data: object, text: str) -> list[str]:
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["action metadata is not a mapping"]
    allowed_top = {"name", "description", "inputs", "outputs", "runs"}
    extra_top = set(data) - allowed_top
    if extra_top:
        problems.append(f"unexpected top-level keys: {sorted(extra_top)}")
    if not isinstance(data.get("name"), str) or not data.get("name"):
        problems.append("action name is missing")
    if not isinstance(data.get("description"), str) or not data.get("description"):
        problems.append("action description is missing")

    inputs = data.get("inputs")
    expected_inputs = {"scope", "path", "strict", "version", "source-revision"}
    if not isinstance(inputs, dict):
        problems.append("inputs is not a mapping")
    else:
        if set(inputs) != expected_inputs:
            problems.append(f"inputs are not the reviewed set: {sorted(inputs)}")
        for name in ("scope", "path"):
            spec = inputs.get(name)
            if not isinstance(spec, dict):
                problems.append(f"input {name!r} is not a mapping")
                continue
            if spec.get("required") is not True:
                problems.append(f"input {name!r} is not required")
            if "default" in spec:
                problems.append(f"input {name!r} must not have a default")
        strict = inputs.get("strict")
        if not isinstance(strict, dict):
            problems.append("input 'strict' is not a mapping")
        else:
            if strict.get("required") is not False:
                problems.append("input 'strict' is not optional")
            if strict.get("default") != "true":
                problems.append("input 'strict' default is not 'true'")
        for name in ("version", "source-revision"):
            spec = inputs.get(name)
            if not isinstance(spec, dict):
                problems.append(f"input {name!r} is not a mapping")
                continue
            if spec.get("required") is not False:
                problems.append(f"input {name!r} is not optional")
            if "default" in spec:
                problems.append(f"input {name!r} must not have a mutable default")

    outputs = data.get("outputs")
    expected_outputs = {"exit-code", "status", "flagmark-version"}
    if not isinstance(outputs, dict):
        problems.append("outputs is not a mapping")
    else:
        if set(outputs) != expected_outputs:
            problems.append(f"outputs are not the reviewed set: {sorted(outputs)}")
        for name in expected_outputs:
            spec = outputs.get(name)
            if not isinstance(spec, dict):
                problems.append(f"output {name!r} is not a mapping")
                continue
            if spec.get("value") != f"${{{{ steps.verify.outputs.{name} }}}}":
                problems.append(f"output {name!r} value is not bound to the verify step")

    runs = data.get("runs")
    if not isinstance(runs, dict):
        problems.append("runs is not a mapping")
        return problems
    if set(runs) != {"using", "steps"}:
        problems.append(f"unexpected runs keys: {sorted(runs)}")
    if runs.get("using") != "composite":
        problems.append(f"runs.using is not composite: {runs.get('using')!r}")
    steps = runs.get("steps")
    if not isinstance(steps, list) or len(steps) != 1:
        problems.append("composite action must carry exactly one launcher step")
        steps = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            problems.append(f"step {index} is not a mapping")
            continue
        if set(step) != {"name", "id", "shell", "env", "run"}:
            problems.append(f"step {index} keys are not the reviewed set: {sorted(step)}")
        if step.get("id") != "verify":
            problems.append("launcher step id is not verify")
        if step.get("shell") != "bash":
            problems.append("launcher step does not set shell: bash")
        if step.get("env") != INPUT_ENV:
            problems.append(f"launcher step env is not the input mapping: {step.get('env')!r}")
        run = step.get("run")
        if not isinstance(run, str):
            problems.append("launcher step run is not a string")
        else:
            if run != FIXED_RUN:
                problems.append(f"launcher step run is not the fixed invocation: {run!r}")
            if "${{" in run or "github." in run or "GITHUB_WORKSPACE" in run:
                problems.append("launcher step run interpolates a value or checkout path")
            if "set +x" not in run or 'python -I "$GITHUB_ACTION_PATH/launcher.py"' not in run:
                problems.append("launcher step run lacks set +x or the fixed isolated invocation")

    forbidden = (
        "uses:",
        "@main",
        "@latest",
        "${{ secrets.",
        "github.token",
        "continue-on-error",
        "pull_request_target",
        "python -m flagmark",
        "python -m runevidence",
        "eval(",
        "shell: pwsh",
        "shell: powershell",
        "shell: cmd",
    )
    for needle in forbidden:
        if needle in text:
            problems.append(f"action metadata contains forbidden text: {needle!r}")
    if "secrets." in text.replace("${{ secrets.", ""):
        problems.append("action metadata mentions secrets outside a forbidden expression")
    return problems


def _snapshot(root: Path) -> dict[str, tuple]:
    snapshot: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            snapshot[relative] = ("link", os.readlink(path))
        elif path.is_dir():
            snapshot[relative] = ("dir",)
        elif path.is_file():
            snapshot[relative] = (
                "file",
                hashlib.sha256(path.read_bytes()).hexdigest(),
                stat.S_IMODE(path.stat().st_mode),
            )
    return snapshot


def _installed_flagmark_or_skip() -> str:
    try:
        version = importlib.metadata.version("flagmark")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("flagmark is not installed in the test interpreter")
    if version != EXPECTED_VERSION:
        pytest.skip(f"the Action tests expect {EXPECTED_VERSION} but the interpreter has {version}")
    return version


def _make_venv(tmp_path: Path, name: str) -> tuple[Path, Path]:
    venv = tmp_path / name
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(venv)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    python = venv / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    if not python.exists():
        pytest.skip("the local venv layout is not the expected POSIX layout")
    return venv, python


def _venv_sysconfig(python: Path, key: str) -> Path:
    result = subprocess.run(
        [str(python), "-c", f"import sysconfig; print(sysconfig.get_path({key!r}))"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return Path(result.stdout.strip())


FAKE_PIP_MAIN = """\
import json
import os
import sys

payload = {
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "env": dict(os.environ),
    "isolated": sys.flags.isolated,
    "ignore_environment": sys.flags.ignore_environment,
    "executable": sys.executable,
    "last_arg": sys.argv[-1] if len(sys.argv) > 1 else "",
    "last_arg_is_dir": bool(len(sys.argv) > 1 and os.path.isdir(sys.argv[-1])),
}
if payload["last_arg_is_dir"]:
    try:
        payload["last_arg_files"] = sorted(os.listdir(payload["last_arg"]))
    except OSError:
        payload["last_arg_files"] = []
capture_path = os.environ.get("FLAGMARK_TEST_PIP_CAPTURE") or os.environ.get("CAPTURE_PATH")
if capture_path:
    with open(capture_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
extra = os.environ.get("FAKE_PIP_OUTPUT")
if extra:
    print(extra, flush=True)
stderr_extra = os.environ.get("FAKE_PIP_STDERR")
if stderr_extra:
    print(stderr_extra, file=sys.stderr, flush=True)
raise SystemExit(int(os.environ.get("FAKE_PIP_EXIT", "0")))
"""

FAKE_ENTRY_MAIN = """\
import json
import os
import signal
import sys

args = sys.argv[1:]
if args == ["--version"]:
    print(os.environ.get("FAKE_VERSION_OUTPUT", "flagmark " + os.environ.get("FAKE_INSTALLED_VERSION", "0.2.0a2")), flush=True)
    raise SystemExit(int(os.environ.get("FAKE_VERSION_EXIT", "0")))
payload = {
    "argv": args,
    "cwd": os.getcwd(),
    "env": dict(os.environ),
}
capture_path = os.environ.get("CAPTURE_PATH")
if capture_path:
    with open(capture_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\\n")
print("::error::forged-command", file=sys.stderr, flush=True)
print("::stop-commands::not-the-token", file=sys.stderr, flush=True)
stderr_extra = os.environ.get("FAKE_ENTRY_STDERR")
if stderr_extra:
    print(stderr_extra, file=sys.stderr, flush=True)
is_assurance = len(args) >= 2 and args[1] == "assurance"
is_validation = len(args) >= 2 and args[1] == "validate" and args[0] in {"experiment", "workspace"}
exit_var = "FAKE_ASSURANCE_EXIT" if is_assurance else "FAKE_VALIDATE_EXIT"
signal_var = "FAKE_ASSURANCE_SIGNAL" if is_assurance else "FAKE_VALIDATE_SIGNAL"
if os.environ.get(signal_var):
    os.kill(os.getpid(), signal.SIGTERM)
exit_code = int(os.environ.get(exit_var, "0"))
if is_assurance:
    print("Assurance categories:", flush=True)
    print("  declared unverified provenance pins: 1", flush=True)
elif is_validation:
    if args[0] == "experiment":
        findings = []
        counts = {"error": 0, "warning": 0, "info": 0}
        if exit_code == 1:
            counts = {"error": 1, "warning": 0, "info": 0}
            findings = [{
                "code": "claim-at-risk",
                "severity": "error",
                "message": "Claim 'claim-demo' rests on changed evidence",
                "subject": "claim-demo",
                "path": None,
                "hint": "Claim: 'Demo claim.'",
            }]
        elif exit_code == 2:
            counts = {"error": 1, "warning": 0, "info": 0}
            findings = [{
                "code": "manifest-not-found",
                "severity": "error",
                "message": "No manifest at fixture",
                "subject": None,
                "path": None,
                "hint": None,
            }]
        document = {
            "manifest": "/fake/runevidence.json",
            "ok": exit_code == 0,
            "exit_code": exit_code,
            "counts": counts,
            "findings": findings,
        }
    else:
        document = {
            "format": "rungraph-validate",
            "version": "0.1",
            "check_policy": {"directory_artifacts": False},
            "baseline": None,
            "members": [],
            "claims": [],
            "impact": [],
            "exit_code": exit_code,
        }
    print(json.dumps(document), flush=True)
raise SystemExit(exit_code)
"""


def _write_entry(
    venv: Path,
    python: Path,
    *,
    script_text: str,
    script_name: str = "entry_main.py",
) -> Path:
    script = venv / script_name
    script.write_text(script_text, encoding="utf-8")
    scripts = _venv_sysconfig(python, "scripts")
    scripts.mkdir(parents=True, exist_ok=True)
    name = "flagmark.exe" if os.name == "nt" else "flagmark"
    entry = scripts / name
    entry.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(str(python))} {shlex.quote(str(script))} \"$@\"\n",
        encoding="utf-8",
    )
    entry.chmod(0o755)
    return entry


def _make_action_venv(
    tmp_path: Path,
    name: str,
    *,
    with_flagmark: bool = True,
    entry_kind: str = "real",
    fake_pip_exit: int = 0,
) -> tuple[Path, Path, Path | None]:
    _installed_flagmark_or_skip()
    venv, python = _make_venv(tmp_path, name)
    site = _venv_sysconfig(python, "purelib")
    if with_flagmark:
        current = importlib.metadata.distribution("flagmark").locate_file("")
        (site / "flagmark_test_path.pth").write_text(f"{current}\n", encoding="utf-8")
    pip_pkg = site / "pip"
    pip_pkg.mkdir(parents=True, exist_ok=True)
    (pip_pkg / "__init__.py").write_text("", encoding="utf-8")
    (pip_pkg / "__main__.py").write_text(FAKE_PIP_MAIN, encoding="utf-8")
    entry: Path | None = None
    if entry_kind == "real":
        entry = _write_entry(
            venv,
            python,
            script_text=(
                "import sys\n"
                "from runevidence.flagmark_cli import main\n"
                "if __name__ == '__main__':\n"
                "    raise SystemExit(main())\n"
            ),
            script_name="real_entry_main.py",
        )
    elif entry_kind == "fake":
        entry = _write_entry(
            venv,
            python,
            script_text=FAKE_ENTRY_MAIN,
            script_name="fake_entry_main.py",
        )
    elif entry_kind != "none":
        raise AssertionError(f"unknown entry kind {entry_kind!r}")
    return venv, python, entry


def _runtime_env(
    workspace: Path,
    runner_temp: Path,
    home: Path,
    output: Path,
    *,
    path_entries: list[Path] | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    path = os.environ.get("PATH", "")
    if path_entries:
        path = os.pathsep.join([*(str(item) for item in path_entries), path])
    env = {
        "PATH": path,
        "HOME": str(home),
        "TMPDIR": str(runner_temp),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GITHUB_WORKSPACE": str(workspace),
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_OUTPUT": str(output),
    }
    if extra:
        env.update(extra)
    return env


def _direct_env(
    workspace: Path,
    runner_temp: Path,
    home: Path,
    output: Path,
    *,
    scope: str = "experiment",
    path: str = "examples/generic-experiment",
    strict: str = "true",
    version: str = EXPECTED_VERSION,
    revision: str = "",
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = _runtime_env(workspace, runner_temp, home, output, extra=extra)
    env.update(
        {
            "FLAGMARK_INPUT_SCOPE": scope,
            "FLAGMARK_INPUT_PATH": path,
            "FLAGMARK_INPUT_STRICT": strict,
            "FLAGMARK_INPUT_VERSION": version,
            "FLAGMARK_INPUT_SOURCE_REVISION": revision,
        }
    )
    return env


def _run_launcher(
    python: Path,
    env: dict[str, str],
    workspace: Path,
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(python), "-I", str(LAUNCHER)],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _run_launcher_recorded(
    python: Path,
    env: dict[str, str],
    workspace: Path,
    events_path: Path,
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    wrapper = events_path.with_suffix(".recorder.py")
    wrapper.write_text(
        textwrap.dedent(
            """\
            import importlib.util
            import json
            import os
            import shutil
            import subprocess
            import sys

            launcher_path, events_path = sys.argv[1], sys.argv[2]
            real_run = subprocess.run
            real_rmtree = shutil.rmtree
            events = []

            def recording_run(*args, **kwargs):
                argv = args[0] if args else kwargs.get("argv")
                argv_list = (
                    [str(part) for part in argv]
                    if argv is not None and not isinstance(argv, str)
                    else ([argv] if argv is not None else [])
                )
                events.append(
                    {
                        "kind": "child",
                        "argv0": argv_list[0] if argv_list else "",
                        "argv": argv_list,
                        "launcher_cwd": os.getcwd(),
                        "child_cwd": kwargs.get("cwd"),
                        "capture": bool(kwargs.get("capture_output", False)),
                        "stderr_is_stdout": kwargs.get("stderr") == subprocess.STDOUT,
                    }
                )
                return real_run(*args, **kwargs)

            def recording_rmtree(path, *args, **kwargs):
                events.append(
                    {
                        "kind": "rmtree",
                        "target": os.fspath(path),
                        "launcher_cwd": os.getcwd(),
                    }
                )
                return real_rmtree(path, *args, **kwargs)

            sys.dont_write_bytecode = True
            spec = importlib.util.spec_from_file_location("flagmark_launcher", launcher_path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["flagmark_launcher"] = module
            spec.loader.exec_module(module)
            module.subprocess.run = recording_run
            module.shutil.rmtree = recording_rmtree
            code = 2
            try:
                code = module.main()
            except SystemExit as error:
                code = error.code if isinstance(error.code, int) else 2
            finally:
                events.append({"kind": "final", "launcher_cwd": os.getcwd()})
                with open(events_path, "w", encoding="utf-8") as handle:
                    json.dump(events, handle)
            raise SystemExit(code)
            """
        ),
        encoding="utf-8",
    )
    return subprocess.run(
        [str(python), "-I", str(wrapper), str(LAUNCHER), str(events_path)],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _action_input_values(metadata: dict, inputs: dict[str, str]) -> dict[str, str]:
    values: dict[str, str] = {}
    specs = metadata["inputs"]
    for name, spec in specs.items():
        if name in inputs:
            values[name] = inputs[name]
        elif isinstance(spec, dict) and "default" in spec:
            values[name] = spec["default"]
        else:
            values[name] = ""
    return values


def _resolve_action_expression(value: str, values: dict[str, str]) -> str:
    dot = re.fullmatch(r"\$\{\{\s*inputs\.([A-Za-z0-9_-]+)\s*\}\}", value)
    if dot:
        return values[dot.group(1)]
    bracket = re.fullmatch(r"\$\{\{\s*inputs\['([A-Za-z0-9_-]+)'\]\s*\}\}", value)
    if bracket:
        return values[bracket.group(1)]
    raise AssertionError(f"unexpected action expression: {value!r}")


def _run_action_step(
    python: Path,
    workspace: Path,
    runner_temp: Path,
    home: Path,
    output: Path,
    *,
    inputs: dict[str, str],
    path_entries: list[Path] | None = None,
    extra: dict[str, str] | None = None,
    bash_args: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    metadata = _action_metadata()
    values = _action_input_values(metadata, inputs)
    env = _runtime_env(
        workspace,
        runner_temp,
        home,
        output,
        path_entries=[python.parent, *(path_entries or [])],
        extra=extra,
    )
    env["GITHUB_ACTION_PATH"] = str(ACTION_DIR)
    for key, raw in metadata["runs"]["steps"][0]["env"].items():
        env[key] = _resolve_action_expression(raw, values)
    step = metadata["runs"]["steps"][0]
    return subprocess.run(
        ["bash", *(bash_args or []), "-c", step["run"]],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _read_outputs(path: Path, *, allowed_extra: set[str] | None = None) -> dict[str, str]:
    assert path.is_file(), "GITHUB_OUTPUT was not written"
    extra = allowed_extra or set()
    outputs: dict[str, str] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        key, separator, value = line.partition("=")
        assert separator == "=", f"malformed GITHUB_OUTPUT line: {line!r}"
        if key in extra:
            continue
        assert key in {"exit-code", "status", "flagmark-version"}, f"unexpected key {key!r}"
        assert key not in outputs, f"duplicate output key {key!r}"
        outputs[key] = value
    assert set(outputs) == {"exit-code", "status", "flagmark-version"}
    return outputs


def _marker_lines(stdout: str) -> tuple[list[str], list[str]]:
    openings = re.findall(r"^::stop-commands::([0-9a-f]{64})$", stdout, re.M)
    closings = re.findall(r"^::([0-9a-f]{64})::$", stdout, re.M)
    return openings, closings


def _metadata_lines(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.startswith("FlagMark Action:")]


def _copy_examples(workspace: Path) -> None:
    (workspace / "examples").mkdir(parents=True)
    for example in ("generic-experiment", "workspace-study"):
        shutil.copytree(ROOT / "examples" / example, workspace / "examples" / example)


def _install_shadowing_checkout(workspace: Path, tmp_path: Path) -> Path:
    canary = tmp_path / "canary-executed.txt"
    canary_code = (
        f"open({str(canary)!r}, 'a', encoding='utf-8').write({CANARY_MARKER!r})\n"
    )
    for relative in (
        "pip.py",
        "pip/__init__.py",
        "pip/__main__.py",
        "flagmark/__init__.py",
        "flagmark/__main__.py",
        "runevidence/__init__.py",
        "runevidence/__main__.py",
        "sitecustomize.py",
        "flagmark-shim.py",
    ):
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(canary_code, encoding="utf-8")
    shim = workspace / "shim" / "flagmark"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(
        f"#!/bin/sh\nprintf '%s' {CANARY_MARKER!r} > {str(canary)!r}\nexit 0\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir(exist_ok=True)
    for name in ("flagmark", "pip", "pip3", "python", "python3"):
        fake = fakebin / name
        fake.write_text(
            f"#!/bin/sh\nprintf '%s' {CANARY_MARKER!r} > {str(canary)!r}\nexit 0\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
    return canary


def _fakebin(tmp_path: Path, names: tuple[str, ...] = ("flagmark", "pip", "pip3")) -> Path:
    fakebin = tmp_path / "fakebin-shims"
    fakebin.mkdir(exist_ok=True)
    canary = tmp_path / "canary-executed.txt"
    for name in names:
        fake = fakebin / name
        fake.write_text(
            f"#!/bin/sh\nprintf '%s' {CANARY_MARKER!r} > {str(canary)!r}\nexit 0\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
    return fakebin


def _canary_path(tmp_path: Path) -> Path:
    return tmp_path / "canary-executed.txt"


def _make_local_git_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "source-repo"
    repo.mkdir()
    (repo / "marker.txt").write_text("flagmark-test-source\n", encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    for command in (
        ["git", "-C", str(repo), "init", "-q"],
        ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
        ["git", "-C", str(repo), "config", "user.name", "Test"],
        ["git", "-C", str(repo), "add", "marker.txt"],
        ["git", "-C", str(repo), "commit", "-q", "-m", "fixture"],
    ):
        subprocess.run(command, check=True, capture_output=True, text=True, env=env, timeout=60)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    ).stdout.strip()
    return repo, sha


def _git_redirect_env(tmp_path: Path, repo: Path) -> dict[str, str]:
    config = tmp_path / "gitconfig"
    config.write_text(
        f'[url "{repo.resolve().as_uri()}"]\n'
        f"\tinsteadOf = {EXPECTED_REPO_URL}\n",
        encoding="utf-8",
    )
    return {
        "GIT_CONFIG_GLOBAL": str(config),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }


@pytest.fixture
def runner_env(tmp_path: Path):
    workspace = tmp_path / "workspace"
    _copy_examples(workspace)
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    return workspace, runner_temp, home


# ---------------------------------------------------------------------------
# Metadata, static and documentation contract
# ---------------------------------------------------------------------------


def test_action_metadata_contract_passes() -> None:
    data = _action_metadata()
    problems = _action_problems(data, _action_text())
    assert not problems, "action metadata problems:\n" + "\n".join(problems)
    assert ACTION.is_file()
    assert LAUNCHER.is_file() and not LAUNCHER.is_symlink()
    assert sorted(path.name for path in ACTION_DIR.iterdir()) == ["action.yml", "launcher.py"]


def test_action_is_not_automatic_and_workflows_are_unchanged() -> None:
    assert ACTION.parent == ROOT / ".github" / "actions" / "flagmark-verify"
    assert ACTION.relative_to(ROOT) == Path(".github/actions/flagmark-verify/action.yml")
    workflows = sorted(path.name for path in (ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows == ["ci.yml", "release.yml"]
    for name in workflows:
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert "flagmark-verify" not in text
        assert ".github/actions" not in text


def _mutate_action(mutate) -> list[str]:
    data = copy.deepcopy(_action_metadata())
    text = _action_text()
    mutate(data, text)
    return _action_problems(data, text)


@pytest.mark.parametrize(
    "name,mutate",
    [
        ("node-runtime", lambda d, t: d["runs"].__setitem__("using", "node20")),
        ("third-party-uses", lambda d, t: d["runs"]["steps"].__setitem__(0, {**d["runs"]["steps"][0], "uses": "actions/checkout@v7"})),
        ("extra-input", lambda d, t: d["inputs"].__setitem__("args", {"description": "x", "required": False})),
        ("arbitrary-python", lambda d, t: d["inputs"].__setitem__("python", {"description": "x", "required": False})),
        ("scope-default", lambda d, t: d["inputs"]["scope"].__setitem__("default", "experiment")),
        ("scope-optional", lambda d, t: d["inputs"]["scope"].__setitem__("required", False)),
        ("path-default", lambda d, t: d["inputs"]["path"].__setitem__("default", "examples")),
        ("strict-default-false", lambda d, t: d["inputs"]["strict"].__setitem__("default", "false")),
        ("strict-missing-default", lambda d, t: d["inputs"]["strict"].pop("default")),
        ("strict-required", lambda d, t: d["inputs"]["strict"].__setitem__("required", True)),
        ("version-default", lambda d, t: d["inputs"]["version"].__setitem__("default", EXPECTED_VERSION)),
        ("source-revision-default", lambda d, t: d["inputs"]["source-revision"].__setitem__("default", "main")),
        ("version-required", lambda d, t: d["inputs"]["version"].__setitem__("required", True)),
        ("missing-output", lambda d, t: d["outputs"].pop("status")),
        ("extra-output", lambda d, t: d["outputs"].__setitem__("summary", {"description": "x", "value": "y"})),
        ("wrong-output-binding", lambda d, t: d["outputs"]["exit-code"].__setitem__("value", "${{ steps.other.outputs.exit-code }}")),
        ("step-shell", lambda d, t: d["runs"]["steps"][0].__setitem__("shell", "sh")),
        ("step-run-interpolation", lambda d, t: d["runs"]["steps"][0].__setitem__("run", d["runs"]["steps"][0]["run"].replace('"$GITHUB_ACTION_PATH/launcher.py"', '"${{ inputs.path }}"'))),
        ("step-run-missing-setx", lambda d, t: d["runs"]["steps"][0].__setitem__("run", 'exec python -I "$GITHUB_ACTION_PATH/launcher.py"\n')),
        ("step-run-missing-I", lambda d, t: d["runs"]["steps"][0].__setitem__("run", 'set +x\nexec python "$GITHUB_ACTION_PATH/launcher.py"\n')),
        ("step-run-checkout-path", lambda d, t: d["runs"]["steps"][0].__setitem__("run", 'set +x\nexec python -I "./.github/actions/flagmark-verify/launcher.py"\n')),
        ("step-env-extra", lambda d, t: d["runs"]["steps"][0]["env"].__setitem__("TOKEN", "${{ secrets.GITHUB_TOKEN }}")),
        ("step-env-missing", lambda d, t: d["runs"]["steps"][0]["env"].pop("FLAGMARK_INPUT_PATH")),
        ("step-env-expression", lambda d, t: d["runs"]["steps"][0]["env"].__setitem__("FLAGMARK_INPUT_PATH", "${{ github.workspace }}/${{ inputs.path }}")),
        ("continue-on-error", lambda d, t: d["runs"]["steps"][0].__setitem__("continue-on-error", True)),
        ("step-extra-step", lambda d, t: d["runs"]["steps"].append({"name": "extra", "run": "echo hi"})),
        ("second-verify-id", lambda d, t: d["runs"]["steps"][0].__setitem__("id", "other")),
        ("extra-top-level", lambda d, t: d.__setitem__("permissions", {"contents": "read"})),
    ],
)
def test_action_metadata_rejects_reviewed_mutations(name: str, mutate) -> None:
    problems = _mutate_action(mutate)
    assert problems, f"mutation {name!r} was accepted by the metadata contract"


def test_launcher_source_carries_the_security_contract() -> None:
    text = LAUNCHER.read_text(encoding="utf-8")
    assert EXPECTED_REPO_URL in text
    for needle in (
        "VERSION_RE",
        "REVISION_RE",
        "sys.executable",
        '"--isolated"',
        '"install"',
        '"--disable-pip-version-check"',
        '"--no-input"',
        '"--only-binary=:all:"',
        'f"flagmark=={version}"',
        "PIP_",
        "PYTHON",
        "BASH_ENV",
        "ENV",
        "LD_",
        "DYLD_",
        "sysconfig.get_path(\"scripts\")",
        '"flagmark.exe" if os.name == "nt" else "flagmark"',
        "stat.S_ISLNK",
        "stat.S_ISREG",
        "secrets.token_hex(32)",
        "::stop-commands::{token}",
        "::{token}::",
        "GITHUB_OUTPUT",
        "subprocess.run",
        "os.chdir",
        "_path_without_workspace",
        "_enter_clean_cwd",
        "_leave_work_root",
        "GIT_ENV_DROP",
        "GIT_SSH_COMMAND",
        "GIT_PROXY_COMMAND",
        "_resolve_git",
        "shutil.which(\"git\", path=",
        "stderr=subprocess.STDOUT",
    ):
        assert needle in text, f"launcher is missing {needle!r}"
    for needle in FORBIDDEN_LAUNCHER_TEXT:
        assert needle not in text, f"launcher contains forbidden text: {needle!r}"
    assert text.count("shutil.which") == 1
    assert "secrets." not in text.replace("secrets.token_hex(32)", "")
    assert text.count("shell=") == 0
    assert text.count("GITHUB_ENV") == 1
    assert text.count("GITHUB_PATH") == 1
    assert "GITHUB_ENV\\\")" not in text
    assert 'open(os.environ.get("GITHUB_ENV"' not in text
    assert 'open(os.environ.get("GITHUB_PATH"' not in text
    assert "flagmark=={version}" in text and "==<" not in text


def test_docs_describe_the_action_contract_and_limitations() -> None:
    text = DOCS.read_text(encoding="utf-8")
    normalized = " ".join(text.split())
    required = (
        ".github/actions/flagmark-verify/",
        "shihaab453/flagmark/.github/actions/flagmark-verify@<40-hex-commit-sha>",
        "source-revision",
        "exit-code",
        "status",
        "flagmark-version",
        "composite Action",
        "no third-party `uses:` steps",
        "no nested action dependency",
        "before any install network call",
        "--only-binary=:all:",
        "unpinned build-backend",
        "dedicated verification job",
        "GITHUB_ENV",
        "GITHUB_PATH",
        "`PIP_*`",
        "stop-commands",
        "set +x",
        "status: error",
        "non-gating",
        "workspace-level assurance diagnostic",
        "Windows Action execution as unverified",
        "macOS is not promised",
        "not a policy gate",
        "does not write to the repository",
        "scientific validity",
        "declared-only provenance pins",
        "full workspace provenance visibility",
        "docs/action-summary-rfc.md",
        "validate --json",
        "GITHUB_STEP_SUMMARY",
        "bounded summary",
        "2097152",
        "32768",
        "1048576",
        "256",
        "\\x40",
        "www",
        "last-value-wins",
        "mid-line",
        "hosted run",
        "hosted consumer verification",
        "sanitized plain relative path text",
        "no Markdown link",
        "Could not write the Action step summary; exit code 2.",
        "Validation output was not complete JSON.",
    )
    for needle in required:
        assert needle in normalized, f"docs/ci-verification.md is missing {needle!r}"
    for forbidden in (
        "flagmark-verify@main",
        "flagmark-verify@latest",
        "flagmark-verify@v1",
        "flagmark-verify@v2",
    ):
        assert forbidden not in text
    action_refs = re.findall(r"flagmark-verify@([^\s`]+)", text)
    assert action_refs, "docs carry no composite Action usage reference"
    for ref in action_refs:
        assert ref == "<40-hex-commit-sha>" or re.fullmatch(r"[0-9a-f]{40}", ref), (
            f"Action usage reference is not an immutable 40-hex commit: {ref!r}"
        )
    assert "documentation" in README.read_text(encoding="utf-8").lower()
    assert "Running FlagMark in GitHub Actions CI (recipe and composite Action)" in README.read_text(
        encoding="utf-8"
    )


def test_new_action_files_and_docs_pass_the_public_text_checker() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(PUBLIC_TEXT),
            str(ACTION),
            str(LAUNCHER),
            str(DOCS),
            str(README),
            str(Path(__file__)),
            str(Path(__file__).with_name("test_action_summary.py")),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Input validation and runtime refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "scope",
    [
        "",
        "Experiment",
        "WORKSPACE",
        "unknown",
        "experiment ",
        " workspace",
        "experiment\n",
        "experiment\x1b[31m",
        "\u0435xperiment",
        "experiment/workspace",
        "all",
    ],
)
@REQUIRES_HARNESS
def test_invalid_scope_is_refused_before_install(
    runner_env, tmp_path: Path, scope: str
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "scope-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        scope=scope,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "scope must be exactly experiment or workspace" in result.stderr
    assert not capture.exists()
    assert "::stop-commands::" in result.stdout
    assert "# FlagMark verification summary" in result.stdout
    outputs = _read_outputs(output)
    assert outputs == {"exit-code": "2", "status": "error", "flagmark-version": ""}


@pytest.mark.parametrize(
    "strict",
    [
        "",
        "True",
        "FALSE",
        "TRUE",
        "false ",
        "0",
        "1",
        "yes",
        "true\n",
        "\ttrue",
        "False",
        "2",
        "on",
        "off",
    ],
)
@REQUIRES_HARNESS
def test_invalid_strict_is_refused_before_install(
    runner_env, tmp_path: Path, strict: str
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "strict-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        strict=strict,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "strict must be exactly lowercase true or false" in result.stderr
    assert not capture.exists()
    assert "::stop-commands::" in result.stdout
    assert "# FlagMark verification summary" in result.stdout
    assert _read_outputs(output)["exit-code"] == "2"


@pytest.mark.parametrize(
    "bad_version",
    [
        "",
        ">=0.2.0",
        "0.2.*",
        "0.2.0 --pre",
        "flagmark @ main",
        "https://example.invalid/flagmark.whl",
        "0.2.0a2[extra]",
        "0.2.0A2",
        "0.2.0+local",
        "./local-path",
        "0.2.0\n",
        " 0.2.0",
        "1!0.2.0",
        "^0.2.0",
        "~=0.2.0",
        "==0.2.0",
        "0.2.0,<0.3",
        "0.2.0;echo",
        "file:///tmp/flagmark.whl",
        "git+https://example.invalid/flagmark.git",
        "C:\\flagmark",
        "flagmark",
        "--pre",
        "v0.2.0a2",
        "0.2.0a2+local",
        "0.2.0\n--only-binary=:all:",
    ],
)
@REQUIRES_HARNESS
def test_invalid_version_is_refused_before_install(
    runner_env, tmp_path: Path, bad_version: str
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "version-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        version=bad_version,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "Provide exactly one of version or source-revision" in result.stderr or "version must be an exact package version" in result.stderr
    assert not capture.exists()
    assert "Requirement already satisfied" not in result.stdout
    assert _read_outputs(output)["status"] == "error"


@pytest.mark.parametrize(
    "bad_revision",
    [
        "A" * 40,
        "a" * 39,
        "a" * 41,
        "g" * 40,
        "main",
        "v0.2.0a2",
        "@main",
        "0" * 40 + "\n",
        " " + "0" * 40,
        "0x" + "0" * 38,
        "HEAD",
        "HEAD~1",
        "refs/heads/main",
        "origin/main",
        "0" * 39 + "G",
        "0" * 40 + " ",
        "0" * 40 + "\t",
    ],
)
@REQUIRES_HARNESS
def test_invalid_source_revision_is_refused_before_network(
    runner_env, tmp_path: Path, bad_revision: str
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "revision-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        version="",
        revision=bad_revision,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "source-revision must be exactly 40 lowercase hexadecimal characters" in result.stderr
    assert not capture.exists()
    assert "::stop-commands::" in result.stdout
    assert "# FlagMark verification summary" in result.stdout
    assert _read_outputs(output)["exit-code"] == "2"


@REQUIRES_HARNESS
def test_both_and_neither_pin_are_refused(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "xor-venv")
    for version, revision in ((EXPECTED_VERSION, "0" * 40), ("", "")):
        output = tmp_path / f"github-output-{version or 'none'}.txt"
        capture = tmp_path / f"pip-capture-{version or 'none'}.json"
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            version=version,
            revision=revision,
            extra={"CAPTURE_PATH": str(capture)},
        )
        result = _run_launcher(python, env, workspace)
        assert result.returncode == 2
        assert "Provide exactly one of version or source-revision" in result.stderr
        assert not capture.exists()
        assert _read_outputs(output)["status"] == "error"


@pytest.mark.parametrize(
    "bad_path,message",
    [
        ("", "path must name one path"),
        ("/etc/passwd", "path must be relative to GITHUB_WORKSPACE"),
        ("C:\\work\\experiment", "path must be relative to GITHUB_WORKSPACE"),
        ("C:relative", "path must be relative to GITHUB_WORKSPACE"),
        ("\\\\server\\share", "path must be relative to GITHUB_WORKSPACE"),
        ("//server/share", "path must be relative to GITHUB_WORKSPACE"),
        ("../outside", "path must not contain traversal components"),
        ("examples/../outside", "path must not contain traversal components"),
        ("a\\..\\outside", "path must not contain traversal components"),
        ("examples/bad\npath", "path must not contain control characters"),
        ("examples/bad\x7fpath", "path must not contain control characters"),
        ("examples/bad\tpath", "path must not contain control characters"),
        ("\\outside", "path must be relative to GITHUB_WORKSPACE"),
        ("\\\\?\\C:\\outside", "path must be relative to GITHUB_WORKSPACE"),
        ("//?/C:/outside", "path must be relative to GITHUB_WORKSPACE"),
        ("C:/Work/experiment", "path must be relative to GITHUB_WORKSPACE"),
        ("c:relative", "path must be relative to GITHUB_WORKSPACE"),
        ("/", "path must be relative to GITHUB_WORKSPACE"),
        ("\\", "path must be relative to GITHUB_WORKSPACE"),
        ("..", "path must not contain traversal components"),
        ("..\\outside", "path must not contain traversal components"),
        ("a/../../b", "path must not contain traversal components"),
        ("a/..\\..\\b", "path must not contain traversal components"),
        ("examples/\x1b[31mbad", "path must not contain control characters"),
        ("examples/\x0bbad", "path must not contain control characters"),
    ],
)
@REQUIRES_HARNESS
def test_invalid_path_is_refused_before_install(
    runner_env, tmp_path: Path, bad_path: str, message: str
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "path-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        path=bad_path,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert message in result.stderr
    assert not capture.exists()
    assert "::stop-commands::" in result.stdout
    assert "# FlagMark verification summary" in result.stdout
    assert _read_outputs(output)["exit-code"] == "2"


@REQUIRES_HARNESS
def test_nul_path_is_refused_before_install(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "nul-path-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        path="safe-placeholder",
        extra={"CAPTURE_PATH": str(capture)},
    )
    wrapper = tmp_path / "nul_wrapper.py"
    wrapper.write_text(
        textwrap.dedent(
            """\
            import importlib.util
            import os
            import sys

            sys.dont_write_bytecode = True
            spec = importlib.util.spec_from_file_location("flagmark_launcher", sys.argv[1])
            module = importlib.util.module_from_spec(spec)
            sys.modules["flagmark_launcher"] = module
            spec.loader.exec_module(module)
            module.os.environ = dict(os.environ)
            module.os.environ["FLAGMARK_INPUT_PATH"] = "examples/bad\\x00path"
            raise SystemExit(module.main())
            """
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(python), "-I", str(wrapper), str(LAUNCHER)],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 2
    assert "path must not contain control characters" in result.stderr
    assert not capture.exists()
    assert _read_outputs(output)["exit-code"] == "2"


@REQUIRES_HARNESS
def test_top_level_symlink_escape_is_refused_before_install(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "escape-venv")
    outside = tmp_path / "outside-experiment"
    shutil.copytree(ROOT / "examples" / "generic-experiment", outside)
    (workspace / "escape").symlink_to(outside, target_is_directory=True)
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        path="escape",
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "path must resolve inside GITHUB_WORKSPACE" in result.stderr
    assert not capture.exists()
    assert _read_outputs(output)["status"] == "error"


@pytest.mark.parametrize(
    "kind,extra",
    [
        ("missing-workspace", {"GITHUB_WORKSPACE": ""}),
        ("relative-workspace", {"GITHUB_WORKSPACE": "relative/workspace"}),
        ("missing-runner-temp", {"RUNNER_TEMP": ""}),
        ("relative-runner-temp", {"RUNNER_TEMP": "relative/temp"}),
        ("runner-temp-inside-workspace", {"RUNNER_TEMP": "__INSIDE__"}),
    ],
)
@REQUIRES_HARNESS
def test_runner_path_contract_is_refused_before_install(
    runner_env, tmp_path: Path, kind: str, extra: dict[str, str]
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "runner-path-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    adjustments = dict(extra)
    if adjustments.get("RUNNER_TEMP") == "__INSIDE__":
        inside = workspace / "temp-inside"
        inside.mkdir()
        adjustments["RUNNER_TEMP"] = str(inside)
    adjustments["CAPTURE_PATH"] = str(capture)
    env = _direct_env(workspace, runner_temp, home, output, extra=adjustments)
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "must be" in result.stderr or "outside GITHUB_WORKSPACE" in result.stderr
    assert not capture.exists()
    assert _read_outputs(output)["exit-code"] == "2"


@REQUIRES_HARNESS
def test_missing_or_unsafe_github_output_is_refused(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "output-venv")
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(workspace, runner_temp, home, tmp_path / "unused.txt", extra={"CAPTURE_PATH": str(capture)})
    for value in ("", "relative-output.txt", str(workspace / "github-output.txt")):
        env["GITHUB_OUTPUT"] = value
        result = _run_launcher(python, env, workspace)
        assert result.returncode == 2
        assert "GITHUB_OUTPUT" in result.stderr
        assert not capture.exists()
    assert not (workspace / "github-output.txt").exists()


@REQUIRES_POSIX
def test_old_python_and_unsupported_os_fail_closed(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "runtime-venv")
    output = tmp_path / "github-output.txt"
    env = _direct_env(workspace, runner_temp, home, output)
    wrapper = tmp_path / "runtime_wrapper.py"
    wrapper.write_text(
        textwrap.dedent(
            """\
            import importlib.util
            import sys

            path, mode = sys.argv[1], sys.argv[2]
            sys.dont_write_bytecode = True
            spec = importlib.util.spec_from_file_location("flagmark_launcher", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["flagmark_launcher"] = module
            spec.loader.exec_module(module)
            if mode == "old":
                sys.version_info = (3, 9, 0, "final", 0)
            elif mode == "darwin":
                sys.platform = "darwin"
            elif mode == "freebsd":
                sys.platform = "freebsd14"
            elif mode == "relative-python":
                # Keep the platform check passing so macOS also reaches the
                # absolute-interpreter check instead of failing as darwin.
                sys.platform = "linux"
                sys.executable = "relative/python"
            raise SystemExit(module.main())
            """
        ),
        encoding="utf-8",
    )
    for mode, expected in (
        ("old", "Python 3.10 or newer is required"),
        ("darwin", "supports Linux and Windows runners only"),
        ("freebsd", "supports Linux and Windows runners only"),
        ("relative-python", "must be an absolute path"),
    ):
        out = tmp_path / f"output-{mode}.txt"
        run_env = dict(env)
        run_env["GITHUB_OUTPUT"] = str(out)
        result = subprocess.run(
            [str(python), "-I", str(wrapper), str(LAUNCHER), mode],
            cwd=str(workspace),
            env=run_env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 2, result.stdout + result.stderr
        assert expected in result.stderr
        assert _read_outputs(out) == {
            "exit-code": "2",
            "status": "error",
            "flagmark-version": "",
        }


@REQUIRES_HARNESS
def test_missing_python_in_action_step_is_red(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    output = tmp_path / "github-output.txt"
    metadata = _action_metadata()
    step = metadata["runs"]["steps"][0]
    env = _runtime_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "GITHUB_ACTION_PATH": str(ACTION_DIR),
            "FLAGMARK_INPUT_SCOPE": "experiment",
            "FLAGMARK_INPUT_PATH": "examples/generic-experiment",
            "FLAGMARK_INPUT_STRICT": "true",
            "FLAGMARK_INPUT_VERSION": EXPECTED_VERSION,
            "FLAGMARK_INPUT_SOURCE_REVISION": "",
        },
    )
    env["PATH"] = str(empty_path)
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, "-c", step["run"]],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode != 0
    assert not output.exists() or _read_outputs(output)["exit-code"] != "0"


# ---------------------------------------------------------------------------
# Version-mode install, isolation, entry point and outputs
# ---------------------------------------------------------------------------


@REQUIRES_HARNESS
def test_version_success_action_harness_is_clean_read_only_and_isolated(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "success-venv")
    canary = _install_shadowing_checkout(workspace, tmp_path)
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir(exist_ok=True)
    output = tmp_path / "github-output.txt"
    output.write_text("previous=ok\n", encoding="utf-8")
    capture = tmp_path / "pip-capture.json"
    empty_env_file = tmp_path / "empty-env.sh"
    empty_env_file.write_text("", encoding="utf-8")
    secret = "flagmark-test-secret-value-9f3a"
    extra = {
        "CAPTURE_PATH": str(capture),
        "FAKE_PIP_OUTPUT": "::error::forged-pip\n::stop-commands::not-the-token",
        "FAKE_PIP_STDERR": "::error::forged-pip-stderr",
        "PIP_INDEX_URL": "https://example.invalid/simple",
        "PIP_FIND_LINKS": "https://example.invalid/links",
        "PIP_EXTRA_INDEX_URL": "https://example.invalid/extra",
        "pip_index_url": "https://example.invalid/lower",
        "Pip_Find_Links": "https://example.invalid/mixed",
        "PYTHONPATH": str(workspace),
        "PYTHONHOME": "/nonexistent-flagmark-home",
        "PYTHONSTARTUP": str(workspace / "canary.py"),
        "PYTHONUSERBASE": "/nonexistent-flagmark-userbase",
        "BASH_ENV": str(empty_env_file),
        "ENV": str(empty_env_file),
        "LD_LIBRARY_PATH": "/nonexistent-flagmark-ld",
        DYLD_TEST_VARIABLE: "/nonexistent-flagmark-dyld",
        "GITHUB_ENV": str(tmp_path / "github-env.txt"),
        "GITHUB_PATH": str(tmp_path / "github-path.txt"),
        "GITHUB_TOKEN": secret,
        "TEST_SECRET": secret,
        "FLAGMARK_INPUT_SOURCE_REVISION": "",
    }
    before = _snapshot(workspace)
    result = _run_action_step(
        python,
        workspace,
        runner_temp,
        home,
        output,
        inputs={
            "scope": "experiment",
            "path": "examples/generic-experiment",
            "strict": "true",
            "version": EXPECTED_VERSION,
        },
        path_entries=[fakebin],
        extra=extra,
        bash_args=["-x"],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    outputs = _read_outputs(output, allowed_extra={"previous"})
    assert outputs == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert output.read_text(encoding="utf-8").startswith("previous=ok\n")
    assert "# FlagMark verification summary" in result.stdout
    assert "- Action status: clean (exit code 0)" in result.stdout
    assert "## Findings" in result.stdout
    assert "No findings." in result.stdout
    assert '"exit_code": 0' in result.stdout
    assert "Assurance categories:" in result.stdout
    assert "Scientific validity: not evaluated" in result.stdout
    assert not canary.exists(), "a shadowing fixture executed"
    assert _snapshot(workspace) == before
    assert not (tmp_path / "github-env.txt").exists()
    assert not (tmp_path / "github-path.txt").exists()
    assert secret not in result.stdout and secret not in result.stderr
    assert secret not in output.read_text(encoding="utf-8")

    assert capture.is_file(), result.stdout + result.stderr
    payload = json.loads(capture.read_text(encoding="utf-8"))
    assert payload["argv"] == [
        "--isolated",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--only-binary=:all:",
        f"flagmark=={EXPECTED_VERSION}",
    ]
    assert payload["isolated"] == 1
    assert payload["ignore_environment"] == 1
    assert Path(payload["executable"]).resolve() == python.resolve()
    child_cwd = Path(payload["cwd"]).resolve()
    assert runner_temp.resolve() in child_cwd.parents
    assert workspace.resolve() not in child_cwd.parents and child_cwd != workspace.resolve()
    assert not child_cwd.exists(), "the clean pip directory should be removed"
    child_env = payload["env"]
    for key in child_env:
        upper = key.upper()
        assert not upper.startswith("PIP_"), f"pip child kept {key}"
        assert not upper.startswith("PYTHON"), f"pip child kept {key}"
        assert upper not in {"BASH_ENV", "ENV", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH"}
        assert not upper.startswith("LD_"), f"pip child kept {key}"
        assert not upper.startswith("DYLD_"), f"pip child kept {key}"
    assert DYLD_TEST_VARIABLE not in child_env
    assert child_env["CAPTURE_PATH"] == str(capture)
    assert child_env.get("GITHUB_TOKEN") == secret

    opening, closing = _marker_lines(result.stdout)
    assert opening and len(opening) == len(closing)
    assert len(set(opening)) == len(opening)
    for token in opening:
        assert result.stdout.count(token) == 2
        assert token not in result.stderr
        assert token not in output.read_text(encoding="utf-8")
        assert token not in capture.read_text(encoding="utf-8")
        assert token not in (workspace / "examples" / "generic-experiment").as_posix()
    assert "::error::forged-pip" in result.stdout
    assert "::error::forged-pip-stderr" in result.stdout
    assert "::stop-commands::not-the-token" in result.stdout
    for needle in ("::error::forged-pip", "::error::forged-pip-stderr"):
        position = result.stdout.index(needle)
        assert any(
            result.stdout.index(f"::stop-commands::{token}") < position
            < result.stdout.index(f"\n::{token}::\n")
            for token in opening
        ), f"{needle} escaped the stop-commands frames"
    assert "::error::forged-pip-stderr" not in result.stderr
    assert "::error::forged-pip" not in [line for line in result.stderr.splitlines() if line.startswith("::error::")]

    metadata = "\n".join(_metadata_lines(result.stdout))
    assert 'OS="Linux"' in metadata
    assert "Python=" in metadata
    assert 'requested-version="0.2.0a2"' in metadata
    assert 'scope=experiment strict=true path="examples/generic-experiment"' in metadata
    assert f'installed-version="{EXPECTED_VERSION}"' in metadata
    assert 'version-output="flagmark 0.2.0a2"' in metadata
    assert "assurance=completed" in metadata
    assert "exit-code=0 status=clean" in metadata
    assert str(runner_temp) not in metadata
    assert str(tmp_path) not in metadata
    assert "CAPTURE_PATH" not in metadata
    assert secret not in metadata
    assert "FLAGMARK_TEST" not in metadata


@REQUIRES_HARNESS
def test_version_failed_install_maps_pip_exit_one_to_action_exit_two(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "pip-failure-venv", fake_pip_exit=1)
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"CAPTURE_PATH": str(capture), "FAKE_PIP_EXIT": "1"},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "Installing the pinned FlagMark distribution failed; exit code 2." in result.stderr
    assert capture.exists()
    outputs = _read_outputs(output)
    assert outputs == {"exit-code": "2", "status": "error", "flagmark-version": ""}
    assert "OK:" not in result.stdout
    opening, closing = _marker_lines(result.stdout)
    assert opening == closing and len(opening) == 2
    assert "# FlagMark verification summary" in result.stdout
    assert "- Action status: error (exit code 2)" in result.stdout


@REQUIRES_HARNESS
def test_version_mismatch_is_refused_exit_two(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "mismatch-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        version="0.2.0a3",
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "does not match the requested version" in result.stderr
    assert capture.exists()
    outputs = _read_outputs(output)
    assert outputs == {"exit-code": "2", "status": "error", "flagmark-version": ""}
    assert "OK:" not in result.stdout


@REQUIRES_HARNESS
def test_missing_installed_metadata_is_refused_exit_two(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(
        tmp_path, "no-metadata-venv", with_flagmark=False, entry_kind="none"
    )
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "Could not read installed FlagMark distribution metadata" in result.stderr
    assert capture.exists()
    outputs = _read_outputs(output)
    assert outputs == {"exit-code": "2", "status": "error", "flagmark-version": ""}


@REQUIRES_HARNESS
def test_missing_entry_point_is_refused_exit_two(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(
        tmp_path, "missing-entry-venv", entry_kind="none"
    )
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "console entry point is missing" in result.stderr
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert "OK:" not in result.stdout


@REQUIRES_HARNESS
def test_symlinked_entry_is_refused_even_with_regular_outside_target(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, entry = _make_action_venv(tmp_path, "symlink-entry-venv")
    assert entry is not None
    target = tmp_path / "outside-real-entry.py"
    target.write_text(
        "import sys\nprint('flagmark 0.2.0a2')\nprint('OK: 0 errors, 0 warnings (exit 0)')\n",
        encoding="utf-8",
    )
    entry.unlink()
    entry.symlink_to(target)
    assert entry.is_symlink()
    assert target.is_file()
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "must not be a symlink" in result.stderr
    assert _read_outputs(output)["status"] == "error"
    assert "OK: 0 errors" not in result.stdout


@REQUIRES_HARNESS
def test_non_regular_and_workspace_contained_entry_points_are_refused(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, entry = _make_action_venv(tmp_path, "directory-entry-venv")
    assert entry is not None
    entry.unlink()
    entry.mkdir()
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "must be a regular file" in result.stderr

    inside_workspace = workspace / "inside-venv"
    shutil.copytree(
        tmp_path / "directory-entry-venv",
        inside_workspace,
        ignore=shutil.ignore_patterns("flagmark"),
    )
    python_inside = inside_workspace / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    # Rebuild a regular entry inside the workspace-contained venv.
    entry_inside = _write_entry(
        inside_workspace,
        python_inside,
        script_text="print('flagmark 0.2.0a2')\n",
        script_name="inside_entry.py",
    )
    out_inside = tmp_path / "output-inside.txt"
    env_inside = _direct_env(
        workspace,
        runner_temp,
        home,
        out_inside,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python_inside, env_inside, workspace)
    assert result.returncode == 2
    assert "must be outside GITHUB_WORKSPACE" in result.stderr
    assert entry_inside.exists()


@REQUIRES_HARNESS
def test_version_output_failure_and_sanitisation(runner_env, tmp_path: Path) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "version-output-venv", entry_kind="fake")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "entry-capture.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
            "FAKE_VERSION_OUTPUT": "flagmark 0.2.0a2\n::error::forged-version\n::notice::forged",
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _read_outputs(output)["status"] == "clean"
    lines = result.stdout.splitlines()
    assert "::error::forged-version" not in lines
    assert "::notice::forged" not in lines
    metadata = _metadata_lines(result.stdout)
    assert any("version-output=" in line and "forged-version" in line for line in metadata)

    env_fail = dict(env)
    env_fail["GITHUB_OUTPUT"] = str(tmp_path / "output-fail.txt")
    env_fail["FAKE_VERSION_EXIT"] = "3"
    failed = _run_launcher(python, env_fail, workspace)
    assert failed.returncode == 2
    assert "--version command failed" in failed.stderr
    assert _read_outputs(tmp_path / "output-fail.txt")["status"] == "error"

    env_bad = dict(env)
    env_bad["GITHUB_OUTPUT"] = str(tmp_path / "output-bad.txt")
    env_bad["FAKE_VERSION_OUTPUT"] = "something else"
    bad = _run_launcher(python, env_bad, workspace)
    assert bad.returncode == 2
    assert "did not match the package version" in bad.stderr


# ---------------------------------------------------------------------------
# Validation and assurance exit mapping, strict flag and workspace behaviour
# ---------------------------------------------------------------------------


@REQUIRES_HARNESS
@pytest.mark.parametrize(
    "scope,path,expected_event",
    [
        ("experiment", "examples/generic-experiment", ["experiment", "validate", "--strict", "--"]),
        ("workspace", "examples/workspace-study", ["workspace", "validate", "--strict", "--"]),
    ],
)
def test_real_validation_success_for_both_scopes(
    runner_env, tmp_path: Path, scope: str, path: str, expected_event: list[str]
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, f"real-{scope}-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    before = _snapshot(workspace)
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        scope=scope,
        path=path,
        extra={"CAPTURE_PATH": str(capture)},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _read_outputs(output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert "# FlagMark verification summary" in result.stdout
    assert "- Action status: clean (exit code 0)" in result.stdout
    assert f"- Scope: {scope}" in result.stdout
    assert "No findings." in result.stdout
    if scope == "experiment":
        assert '"exit_code": 0' in result.stdout
        assert "Assurance categories:" in result.stdout
        assert "assurance=completed" in "\n".join(_metadata_lines(result.stdout))
        assert "- Assurance diagnostic: completed (non-gating)" in result.stdout
    else:
        assert '"format": "rungraph-validate"' in result.stdout
        assert "assurance=skipped" in "\n".join(_metadata_lines(result.stdout))
        assert "Assurance categories:" not in result.stdout
        assert "- Assurance diagnostic: skipped (workspace scope)" in result.stdout
    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_real_changed_metric_and_missing_manifest_mapping(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "real-findings-venv")
    output = tmp_path / "output-findings.txt"
    env = _direct_env(workspace, runner_temp, home, output)
    metrics = workspace / "examples" / "generic-experiment" / "runs" / "tuned" / "metrics.json"
    original = metrics.read_text(encoding="utf-8")
    metrics.write_text(original.replace('"accuracy": 1.0', '"accuracy": 0.75'), encoding="utf-8")
    before = _snapshot(workspace)
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 1
    assert "hash-mismatch" in result.stdout
    assert "result-value-mismatch" in result.stdout
    assert "claim-at-risk" in result.stdout
    assert "- Action status: findings (exit code 1)" in result.stdout
    assert "- Validation CLI exit code: 1" in result.stdout
    assert "## Findings" in result.stdout
    assert "## Affected claims" in result.stdout
    assert "Changed evidence is not necessarily a false scientific claim" in result.stdout
    assert _read_outputs(output) == {
        "exit-code": "1",
        "status": "findings",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert "assurance=completed" not in "\n".join(_metadata_lines(result.stdout))
    assert _snapshot(workspace) == before
    metrics.write_text(original, encoding="utf-8")
    (workspace / "examples" / "generic-experiment" / "runevidence.json").unlink()
    missing_output = tmp_path / "output-missing.txt"
    env_missing = _direct_env(
        workspace, runner_temp, home, missing_output, extra={"CAPTURE_PATH": str(tmp_path / "unused.json")}
    )
    missing = _run_launcher(python, env_missing, workspace)
    assert missing.returncode == 2
    assert "manifest-not-found" in missing.stdout
    assert "- Action status: error (exit code 2)" in missing.stdout
    assert "- Validation CLI exit code: 2" in missing.stdout
    assert "This is a could-not-check result, not a clean result." in missing.stdout
    assert _read_outputs(missing_output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }


@REQUIRES_HARNESS
def test_workspace_changed_corrupt_and_missing_manifest_mapping(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "workspace-actions-venv")
    root = workspace / "examples" / "workspace-study"

    metrics = root / "tuned" / "metrics.json"
    original_metrics = metrics.read_text(encoding="utf-8")
    metrics.write_text(original_metrics.replace("0.9", "0.75"), encoding="utf-8")
    out_changed = tmp_path / "out-changed.txt"
    changed = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, out_changed, scope="workspace", path="examples/workspace-study"),
        workspace,
    )
    assert changed.returncode == 1
    assert "- Action status: findings (exit code 1)" in changed.stdout
    assert "- claim-tuned (member tuned): at-risk" in changed.stdout
    assert "| tuned | error | hash-mismatch |" in changed.stdout
    assert _read_outputs(out_changed)["status"] == "findings"
    metrics.write_text(original_metrics, encoding="utf-8")

    manifest = root / "tuned" / "runevidence.json"
    original_manifest = manifest.read_text(encoding="utf-8")
    manifest.write_text("{bad json", encoding="utf-8")
    out_corrupt = tmp_path / "out-corrupt.txt"
    corrupt = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, out_corrupt, scope="workspace", path="examples/workspace-study"),
        workspace,
    )
    assert corrupt.returncode == 1
    assert "Could not read manifest as UTF-8 JSON\\: Expecting property" in corrupt.stdout
    assert "at-risk" in corrupt.stdout
    assert "- tuned-higher (workspace): at-risk, uncited, unresolved" in corrupt.stdout
    assert "- Action status: findings (exit code 1)" in corrupt.stdout
    assert _read_outputs(out_corrupt) == {
        "exit-code": "1",
        "status": "findings",
        "flagmark-version": EXPECTED_VERSION,
    }
    manifest.write_text(original_manifest, encoding="utf-8")

    manifest.unlink()
    out_missing_member = tmp_path / "out-missing-member.txt"
    missing_member = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, out_missing_member, scope="workspace", path="examples/workspace-study"),
        workspace,
    )
    assert missing_member.returncode == 2
    assert "rungraph-error" in missing_member.stdout
    assert "does not exist" in missing_member.stdout
    assert _read_outputs(out_missing_member)["status"] == "error"
    manifest.write_text(original_manifest, encoding="utf-8")

    workspace_doc = root / "rungraph.json"
    original_workspace_doc = workspace_doc.read_text(encoding="utf-8")
    workspace_doc.unlink()
    out_missing_workspace = tmp_path / "out-missing-workspace.txt"
    missing_workspace = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, out_missing_workspace, scope="workspace", path="examples/workspace-study"),
        workspace,
    )
    assert missing_workspace.returncode == 2
    assert "rungraph-error" in missing_workspace.stdout
    assert '"exit_code": 2' in missing_workspace.stdout
    assert _read_outputs(out_missing_workspace)["status"] == "error"
    workspace_doc.write_text(original_workspace_doc, encoding="utf-8")


@REQUIRES_HARNESS
def test_experiment_assurance_is_non_gating_and_workspace_skips_it(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "assurance-nongating-venv")
    manifest = workspace / "examples" / "generic-experiment" / "runevidence.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["runs"][0]["metadata"]["provenance_pins"] = [
        {"name": "declared-only", "sha256": "0" * 64}
    ]
    manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    output = tmp_path / "out-assurance.txt"
    result = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, output),
        workspace,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert _read_outputs(output)["status"] == "clean"
    assert "declared unverified provenance pins: 1" in result.stdout
    assert "Scientific validity: not evaluated" in result.stdout
    assert "assurance=completed" in "\n".join(_metadata_lines(result.stdout))


@REQUIRES_HARNESS
def test_workspace_scope_skips_assurance(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "assurance-workspace-venv")
    output = tmp_path / "out-workspace.txt"
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            scope="workspace",
            path="examples/workspace-study",
        ),
        workspace,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Assurance categories:" not in result.stdout
    assert "assurance=skipped" in "\n".join(_metadata_lines(result.stdout))


@REQUIRES_HARNESS
def test_quoted_space_unicode_leading_dash_and_internal_symlink_paths(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "odd-path-venv")
    odd_name = 'examples/-experiment with space "quoted" \u03b1'
    odd = workspace / odd_name
    shutil.copytree(ROOT / "examples" / "generic-experiment", odd)
    output = tmp_path / "out-odd.txt"
    env = _direct_env(workspace, runner_temp, home, output, path=odd_name)
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "- Action status: clean (exit code 0)" in result.stdout
    assert '"exit_code": 0' in result.stdout
    metadata = "\n".join(_metadata_lines(result.stdout))
    assert json.dumps(odd_name, ensure_ascii=True) in metadata

    inside_link = workspace / "examples" / "inside-link"
    inside_link.symlink_to(odd, target_is_directory=True)
    inside_output = tmp_path / "out-inside-link.txt"
    inside = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, inside_output, path="examples/inside-link"),
        workspace,
    )
    assert inside.returncode == 0, inside.stdout + inside.stderr
    assert "- Action status: clean (exit code 0)" in inside.stdout
    assert '"exit_code": 0' in inside.stdout

    outside = tmp_path / "outside-nested"
    outside.mkdir()
    (outside / "data.txt").write_text("outside\n", encoding="utf-8")
    nested = odd / "nested-escape"
    nested.symlink_to(outside, target_is_directory=True)
    nested_output = tmp_path / "out-nested.txt"
    nested_result = _run_launcher(
        python,
        _direct_env(workspace, runner_temp, home, nested_output, path=odd_name),
        workspace,
    )
    assert nested_result.returncode in {0, 1, 2}
    assert "path must resolve inside GITHUB_WORKSPACE" not in nested_result.stderr
    assert "::stop-commands::" in nested_result.stdout


@REQUIRES_HARNESS
def test_missing_path_inside_workspace_is_left_to_cli_exit_two(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "missing-path-venv")
    output = tmp_path / "out-missing-path.txt"
    capture = tmp_path / "pip-capture.json"
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            path="examples/does-not-exist",
            extra={"CAPTURE_PATH": str(capture)},
        ),
        workspace,
    )
    assert result.returncode == 2
    assert "manifest-not-found" in result.stdout + result.stderr
    assert capture.exists()
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }


@REQUIRES_HARNESS
@pytest.mark.parametrize(
    "scope,path,strict,expected_args",
    [
        ("experiment", "examples/generic-experiment", "false", ["experiment", "validate", "--json", "--"]),
        ("experiment", "examples/generic-experiment", "true", ["experiment", "validate", "--strict", "--json", "--"]),
        ("workspace", "examples/workspace-study", "false", ["workspace", "validate", "--json", "--"]),
        ("workspace", "examples/workspace-study", "true", ["workspace", "validate", "--strict", "--json", "--"]),
    ],
)
def test_strict_flag_case_and_argv(
    runner_env,
    tmp_path: Path,
    scope: str,
    path: str,
    strict: str,
    expected_args: list[str],
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, f"strict-{scope}-{strict}-venv", entry_kind="fake")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "entry-capture.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        scope=scope,
        path=path,
        strict=strict,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    target = str((workspace / path).resolve())
    expected_validation = [*expected_args, target]
    records = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert [record["argv"] for record in records][0] == expected_validation
    assert f"strict={strict}" in "\n".join(_metadata_lines(result.stdout))
    if scope == "experiment":
        assert [record["argv"] for record in records][1] == ["experiment", "assurance", "--", target]
    else:
        assert len(records) == 1


@REQUIRES_HARNESS
@pytest.mark.parametrize(
    "fake_exit,expected_code,expected_status",
    [
        (0, 0, "clean"),
        (1, 1, "findings"),
        (2, 2, "error"),
        (7, 2, "error"),
    ],
)
def test_validation_exit_mapping_and_resume_marker(
    runner_env, tmp_path: Path, fake_exit: int, expected_code: int, expected_status: str
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(
        tmp_path, f"exit-{fake_exit}-venv", entry_kind="fake"
    )
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "entry-capture.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
            "FAKE_VALIDATE_EXIT": str(fake_exit),
            "FAKE_ENTRY_STDERR": "::error::forged-entry-stderr",
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == expected_code, result.stdout + result.stderr
    outputs = _read_outputs(output)
    assert outputs == {
        "exit-code": str(expected_code),
        "status": expected_status,
        "flagmark-version": EXPECTED_VERSION,
    }
    opening, closing = _marker_lines(result.stdout)
    assert len(opening) == len(closing) and len(set(opening)) == len(opening)
    assert opening == closing
    for token in opening:
        assert result.stdout.count(token) == 2
        assert token not in result.stderr
        assert token not in capture.read_text(encoding="utf-8")
        assert token not in output.read_text(encoding="utf-8")
    assert "::error::forged-command" in result.stdout
    assert "::error::forged-entry-stderr" in result.stdout
    assert "::error::forged-entry-stderr" not in result.stderr
    position = result.stdout.index("::error::forged-entry-stderr")
    assert any(
        result.stdout.index(f"::stop-commands::{token}") < position
        < result.stdout.index(f"\n::{token}::\n")
        for token in opening
    ), "child stderr escaped the stop-commands frames"
    assert "::stop-commands::not-the-token" in result.stdout
    records = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert len(records) == (2 if fake_exit == 0 else 1)
    if fake_exit == 7:
        assert "exited unexpectedly or was terminated" in result.stderr
    for record in records:
        assert "::stop-commands::" not in json.dumps(record["argv"])
        assert "::stop-commands::" not in json.dumps(record["env"])
        child_env = record["env"]
        for key in child_env:
            upper = key.upper()
            assert not upper.startswith("PIP_")
            assert not upper.startswith("PYTHON")
            assert upper not in {"BASH_ENV", "ENV", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH"}
            assert not upper.startswith("LD_")
            assert not upper.startswith("DYLD_")
        child_cwd = Path(record["cwd"]).resolve()
        assert runner_temp.resolve() in child_cwd.parents
        assert workspace.resolve() not in child_cwd.parents
        assert not child_cwd.exists()


@REQUIRES_HARNESS
@pytest.mark.parametrize("fake_exit", [1, 2, 7])
def test_assurance_any_nonzero_maps_to_error_two(
    runner_env, tmp_path: Path, fake_exit: int
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(
        tmp_path, f"assurance-fail-{fake_exit}-venv", entry_kind="fake"
    )
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "entry-capture.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
            "FAKE_VALIDATE_EXIT": "0",
            "FAKE_ASSURANCE_EXIT": str(fake_exit),
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "FlagMark assurance diagnostic failed; exit code 2." in result.stderr
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
    records = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    opening, closing = _marker_lines(result.stdout)
    assert opening == closing
    for token in opening:
        assert token not in result.stderr


@REQUIRES_HARNESS
def test_signal_terminated_validation_maps_to_error_two(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "signal-venv", entry_kind="fake")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "entry-capture.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
            "FAKE_VALIDATE_SIGNAL": "1",
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "exited unexpectedly or was terminated" in result.stderr
    assert _read_outputs(output)["status"] == "error"
    opening, closing = _marker_lines(result.stdout)
    assert opening == closing


# ---------------------------------------------------------------------------
# Shadowing, secret handling and stop-commands token safety
# ---------------------------------------------------------------------------


@REQUIRES_HARNESS
def test_shadowing_fixtures_do_not_execute_or_forge_green(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "shadow-venv")
    canary = _install_shadowing_checkout(workspace, tmp_path)
    fakebin = _fakebin(tmp_path, ("flagmark", "pip", "pip3"))
    output = tmp_path / "output-shadow.txt"
    capture = tmp_path / "pip-capture.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "PATH": f"{fakebin}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONPATH": str(workspace),
            "PIP_INDEX_URL": "https://example.invalid/simple",
            "PIP_FIND_LINKS": "https://example.invalid/links",
        },
    )
    before = _snapshot(workspace)
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "- Action status: clean (exit code 0)" in result.stdout
    assert '"exit_code": 0' in result.stdout
    assert not canary.exists(), "a shadowing fixture executed"
    assert _snapshot(workspace) == before

    metrics = workspace / "examples" / "generic-experiment" / "runs" / "tuned" / "metrics.json"
    metrics.write_text(
        metrics.read_text(encoding="utf-8").replace('"accuracy": 1.0', '"accuracy": 0.75'),
        encoding="utf-8",
    )
    changed_before = _snapshot(workspace)
    changed_output = tmp_path / "output-shadow-changed.txt"
    changed_env = _direct_env(
        workspace,
        runner_temp,
        home,
        changed_output,
        extra={
            "CAPTURE_PATH": str(tmp_path / "unused-capture.json"),
            "PATH": f"{fakebin}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONPATH": str(workspace),
        },
    )
    changed = _run_launcher(python, changed_env, workspace)
    assert changed.returncode == 1
    assert "- Action status: findings (exit code 1)" in changed.stdout
    assert "## Findings" in changed.stdout
    assert not canary.exists(), "a shadowing fixture executed"
    assert _snapshot(workspace) == changed_before


@REQUIRES_HARNESS
def test_tokens_are_random_and_never_leak_under_shell_tracing(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "trace-venv", entry_kind="fake")
    output = tmp_path / "output-trace.txt"
    capture = tmp_path / "entry-capture.jsonl"
    github_env = tmp_path / "github-env.txt"
    github_path = tmp_path / "github-path.txt"
    metadata = _action_metadata()
    step = metadata["runs"]["steps"][0]
    step_env = _runtime_env(
        workspace,
        runner_temp,
        home,
        output,
        path_entries=[python.parent],
        extra={
            "GITHUB_ACTION_PATH": str(ACTION_DIR),
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture.json"),
            "GITHUB_ENV": str(github_env),
            "GITHUB_PATH": str(github_path),
        },
    )
    values = _action_input_values(
        metadata,
        {
            "scope": "experiment",
            "path": "examples/generic-experiment",
            "strict": "true",
            "version": EXPECTED_VERSION,
        },
    )
    for key, raw in step["env"].items():
        step_env[key] = _resolve_action_expression(raw, values)
    traced = subprocess.run(
        ["bash", "-x", "-c", step["run"]],
        cwd=str(workspace),
        env=step_env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert traced.returncode == 0, traced.stdout + traced.stderr
    opening, closing = _marker_lines(traced.stdout)
    assert len(opening) == len(closing) and len(set(opening)) == len(opening)
    assert opening == closing
    for token in opening:
        assert traced.stdout.count(token) == 2
        assert token not in traced.stderr, "shell tracing leaked a stop-commands token"
        assert token not in output.read_text(encoding="utf-8")
        assert token not in capture.read_text(encoding="utf-8")
    assert not github_env.exists()
    assert not github_path.exists()
    assert _read_outputs(output)["status"] == "clean"

    second_output = tmp_path / "output-trace-2.txt"
    second_env = dict(step_env)
    second_env["GITHUB_OUTPUT"] = str(second_output)
    second = subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=str(workspace),
        env=second_env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert second.returncode == 0
    opening2, _ = _marker_lines(second.stdout)
    assert opening2 and set(opening).isdisjoint(opening2)
    for token in opening + opening2:
        assert token not in traced.stderr and token not in second.stderr
    assert capture.is_file()
    assert (tmp_path / "pip-capture.json").is_file()


@REQUIRES_HARNESS
def test_no_secret_values_are_logged_or_written_to_outputs(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "secret-venv")
    output = tmp_path / "github-output.txt"
    secret = "ghp_fake_secret_canary_1234567890"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "GITHUB_TOKEN": secret,
            "AWS_SECRET_ACCESS_KEY": secret,
            "AWS_SESSION_TOKEN": secret,
            "PRIVATE_KEY": secret,
            "SECRET_TOKEN": secret,
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert secret not in result.stdout
    assert secret not in result.stderr
    assert secret not in output.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Source-revision mode
# ---------------------------------------------------------------------------


def test_checkout_git_resolution_is_absolute_and_workspace_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    spec = importlib.util.spec_from_file_location("flagmark_action_git_launcher", LAUNCHER)
    assert spec is not None and spec.loader is not None
    launcher = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "flagmark_action_git_launcher", launcher)
    spec.loader.exec_module(launcher)

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    work_root = runner_temp / "work"
    work_root.mkdir()
    run_dir = work_root / "run"
    run_dir.mkdir()
    outside_bin = tmp_path / "outside-bin"
    outside_bin.mkdir()
    for name in ("git", "git.exe", "git.com"):
        outside_git = outside_bin / name
        outside_git.write_text("outside-git\n", encoding="utf-8")
        outside_git.chmod(0o755)
        workspace_git = workspace / name
        workspace_git.write_text("workspace-git\n", encoding="utf-8")
        workspace_git.chmod(0o755)

    monkeypatch.chdir(run_dir)
    monkeypatch.setenv("PATH", os.pathsep.join((str(workspace), str(outside_bin))))
    workspace_real = os.path.realpath(workspace)
    env = launcher._scrubbed_env(workspace_real)
    path_key = next(key for key in env if key.upper() == "PATH")
    path_entries = env[path_key].split(os.pathsep)
    assert str(outside_bin) in path_entries
    assert not any(
        launcher._inside(entry, workspace_real) for entry in path_entries if entry
    )

    revision = "a" * 40
    events: list[dict[str, object]] = []

    def fake_run_child(argv, *, cwd, env, capture=False):
        events.append({"argv": list(argv), "cwd": cwd, "env": dict(env), "capture": capture})
        stdout = revision + "\n" if "rev-parse" in argv else ""
        return launcher.ChildResult(0, stdout, "", False, False)

    monkeypatch.setattr(launcher, "_run_child", fake_run_child)
    source_dir = launcher._checkout_source(
        revision, str(work_root), str(run_dir), env, workspace_real
    )
    assert source_dir == os.path.join(str(work_root), "source")
    assert len(events) == 3
    assert "clone" in events[0]["argv"]
    assert "checkout" in events[1]["argv"]
    assert "rev-parse" in events[2]["argv"]
    git_argv0s = {str(event["argv"][0]) for event in events}
    assert len(git_argv0s) == 1
    git_path = Path(next(iter(git_argv0s)))
    assert git_path.is_absolute()
    resolved_git = git_path.resolve()
    workspace_resolved = workspace.resolve()
    assert workspace_resolved != resolved_git
    assert workspace_resolved not in resolved_git.parents
    assert resolved_git.parent == outside_bin.resolve()
    assert resolved_git.read_text(encoding="utf-8") == "outside-git\n"
    assert all(event["cwd"] == str(run_dir) for event in events)
    assert all(event["env"]["GIT_TERMINAL_PROMPT"] == "0" for event in events)

    missing_bin = tmp_path / "missing-bin"
    missing_bin.mkdir()
    with pytest.raises(launcher.ActionFailure, match="Could not run git"):
        launcher._resolve_git({"PATH": str(missing_bin)}, workspace_real)
    with pytest.raises(launcher.ActionFailure, match="outside GITHUB_WORKSPACE"):
        launcher._resolve_git({"PATH": str(workspace)}, workspace_real)

    non_regular_bin = tmp_path / "non-regular-bin"
    non_regular_bin.mkdir()
    non_regular = non_regular_bin / "git"
    non_regular.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(launcher.shutil, "which", lambda *args, **kwargs: str(non_regular))
        with pytest.raises(launcher.ActionFailure, match="regular file"):
            launcher._resolve_git({"PATH": str(non_regular_bin)}, workspace_real)

    link_bin = tmp_path / "link-bin"
    link_bin.mkdir()
    try:
        for name in ("git", "git.exe", "git.com"):
            (link_bin / name).symlink_to(workspace / name)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(launcher.ActionFailure, match="outside GITHUB_WORKSPACE"):
            launcher._resolve_git({"PATH": str(link_bin)}, workspace_real)


@REQUIRES_HARNESS
def test_source_revision_success_checks_out_exact_commit_and_uses_isolated_pip(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    repo, sha = _make_local_git_repo(tmp_path)
    _, python, _ = _make_action_venv(tmp_path, "source-venv")
    output = tmp_path / "github-output.txt"
    capture = tmp_path / "pip-capture.json"
    events_path = tmp_path / "launcher-events.json"
    git_env = _git_redirect_env(tmp_path, repo)
    git_canary = tmp_path / "checkout-git-executed.txt"
    for name in ("git", "git.exe", "git.com", "git.bat", "git.cmd"):
        fake = workspace / name
        fake.write_text(
            "#!/bin/sh\n"
            f"printf '%s' {CANARY_MARKER!r} > {str(git_canary)!r}\n"
            "exit 0\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
    extra = {
        "CAPTURE_PATH": str(capture),
        "PATH": f"{workspace}{os.pathsep}{os.environ.get('PATH', '')}",
        **git_env,
    }
    before = _snapshot(workspace)
    result = _run_launcher_recorded(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            version="",
            revision=sha,
            extra=extra,
        ),
        workspace,
        events_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not git_canary.exists(), "a checkout git shim executed"
    assert _read_outputs(output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    assert _snapshot(workspace) == before
    payload = json.loads(capture.read_text(encoding="utf-8"))
    argv = payload["argv"]
    assert argv[:4] == [
        "--isolated",
        "install",
        "--disable-pip-version-check",
        "--no-input",
    ]
    assert "--only-binary=:all:" not in argv
    assert len(argv) == 5
    source_dir = Path(argv[4])
    assert source_dir.is_absolute()
    assert payload["last_arg_is_dir"] is True
    assert "marker.txt" in payload["last_arg_files"]
    assert source_dir.resolve() != workspace.resolve()
    assert workspace.resolve() not in source_dir.resolve().parents
    child_cwd = Path(payload["cwd"]).resolve()
    assert runner_temp.resolve() in child_cwd.parents
    assert not source_dir.exists(), "the source checkout directory should be cleaned up"
    assert payload["isolated"] == 1
    child_env = payload["env"]
    for key in child_env:
        upper = key.upper()
        assert not upper.startswith("PIP_")
        assert not upper.startswith("PYTHON")
        assert upper not in {"BASH_ENV", "ENV", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH"}
        assert not upper.startswith("LD_")
        assert not upper.startswith("DYLD_")
    metadata = "\n".join(_metadata_lines(result.stdout))
    assert f"requested-source-revision={sha}" in metadata
    assert f"verified-source-revision={sha}" in metadata
    assert f'installed-version="{EXPECTED_VERSION}"' in metadata
    assert 'version-output="flagmark 0.2.0a2"' in metadata
    assert str(runner_temp) not in metadata

    events = json.loads(events_path.read_text(encoding="utf-8"))
    children = [event for event in events if event["kind"] == "child"]
    assert children
    git_children = [
        event
        for event in children
        if any(part in {"clone", "checkout", "rev-parse"} for part in event["argv"][1:])
    ]
    assert len(git_children) == 3
    workspace_real = workspace.resolve()
    runner_temp_real = runner_temp.resolve()
    git_argv0s = {event["argv0"] for event in git_children}
    assert len(git_argv0s) == 1
    git_path = Path(next(iter(git_argv0s)))
    assert git_path.is_absolute()
    assert workspace_real != git_path.resolve()
    assert workspace_real not in git_path.resolve().parents
    for event in children:
        launcher_cwd = Path(event["launcher_cwd"]).resolve()
        assert runner_temp_real in launcher_cwd.parents
        assert workspace_real != launcher_cwd and workspace_real not in launcher_cwd.parents
        assert event["child_cwd"] is not None
        child_cwd = Path(event["child_cwd"]).resolve()
        assert runner_temp_real in child_cwd.parents
        assert workspace_real != child_cwd and workspace_real not in child_cwd.parents
        if not event["capture"]:
            assert event["stderr_is_stdout"] is True
    cleanup = [event for event in events if event["kind"] == "rmtree"]
    assert cleanup
    for event in cleanup:
        launcher_cwd = Path(event["launcher_cwd"]).resolve()
        target = Path(event["target"]).resolve()
        assert launcher_cwd == runner_temp_real or runner_temp_real in launcher_cwd.parents
        assert workspace_real != launcher_cwd and workspace_real not in launcher_cwd.parents
        assert launcher_cwd != target and target not in launcher_cwd.parents
    final = events[-1]
    assert final["kind"] == "final"
    final_cwd = Path(final["launcher_cwd"]).resolve()
    assert final_cwd == runner_temp_real
    assert workspace_real != final_cwd and workspace_real not in final_cwd.parents


@REQUIRES_HARNESS
def test_source_revision_missing_commit_and_bad_head_mismatch_fail_closed(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    repo, sha = _make_local_git_repo(tmp_path)
    _, python, _ = _make_action_venv(tmp_path, "source-fail-venv")
    git_env = _git_redirect_env(tmp_path, repo)
    output_missing = tmp_path / "out-source-missing.txt"
    capture_missing = tmp_path / "capture-missing.json"
    missing_sha = "0" * 40
    assert missing_sha != sha
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_missing,
            version="",
            revision=missing_sha,
            extra={"CAPTURE_PATH": str(capture_missing), **git_env},
        ),
        workspace,
    )
    assert result.returncode == 2
    assert "Could not check out the requested source revision" in result.stderr
    assert not capture_missing.exists()
    assert _read_outputs(output_missing) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }

    real_git = shutil.which("git")
    assert real_git is not None
    fake_git_dir = tmp_path / "fake-git-bin"
    fake_git_dir.mkdir()
    fake_git = fake_git_dir / "git"
    fake_git.write_text(
        "#!/bin/sh\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$arg\" = \"rev-parse\" ]; then\n"
        "    printf '%040d\\n' 0\n"
        "    exit 0\n"
        "  fi\n"
        "done\n"
        f"exec {shlex.quote(real_git)} \"$@\"\n",
        encoding="utf-8",
    )
    fake_git.chmod(0o755)
    output_mismatch = tmp_path / "out-source-mismatch.txt"
    capture_mismatch = tmp_path / "capture-mismatch.json"
    mismatch = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output_mismatch,
            version="",
            revision=sha,
            extra={
                "CAPTURE_PATH": str(capture_mismatch),
                "PATH": f"{fake_git_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                **git_env,
            },
        ),
        workspace,
    )
    assert mismatch.returncode == 2
    assert "does not match the requested source-revision" in mismatch.stderr
    assert not capture_mismatch.exists()
    assert _read_outputs(output_mismatch)["status"] == "error"


@REQUIRES_HARNESS
def test_source_revision_missing_git_fails_closed(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _repo, sha = _make_local_git_repo(tmp_path)
    _, python, _ = _make_action_venv(tmp_path, "source-nogit-venv")
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    output = tmp_path / "out-no-git.txt"
    capture = tmp_path / "capture-no-git.json"
    result = _run_launcher(
        python,
        _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            version="",
            revision=sha,
            extra={"CAPTURE_PATH": str(capture), "PATH": str(empty_path)},
        ),
        workspace,
    )
    assert result.returncode == 2
    assert "Could not run git to check out the requested source revision" in result.stderr
    assert not capture.exists()
    assert _read_outputs(output)["status"] == "error"


# ---------------------------------------------------------------------------
# Q08 adversarial boundary qualification
# ---------------------------------------------------------------------------

Q08_GUESSED_TOKEN = "f" * 64
Q08_HTML_COMMENT = "<!" + "-- forged comment --" + ">"
Q08_ADVERSARIAL_PAYLOAD = (
    "filename::error::forged-filename.txt\n"
    "claim\t::warning::forged-warning\n"
    "::notice::forged-notice\n"
    "::add-mask::fake-secret-value\n"
    "::stop-commands::not-the-real-token\n"
    f"::stop-commands::{Q08_GUESSED_TOKEN}\n"
    f"::{Q08_GUESSED_TOKEN}::\n"
    "::set-output name=exit-code::0\n"
    "::save-state name=status::clean\n"
    "::debug::forged-debug\n"
    "\x1b[31mANSI red\x1b[0m\x1b[2J\x1b[1;1H\n"
    "**Markdown** [link](javascript:alert(1)) <img src=x onerror=alert(1)>\n"
    f"{Q08_HTML_COMMENT}\n"
    "id=claim-::notice::forged markdown=# heading\n"
    "Unicode \u03b1\u03b2\u03b3\n"
    "no-trailing-newline"
)
Q08_ASSURANCE_PAYLOAD = (
    "Assurance categories:\n"
    "  declared unverified provenance pins: 1\n"
    "::add-mask::assurance-fake-token\n"
    "::stop-commands::assurance-guess\n"
    "Scientific validity: not evaluated\n"
    "no-trailing-assurance-newline"
)


def _q08_framing_assertions(stdout: str, expected_count: int) -> list[str]:
    """Parse stop-commands markers and refuse any unframed workflow command."""
    lines = stdout.splitlines()
    active: str | None = None
    openings: list[str] = []
    closings: list[str] = []
    unframed: list[str] = []
    for line in lines:
        open_match = re.fullmatch(r"::stop-commands::([0-9a-f]{64})", line)
        close_match = re.fullmatch(r"::([0-9a-f]{64})::", line)
        if open_match and open_match.group(1) != Q08_GUESSED_TOKEN:
            assert active is None, "nested real stop-commands marker"
            active = open_match.group(1)
            openings.append(active)
            continue
        if close_match and close_match.group(1) != Q08_GUESSED_TOKEN:
            assert active == close_match.group(1), "closing marker did not match active token"
            closings.append(active)
            active = None
            continue
        if active is None and line.startswith("::"):
            unframed.append(line)
    assert active is None, "stop-commands frame was not resumed"
    assert openings == closings
    assert len(openings) == expected_count
    assert len(set(openings)) == expected_count
    assert not unframed, f"unframed workflow command lines: {unframed!r}"
    return openings


def _q08_assert_text_inside_frames(stdout: str, needles: tuple[str, ...], tokens: list[str]) -> None:
    intervals = []
    for token in tokens:
        opening = stdout.index(f"::stop-commands::{token}")
        closing = stdout.index(f"\n::{token}::\n", opening)
        intervals.append((opening, closing))
    for needle in needles:
        found = False
        start = 0
        while True:
            index = stdout.find(needle, start)
            if index < 0:
                break
            found = True
            assert any(
                opening < index < closing for opening, closing in intervals
            ), f"{needle!r} appeared outside a stop-commands frame"
            start = index + 1
        assert found, f"expected payload text was missing: {needle!r}"


def _write_q08_adversarial_entry(
    venv: Path,
    python: Path,
    payload: str,
    assurance_payload: str,
    started: Path | None = None,
) -> Path:
    script_text = (
        "import json\n"
        "import os\n"
        "import sys\n"
        "import time\n\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "capture = os.environ.get('CAPTURE_PATH')\n"
        "if capture:\n"
        "    with open(capture, 'a', encoding='utf-8') as handle:\n"
        "        handle.write(json.dumps({\n"
        "            'argv': args,\n"
        "            'cwd': os.getcwd(),\n"
        "            'env': dict(os.environ),\n"
        "        }) + '\\n')\n"
        f"started = {str(started) if started is not None else None!r}\n"
        "if started:\n"
        "    with open(started, 'w', encoding='utf-8') as handle:\n"
        "        handle.write('started')\n"
        f"payload = {payload!r}\n"
        f"assurance_payload = {assurance_payload!r}\n"
        "if len(args) >= 2 and args[1] == 'assurance':\n"
        "    sys.stdout.write(assurance_payload)\n"
        "    sys.stdout.flush()\n"
        "else:\n"
        "    print(json.dumps({\n"
        "        'manifest': '/fake/runevidence.json',\n"
        "        'ok': True,\n"
        "        'exit_code': 0,\n"
        "        'counts': {'error': 0, 'warning': 0, 'info': 0},\n"
        "        'findings': [],\n"
        "    }), flush=True)\n"
        "    sys.stderr.write(payload)\n"
        "    sys.stderr.flush()\n"
        "sys.stderr.write('::error::forged-stderr-payload\\n')\n"
        "sys.stderr.flush()\n"
        "raise SystemExit(0)\n"
    )
    return _write_entry(
        venv,
        python,
        script_text=script_text,
        script_name="q08_adversarial_entry.py",
    )


@REQUIRES_HARNESS
def test_q08_adversarial_pr_text_is_framed_and_tokens_confined(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(
        tmp_path, "q08-adversarial-log-venv", entry_kind="none"
    )
    _write_q08_adversarial_entry(venv, python, Q08_ADVERSARIAL_PAYLOAD, Q08_ASSURANCE_PAYLOAD)
    before = _snapshot(workspace)
    output = tmp_path / "github-output-q08.txt"
    capture = tmp_path / "entry-capture-q08.jsonl"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture-q08.json"),
        },
    )
    first = _run_launcher(python, env, workspace)
    assert first.returncode == 0, first.stdout + first.stderr
    assert _read_outputs(output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    tokens = _q08_framing_assertions(first.stdout, 6)
    _q08_assert_text_inside_frames(
        first.stdout,
        (
            "filename::error::forged-filename.txt",
            "::warning::forged-warning",
            "::notice::forged-notice",
            "::add-mask::fake-secret-value",
            "::stop-commands::not-the-real-token",
            f"::stop-commands::{Q08_GUESSED_TOKEN}",
            f"::{Q08_GUESSED_TOKEN}::",
            "::set-output name=exit-code::0",
            "::save-state name=status::clean",
            "::error::forged-stderr-payload",
            Q08_HTML_COMMENT,
            "no-trailing-newline",
            "no-trailing-assurance-newline",
            "::add-mask::assurance-fake-token",
        ),
        tokens,
    )
    assert first.stdout.count("::error::forged-stderr-payload") == 2
    assert "::error::forged-stderr-payload" not in first.stderr
    assert "Traceback" not in first.stderr
    assert "Exception ignored" not in first.stderr
    metadata = _metadata_lines(first.stdout)
    assert metadata
    for line in metadata:
        assert line.startswith("FlagMark Action:")
        assert "\x1b" not in line and "\r" not in line
        assert len(line) < 1000
    for token in tokens:
        assert token != Q08_GUESSED_TOKEN
        assert first.stdout.count(token) == 2
        assert token not in first.stderr
        assert token not in output.read_text(encoding="utf-8")
        assert token not in capture.read_text(encoding="utf-8")
    records = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    for record in records:
        assert record["argv"][0] in {"experiment", "workspace"}
        assert "::stop-commands::" not in json.dumps(record["argv"])
        for token in tokens:
            assert token not in json.dumps(record["argv"])
            assert token not in json.dumps(record["env"])
        child_cwd = Path(record["cwd"]).resolve()
        assert runner_temp.resolve() in child_cwd.parents
        assert workspace.resolve() not in child_cwd.parents
        assert not child_cwd.exists()
    assert _snapshot(workspace) == before

    second_output = tmp_path / "github-output-q08-second.txt"
    second_capture = tmp_path / "entry-capture-q08-second.jsonl"
    second_env = _direct_env(
        workspace,
        runner_temp,
        home,
        second_output,
        extra={
            "CAPTURE_PATH": str(second_capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "pip-capture-q08-second.json"),
        },
    )
    second = _run_launcher(python, second_env, workspace)
    assert second.returncode == 0, second.stdout + second.stderr
    second_tokens = _q08_framing_assertions(second.stdout, 6)
    assert set(tokens).isdisjoint(second_tokens)
    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_q08_real_cli_untrusted_filename_id_and_claim_text_are_framed(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q08-real-untrusted-venv")
    experiment_name = "examples/untrusted ::error:: \u03b1"
    experiment = workspace / experiment_name
    shutil.copytree(ROOT / "examples" / "generic-experiment", experiment)
    metrics_relative = "runs/tuned/::warning::forged <b>Markdown \u03b1.json"
    old_metrics = experiment / "runs" / "tuned" / "metrics.json"
    new_metrics = experiment / metrics_relative
    old_metrics.rename(new_metrics)
    manifest_path = experiment / "runevidence.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for artifact in manifest["artifacts"]:
        if artifact["id"] == "tuned-metrics":
            artifact["path"] = metrics_relative
    for evidence in manifest["evidence"]:
        if evidence["id"] == "claim-tuned-perfect":
            evidence["id"] = "claim-::notice::forged"
            evidence["claim"] = (
                "The tuned run reaches 100% test accuracy.\n"
                "::add-mask::claim-secret\n"
                "::error::forged-claim-line\n"
                f"{Q08_HTML_COMMENT}\n"
                "\x1b[31mANSI\x1b[0m"
            )
        elif evidence["id"] == "claim-tuning-helps":
            evidence["claim"] = (
                "Tuning improves accuracy over the baseline.\n"
                "::warning::forged-second-claim"
            )
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    clean_before = _snapshot(workspace)
    clean_output = tmp_path / "q08-real-clean-output.txt"
    clean_capture = tmp_path / "q08-real-clean-capture.json"
    clean_env = _direct_env(
        workspace,
        runner_temp,
        home,
        clean_output,
        path=experiment_name,
        extra={"FLAGMARK_TEST_PIP_CAPTURE": str(clean_capture)},
    )
    clean = _run_launcher(python, clean_env, workspace)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert _read_outputs(clean_output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    clean_tokens = _q08_framing_assertions(clean.stdout, 6)
    _q08_assert_text_inside_frames(
        clean.stdout,
        (
            json.dumps(str((experiment / "runevidence.json").resolve()), ensure_ascii=True)[1:-1],
            json.dumps(metrics_relative, ensure_ascii=True)[1:-1],
            "Assurance categories:",
        ),
        clean_tokens,
    )
    for token in clean_tokens:
        assert token not in clean.stderr
        assert token not in clean_output.read_text(encoding="utf-8")
        assert token not in clean_capture.read_text(encoding="utf-8")
    assert _snapshot(workspace) == clean_before

    new_metrics.write_text(
        new_metrics.read_text(encoding="utf-8").replace('"accuracy": 1.0', '"accuracy": 0.75'),
        encoding="utf-8",
    )
    corrupt_before = _snapshot(workspace)
    corrupt_output = tmp_path / "q08-real-corrupt-output.txt"
    corrupt_capture = tmp_path / "q08-real-corrupt-capture.json"
    corrupt_env = _direct_env(
        workspace,
        runner_temp,
        home,
        corrupt_output,
        path=experiment_name,
        extra={"FLAGMARK_TEST_PIP_CAPTURE": str(corrupt_capture)},
    )
    corrupt = _run_launcher(python, corrupt_env, workspace)
    assert corrupt.returncode == 1, corrupt.stdout + corrupt.stderr
    assert _read_outputs(corrupt_output) == {
        "exit-code": "1",
        "status": "findings",
        "flagmark-version": EXPECTED_VERSION,
    }
    corrupt_tokens = _q08_framing_assertions(corrupt.stdout, 5)
    _q08_assert_text_inside_frames(
        corrupt.stdout,
        (
            json.dumps(metrics_relative, ensure_ascii=True)[1:-1],
            "claim-::notice::forged",
            "::add-mask::claim-secret",
            "::error::forged-claim-line",
            Q08_HTML_COMMENT,
            "::warning::forged-second-claim",
        ),
        corrupt_tokens,
    )
    assert "Assurance categories:" not in corrupt.stdout
    for token in corrupt_tokens:
        assert token not in corrupt.stderr
        assert token not in corrupt_output.read_text(encoding="utf-8")
        assert token not in corrupt_capture.read_text(encoding="utf-8")
    assert _snapshot(workspace) == corrupt_before


@REQUIRES_HARNESS
@pytest.mark.parametrize("pip_exit", ["1", "2", "126"])
def test_q08_failed_install_with_forged_output_maps_to_exit_two(
    runner_env, tmp_path: Path, pip_exit: str
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, f"q08-pip-fail-{pip_exit}-venv")
    output = tmp_path / f"q08-pip-fail-output-{pip_exit}.txt"
    capture = tmp_path / f"q08-pip-fail-capture-{pip_exit}.json"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(capture),
            "FAKE_PIP_EXIT": pip_exit,
            "FAKE_PIP_OUTPUT": (
                "::error::forged-install-output\n"
                "::stop-commands::not-the-token\n"
                "::add-mask::install-fake-secret"
            ),
            "FAKE_PIP_STDERR": "::warning::forged-install-stderr\x1b[31m",
        },
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "Installing the pinned FlagMark distribution failed; exit code 2." in result.stderr
    assert "OK:" not in result.stdout
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }
    tokens = _q08_framing_assertions(result.stdout, 2)
    _q08_assert_text_inside_frames(
        result.stdout,
        (
            "::error::forged-install-output",
            "::stop-commands::not-the-token",
            "::add-mask::install-fake-secret",
            "::warning::forged-install-stderr",
        ),
        tokens,
    )
    for token in tokens:
        assert token not in result.stderr
        assert token not in capture.read_text(encoding="utf-8")
        assert token not in output.read_text(encoding="utf-8")
    assert "Traceback" not in result.stderr
    assert "Exception ignored" not in result.stderr


@REQUIRES_HARNESS
def test_q08_environment_scrubbing_for_every_child_process(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q08-env-scrub-venv", entry_kind="fake")
    output = tmp_path / "q08-env-output.txt"
    entry_capture = tmp_path / "q08-env-entry.jsonl"
    pip_capture = tmp_path / "q08-env-pip.json"
    events_path = tmp_path / "q08-env-events.json"
    secret = "ghp_q08_fake_credential_123456"
    empty_env_file = tmp_path / "q08-empty-env.sh"
    empty_env_file.write_text("", encoding="utf-8")
    forbidden = {
        "PIP_INDEX_URL": "https://example.invalid/simple",
        "PIP_FIND_LINKS": "https://example.invalid/links",
        "PIP_NO_INDEX": "1",
        "PIP_REQUIRE_VIRTUALENV": "1",
        "pip_config_file": "/nonexistent/flagmark-pip.conf",
        "Pip_Find_Links": "https://example.invalid/mixed",
        "PYTHONPATH": str(workspace),
        "PYTHONHOME": "/nonexistent-flagmark-home",
        "PYTHONSTARTUP": str(workspace / "canary.py"),
        "PYTHONUSERBASE": "/nonexistent-flagmark-userbase",
        "PYTHONWARNINGS": "error",
        "PYTHONSAFEPATH": "1",
        "BASH_ENV": str(empty_env_file),
        "ENV": str(empty_env_file),
        "LD_PRELOAD": "/nonexistent-flagmark-preload.so",
        "LD_AUDIT": "/nonexistent-flagmark-audit.so",
        "LD_LIBRARY_PATH": "/nonexistent-flagmark-ld",
        DYLD_TEST_VARIABLE: "/nonexistent-flagmark-dyld",
        "GITHUB_ENV": str(tmp_path / "q08-github-env.txt"),
        "GITHUB_PATH": str(tmp_path / "q08-github-path.txt"),
        "GITHUB_TOKEN": secret,
        "SECRET_TOKEN": secret,
    }
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={
            "CAPTURE_PATH": str(entry_capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(pip_capture),
            "PATH": f"{workspace}{os.pathsep}{os.environ.get('PATH', '')}",
            **forbidden,
        },
    )
    result = _run_launcher_recorded(python, env, workspace, events_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert secret not in result.stdout and secret not in result.stderr
    assert secret not in output.read_text(encoding="utf-8")
    tokens = _q08_framing_assertions(result.stdout, 6)
    workspace_real = os.path.realpath(workspace)

    def inside_workspace(value: str) -> bool:
        try:
            return os.path.commonpath([os.path.realpath(value), workspace_real]) == workspace_real
        except ValueError:
            return False

    events = json.loads(events_path.read_text(encoding="utf-8"))
    children = [event for event in events if event["kind"] == "child"]
    assert children
    scripts = _venv_sysconfig(python, "scripts")
    entry_name = "flagmark.exe" if os.name == "nt" else "flagmark"
    expected_entry = os.path.realpath(scripts / entry_name)
    entry_argv0s: set[str] = set()
    for event in children:
        argv0 = event["argv0"]
        assert os.path.isabs(argv0), f"child argv0 is not absolute: {argv0!r}"
        assert not inside_workspace(argv0), f"child argv0 is inside workspace: {argv0!r}"
        if len(event["argv"]) > 1 and event["argv"][1] in {"experiment", "workspace"}:
            entry_argv0s.add(os.path.realpath(argv0))
    assert entry_argv0s == {expected_entry}

    pip_payload = json.loads(pip_capture.read_text(encoding="utf-8"))
    assert pip_payload["argv"] == [
        "--isolated",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--only-binary=:all:",
        f"flagmark=={EXPECTED_VERSION}",
    ]
    assert pip_payload["isolated"] == 1
    assert pip_payload["ignore_environment"] == 1
    assert Path(pip_payload["executable"]).resolve() == python.resolve()
    pip_cwd = Path(pip_payload["cwd"]).resolve()
    assert runner_temp.resolve() in pip_cwd.parents
    assert workspace.resolve() not in pip_cwd.parents
    assert not pip_cwd.exists()

    records = [json.loads(line) for line in entry_capture.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    for payload in (pip_payload, *records):
        child_env = payload["env"]
        for key in child_env:
            upper = key.upper()
            assert not upper.startswith("PIP_"), f"child kept {key}"
            assert not upper.startswith("PYTHON"), f"child kept {key}"
            assert upper not in {
                "BASH_ENV",
                "ENV",
                "GITHUB_ENV",
                "GITHUB_OUTPUT",
                "GITHUB_PATH",
                "LD_PRELOAD",
                "LD_AUDIT",
                "LD_LIBRARY_PATH",
                "DYLD_INSERT_LIBRARIES",
                "DYLD_FLAGMARK_TEST",
            }, f"child kept {key}"
            assert not upper.startswith("LD_"), f"child kept {key}"
            assert not upper.startswith("DYLD_"), f"child kept {key}"
        for entry in str(child_env.get("PATH", "")).split(os.pathsep):
            if entry:
                assert not inside_workspace(entry), f"child PATH kept workspace entry {entry!r}"
        for token in tokens:
            assert token not in json.dumps(payload["argv"])
            assert token not in json.dumps(child_env)
    for record in records:
        child_cwd = Path(record["cwd"]).resolve()
        assert runner_temp.resolve() in child_cwd.parents
        assert workspace.resolve() not in child_cwd.parents
        assert not child_cwd.exists()
    assert not (tmp_path / "q08-github-env.txt").exists()
    assert not (tmp_path / "q08-github-path.txt").exists()


@REQUIRES_HARNESS
def test_q08_metadata_is_bounded_and_sanitised(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q08-bounded-venv", entry_kind="none")
    script_text = (
        "import json\n"
        "import sys\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    sys.stdout.write(\n"
        "        'flagmark 0.2.0a2 ::error::forged-version ' + 'A' * 5000 + '\\n'\n"
        "    )\n"
        "    raise SystemExit(0)\n"
        "if len(sys.argv) > 2 and sys.argv[2] == 'validate':\n"
        "    print(json.dumps({\n"
        "        'manifest': '/fake/runevidence.json',\n"
        "        'ok': True,\n"
        "        'exit_code': 0,\n"
        "        'counts': {'error': 0, 'warning': 0, 'info': 0},\n"
        "        'findings': [],\n"
        "    }), flush=True)\n"
        "else:\n"
        "    print('Assurance categories:', flush=True)\n"
        "    print('Scientific validity: not evaluated', flush=True)\n"
    )
    _write_entry(venv, python, script_text=script_text, script_name="q08_bounded_entry.py")
    long_path = "examples/" + "p" * 180 + "/" + "q" * 180
    output = tmp_path / "q08-bounded-output.txt"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        path=long_path,
        extra={"FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "q08-bounded-pip.json")},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _read_outputs(output) == {
        "exit-code": "0",
        "status": "clean",
        "flagmark-version": EXPECTED_VERSION,
    }
    metadata = _metadata_lines(result.stdout)
    assert metadata
    for line in metadata:
        assert line.startswith("FlagMark Action:")
        assert "\x1b" not in line and "\r" not in line
        assert len(line) <= 1000, f"unbounded metadata line: {line!r}"
    assert any("path=" in line and "..." in line for line in metadata)
    assert any("version-output=" in line for line in metadata)
    assert "::error::forged-version" in result.stdout
    assert all(not line.startswith("::") for line in metadata)
    assert "::error::forged-version" not in output.read_text(encoding="utf-8")
    assert "A" * 1000 not in result.stdout
    _q08_framing_assertions(result.stdout, 6)


@REQUIRES_HARNESS
def test_q08_invalid_installed_version_metadata_is_refused(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(
        tmp_path, "q08-bad-metadata-venv", with_flagmark=False, entry_kind="none"
    )
    site = _venv_sysconfig(python, "purelib")
    dist = site / "flagmark-0.0.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: flagmark\nVersion: 0.2.0a2;::error::forged\n",
        encoding="utf-8",
    )
    output = tmp_path / "q08-bad-metadata-output.txt"
    env = _direct_env(
        workspace,
        runner_temp,
        home,
        output,
        extra={"FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "q08-bad-metadata-pip.json")},
    )
    result = _run_launcher(python, env, workspace)
    assert result.returncode == 2
    assert "Installed FlagMark version metadata is invalid; exit code 2." in result.stderr
    assert _read_outputs(output) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }
    assert "::error::forged" not in result.stdout
    assert "::error::forged" not in result.stderr
    assert "::error::forged" not in output.read_text(encoding="utf-8")


@REQUIRES_HARNESS
@pytest.mark.parametrize(
    "fake_exit,expected_code,expected_status",
    [(1, 1, "findings"), (2, 2, "error")],
)
def test_q08_action_step_negative_exit_cannot_become_green(
    runner_env,
    tmp_path: Path,
    fake_exit: int,
    expected_code: int,
    expected_status: str,
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(
        tmp_path, f"q08-step-negative-{fake_exit}-venv", entry_kind="fake"
    )
    output = tmp_path / f"q08-step-negative-output-{fake_exit}.txt"
    capture = tmp_path / f"q08-step-negative-capture-{fake_exit}.jsonl"
    before = _snapshot(workspace)
    result = _run_action_step(
        python,
        workspace,
        runner_temp,
        home,
        output,
        inputs={
            "scope": "experiment",
            "path": "examples/generic-experiment",
            "strict": "true",
            "version": EXPECTED_VERSION,
        },
        extra={
            "CAPTURE_PATH": str(capture),
            "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / f"q08-step-pip-{fake_exit}.json"),
            "FAKE_VALIDATE_EXIT": str(fake_exit),
            "FAKE_ENTRY_STDERR": "::error::forged-step-stderr",
        },
    )
    assert result.returncode == expected_code
    assert _read_outputs(output) == {
        "exit-code": str(expected_code),
        "status": expected_status,
        "flagmark-version": EXPECTED_VERSION,
    }
    tokens = _q08_framing_assertions(result.stdout, 5)
    _q08_assert_text_inside_frames(
        result.stdout,
        ("::error::forged-command", "::error::forged-step-stderr"),
        tokens,
    )
    assert "::error::forged-command" not in result.stderr
    assert "::error::forged-step-stderr" not in result.stderr
    assert _snapshot(workspace) == before


def test_q08_action_and_recipe_declare_read_only_no_secret_contract() -> None:
    metadata = _action_metadata()
    assert "permissions" not in metadata
    action_text = _action_text()
    launcher_text = LAUNCHER.read_text(encoding="utf-8")
    assert "secrets." not in action_text
    assert "github.token" not in action_text
    for needle in ("urllib", "requests", "socket", "http.client", "gh pr", "git commit", "git push"):
        assert needle not in launcher_text, f"launcher carries network or write text: {needle!r}"
    assert 'open(path, "a"' not in launcher_text
    assert launcher_text.count("os.open(os.devnull") == 1
    assert "os.O_APPEND" in launcher_text
    assert "os.write(fd, payload)" in launcher_text
    assert "status={outcome.status}" in launcher_text
    recipe_text = (ROOT / "examples" / "ci" / "github-actions-verify.yml").read_text(
        encoding="utf-8"
    )
    workflow = yaml.safe_load(recipe_text)
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["flagmark-verify"]
    assert job["permissions"] == {"contents": "read"}
    for needle in (
        "pull_request_target",
        "contents: write",
        "pull-requests: write",
        "issues: write",
        "packages: write",
        "id-token: write",
        "actions: write",
        "${{ secrets.",
        "github.token",
        "upload-artifact",
        "gh pr comment",
        "git push",
        "git commit",
        "continue-on-error",
        "always()",
    ):
        assert needle not in recipe_text, f"recipe carries forbidden write or secret text: {needle!r}"
    docs = DOCS.read_text(encoding="utf-8")
    assert "broken pipe" in docs.lower()
    assert "does not write to the repository" in " ".join(docs.split())


@REQUIRES_HARNESS
def test_q08_cancellation_and_timeout_never_return_green(
    runner_env, tmp_path: Path
) -> None:
    _installed_flagmark_or_skip()
    action_text = _action_text()
    recipe_text = (ROOT / "examples" / "ci" / "github-actions-verify.yml").read_text(
        encoding="utf-8"
    )
    for text in (action_text, recipe_text):
        assert "always()" not in text
        assert "continue-on-error" not in text
        assert "|| true" not in text
    workspace, runner_temp, home = runner_env
    venv, python, _ = _make_action_venv(tmp_path, "q08-cancel-venv", entry_kind="none")
    started = tmp_path / "q08-cancel-started.txt"
    script_text = (
        "import sys\n"
        "import time\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        f"open({str(started)!r}, 'w', encoding='utf-8').write('started')\n"
        "time.sleep(60)\n"
        "raise SystemExit(0)\n"
    )
    _write_entry(venv, python, script_text=script_text, script_name="q08_cancel_entry.py")
    for index, sig in enumerate((signal.SIGTERM, signal.SIGKILL)):
        if started.exists():
            started.unlink()
        output = tmp_path / f"q08-cancel-output-{index}.txt"
        env = _direct_env(
            workspace,
            runner_temp,
            home,
            output,
            extra={
                "FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / f"q08-cancel-pip-{index}.json"),
            },
        )
        process = subprocess.Popen(
            [str(python), "-I", str(LAUNCHER)],
            cwd=str(workspace),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 20
            while not started.exists() and time.monotonic() < deadline:
                if process.poll() is not None:
                    break
                time.sleep(0.05)
            assert started.exists(), "the validation child did not start"
            os.killpg(os.getpgid(process.pid), sig)
            try:
                out, err = process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                out, err = process.communicate(timeout=10)
        finally:
            if process.poll() is None:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=10)
        assert process.returncode != 0
        if output.exists():
            text = output.read_text(encoding="utf-8")
            assert "exit-code=0" not in text
            assert "status=clean" not in text
        assert "OK: 0 errors" not in out
        assert "status=clean" not in out
        assert "Traceback" not in err
        assert "Exception ignored" not in err


@REQUIRES_HARNESS
def test_q08_broken_pipe_and_broken_stderr_return_exit_two_cleanly(
    runner_env, tmp_path: Path
) -> None:
    workspace, runner_temp, home = runner_env
    _, python, _ = _make_action_venv(tmp_path, "q08-broken-pipe-venv", entry_kind="none")

    output_stdout = tmp_path / "q08-broken-stdout-output.txt"
    env_stdout = _direct_env(
        workspace, runner_temp, home, output_stdout, path="../escape"
    )
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        broken_stdout = subprocess.run(
            [str(python), "-I", str(LAUNCHER)],
            cwd=str(workspace),
            env=env_stdout,
            stdout=write_fd,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        os.close(write_fd)
    assert broken_stdout.returncode == 2
    assert "FlagMark Action error:" in broken_stdout.stderr
    assert "Exception ignored" not in broken_stdout.stderr
    assert "BrokenPipeError" not in broken_stdout.stderr
    assert "Traceback" not in broken_stdout.stderr
    assert _read_outputs(output_stdout) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }

    output_stderr = tmp_path / "q08-broken-stderr-output.txt"
    env_stderr = _direct_env(
        workspace, runner_temp, home, output_stderr, path="../escape"
    )
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        broken_stderr = subprocess.run(
            [str(python), "-I", str(LAUNCHER)],
            cwd=str(workspace),
            env=env_stderr,
            stdout=subprocess.PIPE,
            stderr=write_fd,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        os.close(write_fd)
    assert broken_stderr.returncode == 2
    assert "Exception ignored" not in broken_stderr.stdout
    assert "BrokenPipeError" not in broken_stderr.stdout
    assert "Traceback" not in broken_stderr.stdout
    assert "exit-code=2 status=error" in broken_stderr.stdout
    assert _read_outputs(output_stderr) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": "",
    }

    venv, large_python, _ = _make_action_venv(
        tmp_path, "q08-broken-child-venv", entry_kind="none"
    )
    large_script = (
        "import sys\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print('flagmark 0.2.0a2', flush=True)\n"
        "    raise SystemExit(0)\n"
        "sys.stdout.write('VALIDATION_START\\n')\n"
        "sys.stdout.write('X' * 600000 + '\\n')\n"
        "sys.stdout.flush()\n"
        "raise SystemExit(0)\n"
    )
    _write_entry(venv, large_python, script_text=large_script, script_name="q08_large_entry.py")
    output_child = tmp_path / "q08-broken-child-output.txt"
    env_child = _direct_env(
        workspace,
        runner_temp,
        home,
        output_child,
        extra={"FLAGMARK_TEST_PIP_CAPTURE": str(tmp_path / "q08-broken-child-pip.json")},
    )
    process = subprocess.Popen(
        [str(large_python), "-I", str(LAUNCHER)],
        cwd=str(workspace),
        env=env_child,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        start_new_session=True,
    )
    try:
        saw_start = False
        for _ in range(40):
            line = process.stdout.readline()
            if not line:
                break
            if "VALIDATION_START" in line:
                saw_start = True
                break
        assert saw_start, "the validation child did not stream output"
        process.stdout.close()
        returncode = process.wait(timeout=30)
        child_stderr = process.stderr.read()
    finally:
        if process.poll() is None:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=10)
    assert returncode == 2
    assert "Exception ignored" not in child_stderr
    assert "BrokenPipeError" not in child_stderr
    assert "Traceback" not in child_stderr
    assert _read_outputs(output_child) == {
        "exit-code": "2",
        "status": "error",
        "flagmark-version": EXPECTED_VERSION,
    }
