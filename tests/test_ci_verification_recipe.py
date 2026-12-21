"""Contract and controlled-harness tests for the copy-paste CI recipe.

The shipped recipe is an example workflow under ``examples/ci``, not an active
workflow under ``.github/workflows``. These nodes pin its workflow shape and
security text, check the matching documentation, and execute the extracted
recipe steps in a controlled local harness with a real installed FlagMark, a
fake entry point for wrapper edge cases, and a fake pip module for install
child isolation. Local ``act`` is not assumed; the harness runs the same bash
programs with a synthetic GitHub runner environment and asserts that no
checkout byte changes and no canary fixture executes.

The runtime harness runs on POSIX with bash. Workflow shape and text tests
still run everywhere PyYAML is available.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import sysconfig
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
RECIPE = ROOT / "examples" / "ci" / "github-actions-verify.yml"
DOCS = ROOT / "docs" / "ci-verification.md"
README = ROOT / "README.md"
PUBLIC_TEXT = ROOT / "scripts" / "check_public_text.py"

EXPECTED_VERSION = "0.2.0a2"
VERSION_RE = r"^[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?$"
CHECKOUT_SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
SETUP_PYTHON_SHA = "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"
CHECKOUT_USES = f"actions/checkout@{CHECKOUT_SHA}"
SETUP_PYTHON_USES = f"actions/setup-python@{SETUP_PYTHON_SHA}"

PYTHON_BIN_ENV = {"PYTHON_BIN": "${{ steps.python.outputs.python-path }}"}
JOB_ENV_KEYS = {"FLAGMARK_VERSION", "FLAGMARK_SCOPE", "FLAGMARK_PATH"}

CHECKOUT_STEP = {
    "name": "Check out the repository",
    "uses": CHECKOUT_USES,
    "with": {"persist-credentials": False},
}
SETUP_PYTHON_STEP = {
    "name": "Set up Python",
    "id": "python",
    "uses": SETUP_PYTHON_USES,
    "with": {"python-version": "3.12"},
}
INSTALL_STEP_NAME = "Install pinned FlagMark in an isolated directory"
VALIDATE_STEP_NAME = "Validate the recorded evidence with pinned FlagMark"
ASSURANCE_STEP_NAME = "Report experiment assurance diagnostic"
ASSURANCE_IF = "success() && env.FLAGMARK_SCOPE == 'experiment'"

HAS_POSIX_BASH = os.name == "posix" and shutil.which("bash") is not None
REQUIRES_HARNESS = pytest.mark.skipif(
    not HAS_POSIX_BASH,
    reason="the local recipe harness executes the POSIX bash recipe step",
)
# macOS dyld acts on DYLD_INSERT_LIBRARIES before the wrapper starts and
# refuses the missing test library, so use an inert DYLD_* name there. The
# child environment scrub removes either name.
DYLD_TEST_VARIABLE = (
    "DYLD_FLAGMARK_TEST" if sys.platform == "darwin" else "DYLD_INSERT_LIBRARIES"
)

CANARY_MARKER = "fixture-executed"


def _recipe_text() -> str:
    return RECIPE.read_text(encoding="utf-8")


def _recipe_workflow() -> dict:
    data = yaml.safe_load(_recipe_text())
    assert isinstance(data, dict)
    return data


def _recipe_job(workflow: dict) -> dict:
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and set(jobs) == {"flagmark-verify"}
    job = jobs["flagmark-verify"]
    assert isinstance(job, dict)
    return job


def _trigger_key(workflow: dict) -> object:
    keys = [key for key in (True, "on") if key in workflow]
    assert len(keys) == 1, f"workflow has no single trigger key: {sorted(map(repr, workflow))}"
    return keys[0]


def _adapter_step_problems(step: object) -> list[str]:
    """Problems in one optional exact-pinned adapter install step."""
    problems: list[str] = []
    if not isinstance(step, dict):
        return ["adapter step is not a mapping"]
    if set(step) != {"name", "shell", "env", "run"}:
        problems.append(f"adapter step keys are not the reviewed set: {sorted(step)}")
    if step.get("shell") != "bash":
        problems.append("adapter step does not set shell: bash")
    if step.get("env") != PYTHON_BIN_ENV:
        problems.append("adapter step env is not the single setup-python mapping")
    name = step.get("name")
    if not isinstance(name, str) or not name.startswith("Install pinned flagmark-"):
        problems.append("adapter step name does not name an exact-pinned flagmark adapter")
    run = step.get("run")
    if not isinstance(run, str):
        return problems + ["adapter step run is not a string"]
    required = (
        "set +x",
        "set -euo pipefail",
        '"$PYTHON_BIN" -I -',
        'FLAGMARK_VERSION',
        '"-I"',
        '"-m"',
        '"pip"',
        '"--isolated"',
        '"install"',
        '"--disable-pip-version-check"',
        '"--no-input"',
        '"--only-binary=:all:"',
        'f"flagmark-mlflow=={version}"',
        '"PIP_"',
        '"PYTHON"',
        '"BASH_ENV"',
        '"LD_"',
        '"DYLD_"',
        'tempfile.mkdtemp',
        'RUNNER_TEMP',
        'GITHUB_WORKSPACE',
        'completed.returncode != 0',
        'exit code 2',
    )
    for needle in required:
        if needle not in run:
            problems.append(f"adapter step run is missing {needle!r}")
    forbidden = (
        "continue-on-error",
        "--extra-index-url",
        "--find-links",
        "--upgrade",
        "--pre",
        "@main",
        "requirements",
        "http://",
        "https://",
        "git+",
        "flagmark>=",
        "flagmark~=",
    )
    for needle in forbidden:
        if needle in run:
            problems.append(f"adapter step run contains forbidden {needle!r}")
    return problems


def _shape_problems(workflow: object, job: object) -> list[str]:
    """Structural problems in the dedicated verification job contract."""
    problems: list[str] = []
    if not isinstance(workflow, dict) or not isinstance(job, dict):
        return ["workflow or job is not a mapping"]
    keys = [key for key in (True, "on") if key in workflow]
    if len(keys) != 1:
        problems.append("workflow has no single trigger key")
    else:
        triggers = workflow[keys[0]]
        if not isinstance(triggers, dict) or set(triggers) != {"pull_request"}:
            problems.append(f"trigger set is not pull_request only: {triggers!r}")
        elif triggers["pull_request"] not in (None, {}):
            problems.append(f"pull_request carries a filter: {triggers['pull_request']!r}")
    allowed_top = {"name", "permissions", "jobs"}
    extra_top = {key for key in workflow if key not in allowed_top and key not in (True, "on")}
    if extra_top:
        problems.append(f"unexpected top-level keys: {sorted(map(str, extra_top))}")
    if workflow.get("permissions") != {"contents": "read"}:
        problems.append(f"top-level permissions are not contents: read: {workflow.get('permissions')!r}")
    if "env" in workflow or "defaults" in workflow:
        problems.append("workflow carries a top-level env or defaults block")

    allowed_job = {"name", "runs-on", "timeout-minutes", "permissions", "env", "steps"}
    extra_job = set(job) - allowed_job
    if extra_job:
        problems.append(f"unexpected job keys: {sorted(extra_job)}")
    if "defaults" in job or "container" in job:
        problems.append("job carries defaults or container")
    if job.get("runs-on") not in {"ubuntu-latest", "windows-latest"}:
        problems.append(f"unexpected runs-on: {job.get('runs-on')!r}")
    if job.get("timeout-minutes") != 10:
        problems.append(f"timeout-minutes is not 10: {job.get('timeout-minutes')!r}")
    if job.get("permissions") != {"contents": "read"}:
        problems.append(f"job permissions are not contents: read: {job.get('permissions')!r}")

    env = job.get("env")
    if not isinstance(env, dict) or set(env) != JOB_ENV_KEYS:
        problems.append(f"job env is not the FLAGMARK_* allowlist: {env!r}")
    else:
        version = env.get("FLAGMARK_VERSION")
        if not isinstance(version, str) or not re.fullmatch(VERSION_RE, version):
            problems.append(f"FLAGMARK_VERSION is not an exact version pin: {version!r}")
        if env.get("FLAGMARK_SCOPE") not in {"experiment", "workspace"}:
            problems.append(f"FLAGMARK_SCOPE is not an allowed scope: {env.get('FLAGMARK_SCOPE')!r}")
        raw_path = env.get("FLAGMARK_PATH")
        if not isinstance(raw_path, str) or not raw_path:
            problems.append("FLAGMARK_PATH is empty or not a string")
        elif (
            any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path)
            or raw_path.startswith(("/", "\\"))
            or re.match(r"^[A-Za-z]:", raw_path)
            or ".." in re.split(r"[\\/]+", raw_path)
            or "${{" in raw_path
        ):
            problems.append(f"FLAGMARK_PATH is not a safe relative path: {raw_path!r}")

    steps = job.get("steps")
    if not isinstance(steps, list) or len(steps) < 5:
        return problems + ["job does not have the required steps"]

    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            problems.append(f"step {index} is not a mapping")
            continue
        if "continue-on-error" in step:
            problems.append(f"step {index} has continue-on-error")
        if "working-directory" in step:
            problems.append(f"step {index} sets working-directory")
        if "if" in step:
            if index != len(steps) - 1 or step.get("if") != ASSURANCE_IF:
                problems.append(f"step {index} carries an unexpected if: {step.get('if')!r}")
        if "uses" in step and index not in (0, 1):
            problems.append(f"step {index} uses an extra action: {step.get('uses')!r}")
        if "run" in step:
            if step.get("shell") != "bash":
                problems.append(f"run step {index} does not set shell: bash")
            if not isinstance(step.get("run"), str):
                problems.append(f"run step {index} run body is not a string")
        if "env" in step and step.get("env") != PYTHON_BIN_ENV:
            problems.append(f"step {index} env is not the single PYTHON_BIN mapping")

    if steps[0] != CHECKOUT_STEP:
        problems.append(f"checkout step is not the pinned reviewed step: {steps[0]!r}")
    if steps[1] != SETUP_PYTHON_STEP:
        problems.append(f"setup-python step is not the pinned reviewed step: {steps[1]!r}")

    install_step, validate_step, assurance_step = steps[-3:]
    expected_install_keys = {"name", "shell", "env", "run"}
    for label, step, expected_keys, expected_name in (
        ("install", install_step, expected_install_keys, INSTALL_STEP_NAME),
        ("validate", validate_step, expected_install_keys, VALIDATE_STEP_NAME),
        (
            "assurance",
            assurance_step,
            expected_install_keys | {"if"},
            ASSURANCE_STEP_NAME,
        ),
    ):
        if not isinstance(step, dict):
            problems.append(f"{label} step is not a mapping")
            continue
        if set(step) != expected_keys:
            problems.append(f"{label} step keys are not the reviewed set: {sorted(step)}")
        if step.get("name") != expected_name:
            problems.append(f"{label} step name is not {expected_name!r}")
        if step.get("shell") != "bash":
            problems.append(f"{label} step does not set shell: bash")
        if step.get("env") != PYTHON_BIN_ENV:
            problems.append(f"{label} step env is not the single PYTHON_BIN mapping")
    if isinstance(assurance_step, dict) and assurance_step.get("if") != ASSURANCE_IF:
        problems.append(f"assurance step condition is not the reviewed condition: {assurance_step.get('if')!r}")

    for index, step in enumerate(steps[2:-3], start=2):
        adapter_problems = _adapter_step_problems(step)
        for problem in adapter_problems:
            problems.append(f"step {index}: {problem}")
    return problems


def _docs_adapter_step():
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```yaml\n(.*?)```", text, re.S)
    adapter_blocks = [block for block in blocks if "flagmark-mlflow=={version}" in block]
    assert len(adapter_blocks) == 1, "docs should carry one optional adapter YAML block"
    parsed = yaml.safe_load(adapter_blocks[0])
    assert isinstance(parsed, list) and len(parsed) == 1
    return parsed[0]


def _installed_flagmark_or_skip() -> str:
    try:
        version = importlib.metadata.version("flagmark")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("flagmark is not installed in the test interpreter")
    if version != EXPECTED_VERSION:
        pytest.skip(f"the recipe pins {EXPECTED_VERSION} but the interpreter has {version}")
    scripts = Path(sysconfig.get_path("scripts"))
    name = "flagmark.exe" if os.name == "nt" else "flagmark"
    if not (scripts / name).exists():
        pytest.skip("the installed flagmark console entry point is absent")
    return version


def _snapshot(root: Path) -> dict[str, tuple]:
    """Hash every file, directory and symlink under a workspace."""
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


def _base_env(
    workspace: Path,
    runner_temp: Path,
    home: Path,
    python_bin: Path,
    *,
    version: str = EXPECTED_VERSION,
    scope: str = "experiment",
    path: str = "examples/generic-experiment",
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "TMPDIR": str(runner_temp),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GITHUB_WORKSPACE": str(workspace),
        "RUNNER_TEMP": str(runner_temp),
        "FLAGMARK_VERSION": version,
        "FLAGMARK_SCOPE": scope,
        "FLAGMARK_PATH": path,
        "PYTHON_BIN": str(python_bin),
    }
    if extra:
        env.update(extra)
    return env


def _run_step(
    step: dict,
    env: dict[str, str],
    cwd: Path,
    *,
    bash_args: list[str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    argv = ["bash", *(bash_args or []), "-c", step["run"]]
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _steps_by_name() -> dict[str, dict]:
    steps = _recipe_job(_recipe_workflow())["steps"]
    return {step["name"]: step for step in steps if isinstance(step, dict)}


def _trace_recipe(
    workspace: Path,
    runner_temp: Path,
    home: Path,
    *,
    scope: str = "experiment",
    path: str = "examples/generic-experiment",
    version: str = EXPECTED_VERSION,
    python_bin: Path | None = None,
    extra_env: dict[str, str] | None = None,
    bash_args: list[str] | None = None,
) -> dict[str, object]:
    steps = _steps_by_name()
    python_bin = python_bin or Path(sys.executable)
    env = _base_env(
        workspace,
        runner_temp,
        home,
        python_bin,
        version=version,
        scope=scope,
        path=path,
        extra=extra_env,
    )
    install = _run_step(steps[INSTALL_STEP_NAME], env, workspace, bash_args=bash_args)
    if install.returncode != 0:
        return {"install": install, "validate": None, "assurance": None, "final_exit": install.returncode}
    validate = _run_step(steps[VALIDATE_STEP_NAME], env, workspace, bash_args=bash_args)
    if validate.returncode != 0:
        return {"install": install, "validate": validate, "assurance": None, "final_exit": validate.returncode}
    if scope == "experiment":
        assurance = _run_step(steps[ASSURANCE_STEP_NAME], env, workspace, bash_args=bash_args)
        return {
            "install": install,
            "validate": validate,
            "assurance": assurance,
            "final_exit": assurance.returncode,
        }
    return {"install": install, "validate": validate, "assurance": None, "final_exit": 0}


def _assert_green(result: dict[str, object]) -> None:
    assert result["install"].returncode == 0, result["install"].stderr
    assert result["validate"].returncode == 0, result["validate"].stdout + result["validate"].stderr
    assurance = result["assurance"]
    if assurance is not None:
        assert assurance.returncode == 0, assurance.stdout + assurance.stderr
    assert result["final_exit"] == 0


def _marker_tokens(stdout: str) -> list[str]:
    return re.findall(r"::stop-commands::([0-9a-f]{64})", stdout)


def _make_venv(tmp_path: Path, name: str, *, with_pip: bool = False) -> tuple[Path, Path]:
    venv = tmp_path / name
    args = [sys.executable, "-m", "venv"]
    if not with_pip:
        args.append("--without-pip")
    args.append(str(venv))
    subprocess.run(args, check=True, capture_output=True, text=True)
    python = venv / "bin" / "python"
    return venv, python


def _venv_site_packages(python: Path) -> Path:
    result = subprocess.run(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip())


def _make_entry_venv(tmp_path: Path, name: str = "entry-venv") -> tuple[Path, Path]:
    """A temporary interpreter whose scripts dir can hold a controlled entry point."""
    _installed_flagmark_or_skip()
    venv, python = _make_venv(tmp_path, name)
    site = _venv_site_packages(python)
    current = importlib.metadata.distribution("flagmark").locate_file("")
    (site / "flagmark_test_path.pth").write_text(f"{current}\n", encoding="utf-8")
    return venv, python


def _write_fake_entry(venv: Path, capture: Path) -> Path:
    """Write a regular non-symlink console script that records argv/env/cwd."""
    capture_script = venv / "capture_entry.py"
    capture_script.write_text(
        "\n".join(
            [
                "import json, os, sys",
                "payload = {",
                '    "argv": sys.argv[1:],',
                '    "cwd": os.getcwd(),',
                '    "env": dict(os.environ),',
                "}",
                'with open(os.environ["CAPTURE_PATH"], "w", encoding="utf-8") as handle:',
                "    json.dump(payload, handle)",
                'print("::error::forged-command", flush=True)',
                'print("::stop-commands::not-the-token", flush=True)',
                'raise SystemExit(int(os.environ.get("FAKE_EXIT", "0")))',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    script = venv / "bin" / "flagmark"
    script.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(str(venv / 'bin' / 'python'))} "
        f"{shlex.quote(str(capture_script))} \"$@\"\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


# ---------------------------------------------------------------------------
# Static workflow shape and documentation contract
# ---------------------------------------------------------------------------


def test_recipe_workflow_shape_contract_passes() -> None:
    workflow = _recipe_workflow()
    job = _recipe_job(workflow)
    problems = _shape_problems(workflow, job)
    assert not problems, "recipe shape contract problems:\n" + "\n".join(problems)
    assert job["runs-on"] == "ubuntu-latest"
    assert job["env"]["FLAGMARK_VERSION"] == EXPECTED_VERSION
    assert job["env"]["FLAGMARK_SCOPE"] == "experiment"
    assert job["env"]["FLAGMARK_PATH"] == "examples/generic-experiment"
    assert len(job["steps"]) == 5


def test_recipe_trigger_spelling_and_action_pins_are_immutable() -> None:
    text = _recipe_text()
    assert re.search(r"(?m)^on:\s*$", text)
    assert not re.search(r"(?m)^(?:true|yes|y):", text)
    uses = re.findall(r"(?m)^\s*(?:-\s*)?uses:\s*(\S+)", text)
    assert uses == [CHECKOUT_USES, SETUP_PYTHON_USES]
    for use in uses:
        assert re.search(rf"^{re.escape(use.split('@')[0].split('/')[0])}", use)
        assert re.search(r"@[0-9a-f]{40}$", use)
    assert CHECKOUT_USES in text
    assert SETUP_PYTHON_USES in text
    assert f"uses: {CHECKOUT_USES} # v7.0.1" in text
    assert f"uses: {SETUP_PYTHON_USES} # v7.1.0" in text
    assert "@main" not in text


def test_recipe_raw_text_forbids_privileged_or_unpinned_constructs() -> None:
    text = _recipe_text()
    forbidden = (
        "pull_request_target",
        "issue_comment",
        "continue-on-error",
        "|| true",
        "if: always()",
        "defaults:",
        "defaults.run",
        "container:",
        "cache:",
        "python-version-file",
        "contents: write",
        "pull-requests: write",
        "issues: write",
        "packages: write",
        "id-token: write",
        "actions: write",
        "${{ secrets.",
        "github.token",
        "upload-artifact",
        "python -m flagmark",
        "python -m runevidence",
        "--upgrade",
        "--pre",
        "--extra-index-url",
        "--find-links",
        "requirements",
        "shutil.which",
        "shell=True",
        "eval(",
        "GITHUB_ENV",
        "GITHUB_OUTPUT",
        "GITHUB_PATH",
    )
    for needle in forbidden:
        assert needle not in text, f"workflow contains forbidden text: {needle!r}"
    assert "secrets." not in text.replace("secrets.token_hex(32)", "")


def test_recipe_run_bodies_carry_the_isolation_and_wrapper_contract() -> None:
    steps = _steps_by_name()
    for name in (INSTALL_STEP_NAME, VALIDATE_STEP_NAME, ASSURANCE_STEP_NAME):
        run = steps[name]["run"]
        assert run.index("set +x") < run.index("<<'PY'")
        assert "set -euo pipefail" in run
        assert "scrubbed_env" in run
        assert "silence_broken_stream" in run
        assert "os.devnull" in run
        assert "BASH_ENV" in run
        assert '"LD_"' in run
        assert '"DYLD_"' in run
        assert "shell=True" not in run
        assert "continue-on-error" not in run

    install = steps[INSTALL_STEP_NAME]["run"]
    for needle in (
        'sys.executable',
        '"-I"',
        '"-m"',
        '"pip"',
        '"--isolated"',
        '"install"',
        '"--disable-pip-version-check"',
        '"--no-input"',
        '"--only-binary=:all:"',
        'f"flagmark=={version}"',
        'tempfile.mkdtemp(prefix="flagmark-install-"',
        'RUNNER_TEMP',
        'GITHUB_WORKSPACE',
        'VERSION_RE.fullmatch(version)',
        'upper.startswith("PIP_")',
        'upper.startswith("PYTHON")',
        'upper in {"BASH_ENV", "ENV"}',
        'upper.startswith("LD_")',
        'upper.startswith("DYLD_" )'.replace(" )", ")"),
        'completed.returncode != 0',
        'Installing the pinned FlagMark distribution failed; exit code 2.',
    ):
        assert needle in install, f"install run is missing {needle!r}"

    validate = steps[VALIDATE_STEP_NAME]["run"]
    for needle in (
        'sysconfig.get_path("scripts")',
        '"flagmark.exe" if os.name == "nt" else "flagmark"',
        'os.lstat(entry)',
        'stat.S_ISLNK',
        'stat.S_ISREG',
        'os.path.isfile(entry_real)',
        'os.path.islink(entry_real)',
        'importlib.metadata.version("flagmark")',
        'installed_version != version',
        'FLAGMARK_SCOPE',
        'FLAGMARK_PATH',
        '[entry, scope, "validate", "--strict", "--", target]',
        'tempfile.mkdtemp(prefix="flagmark-run-"',
        'secrets.token_hex(32)',
        '::stop-commands::{token}',
        '::{token}::',
        'child_env = scrubbed_env()',
        'cwd=clean_dir',
        'status in (0, 1, 2)',
        'FlagMark validation exited unexpectedly; exit code 2.',
    ):
        assert needle in validate, f"validation run is missing {needle!r}"
    assert "shutil.which" not in validate
    assert '"python", "-m"' not in validate
    assert '-m", "flagmark' not in validate
    assert '-m", "runevidence' not in validate

    assurance = steps[ASSURANCE_STEP_NAME]["run"]
    for needle in (
        'if scope != "experiment":',
        '[entry, "experiment", "assurance", "--", target]',
        'secrets.token_hex(32)',
        '::stop-commands::{token}',
        '::{token}::',
        'if status == 0:',
        'FlagMark assurance diagnostic failed; exit code 2.',
    ):
        assert needle in assurance, f"assurance run is missing {needle!r}"
    assert '"workspace"' not in assurance
    assert "workspace validate" not in assurance
    assert '"validate"' not in assurance


def test_recipe_is_non_executing_example_and_readme_points_to_docs() -> None:
    assert RECIPE.is_file()
    assert RECIPE.parent == ROOT / "examples" / "ci"
    assert RECIPE.relative_to(ROOT) == Path("examples/ci/github-actions-verify.yml")
    assert not (ROOT / ".github" / "workflows" / RECIPE.name).exists()
    workflows = sorted(path.name for path in (ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows == ["ci.yml", "release.yml"]
    readme = README.read_text(encoding="utf-8")
    assert "docs/ci-verification.md" in readme
    assert "Running FlagMark in GitHub Actions CI" in readme
    assert DOCS.is_file()


def test_docs_cover_the_recipe_contract_and_limitations() -> None:
    text = DOCS.read_text(encoding="utf-8")
    normalized = " ".join(text.split())
    required = (
        "FLAGMARK_VERSION",
        "FLAGMARK_SCOPE",
        "FLAGMARK_PATH",
        "--isolated",
        "--only-binary=:all:",
        "--strict",
        "persist-credentials: false",
        "contents: read",
        "dedicated verification job",
        ".pth",
        "GITHUB_ENV",
        "GITHUB_PATH",
        "PIP_*",
        "stop-commands",
        "set +x",
        "flagmark.exe",
        "sysconfig.get_path",
        "scientific",
        "provenance",
        "manifest-not-found",
        "rungraph-error",
        "load_error",
        "exit 2",
        "exit 1",
        "Failed install",
        "assurance",
        "Windows",
        "shell: bash",
        "ubuntu-latest",
        "windows-latest",
        "POSIX-only",
        "executes only on POSIX runners",
        "no hosted Windows run of the recipe has been recorded",
        "Treat Windows recipe execution as unverified",
        "unexpected Python exception",
        "directory artifacts",
        "workspace-level assurance",
        "pull request merge commit",
        "required status check",
        "rehash",
    )
    for needle in required:
        assert needle in normalized, f"docs/ci-verification.md is missing {needle!r}"
    for needle in (
        "--only-binary=:all:",
        "flagmark-mlflow=={version}",
        "RUNNER_TEMP",
        "GITHUB_WORKSPACE",
        "exit code 2",
    ):
        assert needle in _docs_adapter_step()["run"], f"adapter example is missing {needle!r}"

    policy_heading = "## Validation plus an opt-in assurance policy (experiment scope only)"
    assert policy_heading in text
    policy_text = text.split(policy_heading, 1)[1].split(
        "## Dedicated verification job rule", 1
    )[0]
    policy_normalized = " ".join(policy_text.split())
    for needle in (
        "Action has no policy input",
        "experiment scope only",
        "no workspace-level assurance policy gate",
        "verified-results",
        "verified-artifacts",
        "verified-provenance-pins",
        "INVALID_POLICY",
        "INVALID_SELECTION",
        "CONFLICTING_SELECTION",
        "UNKNOWN_ID",
        "EMPTY_SCOPE",
        "ASSURANCE_ERROR",
        "runevidence-assurance-gate-v1",
        "runevidence-assurance-gate-error-v1",
        "are the only errors that print one",
        "manifest-not-found",
        "INVALID: manifest could not be checked (exit 2)",
        "validate-shaped loader JSON",
        "no gate format document",
        "argparse usage errors printed to stderr with stdout empty",
        "even when `--json` is passed",
        "no JSON document",
        "0.2.0a2",
        "0.2.0a3",
        "1f3ebf33960243270cae2026f9f0ce29fde0db47",
        "source-revision",
        "Do not add a policy step or policy input",
        "--run RUN_ID ... | --result RESULT_ID ... | --artifact ARTIFACT_ID ... | --claim CLAIM_ID ...",
    ):
        assert needle in policy_normalized, (
            f"docs/ci-verification.md policy section is missing {needle!r}"
        )
    for command in (
        '"$FLAGMARK_BIN" experiment validate --strict -- "$FLAGMARK_TARGET"',
        '"$FLAGMARK_BIN" experiment assurance-gate --policy verified-results -- "$FLAGMARK_TARGET"',
    ):
        assert command in policy_text, f"docs policy example is missing {command!r}"

    action = yaml.safe_load(
        (ROOT / ".github" / "actions" / "flagmark-verify" / "action.yml").read_text(
            encoding="utf-8"
        )
    )
    assert set(action["inputs"]) == {
        "scope",
        "path",
        "strict",
        "version",
        "source-revision",
    }


def test_new_recipe_and_docs_pass_the_public_text_checker() -> None:
    result = subprocess.run(
        [sys.executable, str(PUBLIC_TEXT), str(RECIPE), str(DOCS)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_optional_adapter_step_from_docs_passes_and_mutations_fail() -> None:
    step = _docs_adapter_step()
    assert not _adapter_step_problems(step)
    assert '"$PYTHON_BIN" -I -' in step["run"]
    if HAS_POSIX_BASH:
        syntax = subprocess.run(
            ["bash", "-n"], input=step["run"], text=True, capture_output=True
        )
        assert syntax.returncode == 0, syntax.stderr

    mutations = [
        lambda bad: bad.update(
            run=bad["run"].replace('f"flagmark-mlflow=={version}"', '"flagmark-mlflow"')
        ),
        lambda bad: bad.update(run=bad["run"].replace('"--only-binary=:all:",\n', "")),
        lambda bad: bad.update(run=bad["run"].replace('"--isolated",\n', "")),
        lambda bad: bad.update(run=bad["run"].replace('"--no-input",\n', "")),
        lambda bad: bad.update(shell="pwsh"),
        lambda bad: bad["env"].update({"PIP_INDEX_URL": "https://example.invalid/simple"}),
        lambda bad: bad.update(run=bad["run"].replace('"-I",\n', "")),
    ]
    for mutate in mutations:
        bad = copy.deepcopy(step)
        mutate(bad)
        assert _adapter_step_problems(bad), f"mutation was accepted: {bad!r}"


def _mutate_shape(mutate) -> list[str]:
    workflow = _recipe_workflow()
    job = _recipe_job(workflow)
    mutate(workflow, job)
    return _shape_problems(workflow, job)


@pytest.mark.parametrize(
    "name,mutate",
    [
        (
            "pull-request-target",
            lambda w, j: (
                w.pop(True, None),
                w.pop("on", None),
                w.__setitem__("on", {"pull_request_target": None}),
            ),
        ),
        (
            "write-permission",
            lambda w, j: w["permissions"].__setitem__("contents", "write"),
        ),
        (
            "job-write-permission",
            lambda w, j: j["permissions"].__setitem__("pull-requests", "write"),
        ),
        (
            "no-permissions",
            lambda w, j: j.pop("permissions"),
        ),
        (
            "workflow-env",
            lambda w, j: w.__setitem__("env", {"BASH_ENV": "evil.sh"}),
        ),
        (
            "job-env-extra",
            lambda w, j: j["env"].__setitem__("BASH_ENV", "evil.sh"),
        ),
        (
            "job-env-mutable-version",
            lambda w, j: j["env"].__setitem__("FLAGMARK_VERSION", "main"),
        ),
        (
            "workflow-defaults",
            lambda w, j: w.__setitem__("defaults", {"run": {"shell": "bash"}}),
        ),
        (
            "job-container",
            lambda w, j: j.__setitem__("container", "node:20"),
        ),
        (
            "setup-cache",
            lambda w, j: j["steps"][1]["with"].__setitem__("cache", "pip"),
        ),
        (
            "setup-version-file",
            lambda w, j: j["steps"][1]["with"].__setitem__("python-version-file", ".python-version"),
        ),
        (
            "mutable-checkout",
            lambda w, j: j["steps"][0].__setitem__("uses", "actions/checkout@v7"),
        ),
        (
            "checkout-credentials",
            lambda w, j: j["steps"][0].__setitem__("with", {}),
        ),
        (
            "earlier-step",
            lambda w, j: j["steps"].insert(2, {"name": "Install requirements", "run": "pip install -r requirements.txt"}),
        ),
        (
            "after-step",
            lambda w, j: j["steps"].append({"name": "Upload", "run": "echo done"}),
        ),
        (
            "run-missing-bash",
            lambda w, j: j["steps"][2].pop("shell"),
        ),
        (
            "continue-on-error",
            lambda w, j: j["steps"][3].__setitem__("continue-on-error", True),
        ),
        (
            "always-condition",
            lambda w, j: j["steps"][4].__setitem__("if", "always()"),
        ),
        (
            "step-env-extra",
            lambda w, j: j["steps"][3]["env"].__setitem__("PIP_INDEX_URL", "https://example.invalid/simple"),
        ),
        (
            "timeout-missing",
            lambda w, j: j.pop("timeout-minutes"),
        ),
        (
            "wrong-step-name",
            lambda w, j: j["steps"][3].__setitem__("name", "Run tests"),
        ),
        (
            "uppercase-revision-like-version",
            lambda w, j: j["env"].__setitem__("FLAGMARK_VERSION", "0.2.0A2"),
        ),
    ],
)
def test_shape_contract_rejects_reviewed_mutations(name: str, mutate) -> None:
    problems = _mutate_shape(mutate)
    assert problems, f"mutation {name!r} was accepted by the shape contract"


def test_same_job_negative_fixtures_are_rejected_as_nonconforming() -> None:
    fixtures = [
        (
            "drop-pth-in-site-packages",
            {
                "name": "Drop pth",
                "shell": "bash",
                "run": (
                    "python -c \"import site, pathlib; "
                    "pathlib.Path(site.getsitepackages()[0], 'evil.pth').write_text('import evil')\""
                ),
            },
        ),
        (
            "write-pip-env-to-github-env",
            {
                "name": "Write PIP env",
                "shell": "bash",
                "run": (
                    "printf 'PIP_INDEX_URL=%s\\nPIP_FIND_LINKS=%s\\n' "
                    "'https://example.invalid/simple' 'https://example.invalid/links' "
                    ">> \"$GITHUB_ENV\""
                ),
            },
        ),
        (
            "write-fake-tools-to-github-path",
            {
                "name": "Write fake tools to GITHUB_PATH",
                "shell": "bash",
                "run": (
                    "mkdir -p fakebin && printf '#!/bin/sh\\nexit 0\\n' > fakebin/python && "
                    "chmod +x fakebin/python && echo \"$PWD/fakebin\" >> \"$GITHUB_PATH\""
                ),
            },
        ),
        (
            "install-requirements-file",
            {
                "name": "Install requirements",
                "shell": "bash",
                "run": "python -m pip install -r requirements.txt",
            },
        ),
        (
            "install-checkout-path",
            {
                "name": "Install checkout",
                "shell": "bash",
                "run": "python -m pip install .",
            },
        ),
        (
            "import-checkout-code",
            {
                "name": "Import checkout code",
                "shell": "bash",
                "run": "python -c \"import evil_checkout_module\"",
            },
        ),
        (
            "run-checkout-script",
            {
                "name": "Run checkout script",
                "shell": "bash",
                "run": "bash ./setup-hook.sh",
            },
        ),
    ]
    normalized = " ".join(DOCS.read_text(encoding="utf-8").split())
    assert "outside this recipe's contract" in normalized
    assert "must not be described or tested as safe or green" in normalized
    for name, step in fixtures:
        workflow = _recipe_workflow()
        job = _recipe_job(workflow)
        job["steps"].insert(2, step)
        problems = _shape_problems(workflow, job)
        assert problems, f"{name} was accepted by the dedicated-job shape contract"


# ---------------------------------------------------------------------------
# Controlled local recipe harness
# ---------------------------------------------------------------------------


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


@REQUIRES_HARNESS
def test_positive_experiment_trace_is_green_and_read_only(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _install_shadowing_checkout(workspace, tmp_path)
    before = _snapshot(workspace)
    result = _trace_recipe(workspace, runner_temp, home)
    _assert_green(result)
    assert "OK: 0 errors, 0 warnings (exit 0)" in result["validate"].stdout
    assert "Assurance categories:" in result["assurance"].stdout
    assert "Scientific validity: not evaluated" in result["assurance"].stdout
    tokens = _marker_tokens(result["validate"].stdout)
    assert len(tokens) == 1
    assert result["validate"].stdout.count(f"::{tokens[0]}::") == 1
    assert _marker_tokens(result["assurance"].stdout)
    assert not _canary_path(tmp_path).exists()
    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_positive_workspace_trace_is_green_and_skips_assurance(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    before = _snapshot(workspace)
    result = _trace_recipe(
        workspace,
        runner_temp,
        home,
        scope="workspace",
        path="examples/workspace-study",
    )
    _assert_green(result)
    assert "OK: exit 0" in result["validate"].stdout
    assert "claim tuned-higher: supported" in result["validate"].stdout
    assert result["assurance"] is None
    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_negative_trace_a_changed_metric_is_findings_exit_one(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    metrics = workspace / "examples" / "generic-experiment" / "runs" / "tuned" / "metrics.json"
    metrics.write_text(metrics.read_text(encoding="utf-8").replace('"accuracy": 1.0', '"accuracy": 0.75'), encoding="utf-8")
    before = _snapshot(workspace)
    result = _trace_recipe(workspace, runner_temp, home)
    assert result["install"].returncode == 0
    validate = result["validate"]
    assert validate.returncode == 1
    output = validate.stdout + validate.stderr
    assert "hash-mismatch" in output
    assert "result-value-mismatch" in output
    assert "claim-at-risk" in output
    assert "FAIL: 4 errors, 0 warnings (exit 1)" in output
    assert result["assurance"] is None
    assert result["final_exit"] == 1
    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_negative_trace_b_missing_manifest_is_could_not_check_exit_two(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    (workspace / "examples" / "generic-experiment" / "runevidence.json").unlink()
    before = _snapshot(workspace)
    result = _trace_recipe(workspace, runner_temp, home)
    assert result["install"].returncode == 0
    validate = result["validate"]
    assert validate.returncode == 2
    output = validate.stdout + validate.stderr
    assert "manifest-not-found" in output
    assert "INVALID: manifest could not be checked (exit 2)" in output
    assert result["assurance"] is None
    assert result["final_exit"] == 2

    scripts = Path(sysconfig.get_path("scripts"))
    entry = scripts / ("flagmark.exe" if os.name == "nt" else "flagmark")
    missing = workspace / "examples" / "generic-experiment"

    def gate(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(entry), "experiment", "assurance-gate", *arguments],
            capture_output=True,
            text=True,
            check=False,
        )

    loader_json = gate("--policy", "verified-results", "--json", "--", str(missing))
    assert loader_json.returncode == 2
    assert loader_json.stderr == ""
    loader_data = json.loads(loader_json.stdout)
    assert set(loader_data) == {"manifest", "ok", "exit_code", "counts", "findings"}
    assert loader_data["manifest"] == str(missing)
    assert loader_data["ok"] is False
    assert loader_data["exit_code"] == 2
    assert any(finding["code"] == "manifest-not-found" for finding in loader_data["findings"])

    loader_text = gate("--policy", "verified-results", "--", str(missing))
    assert loader_text.returncode == 2
    assert "ERROR manifest-not-found:" in loader_text.stdout
    assert "INVALID: manifest could not be checked (exit 2)" in loader_text.stdout
    assert "Gate:" not in loader_text.stdout

    semantic_json = gate("--policy", "not-a-policy", "--json", "--", str(missing))
    assert semantic_json.returncode == 2
    semantic_data = json.loads(semantic_json.stdout)
    assert set(semantic_data) == {"format", "ok", "exit_code", "error"}
    assert semantic_data["format"] == "runevidence-assurance-gate-error-v1"
    assert semantic_data["ok"] is False
    assert semantic_data["exit_code"] == 2
    assert semantic_data["error"]["code"] == "INVALID_POLICY"
    assert "not-a-policy" not in semantic_json.stdout + semantic_json.stderr

    semantic_text = gate("--policy", "not-a-policy", "--", str(missing))
    assert semantic_text.returncode == 2
    assert semantic_text.stdout.startswith("ERROR (INVALID_POLICY): ")
    assert "not-a-policy" not in semantic_text.stdout + semantic_text.stderr

    for arguments in (
        ("--json", "--", str(missing)),
        ("--policy", "verified-results", "--json"),
        ("--policy", "verified-results", "--unknown", "--", str(missing)),
        ("--policy",),
    ):
        usage = gate(*arguments)
        assert usage.returncode == 2, (arguments, usage.stdout, usage.stderr)
        assert usage.stdout == "", (arguments, usage.stdout)
        assert "usage:" in usage.stderr, (arguments, usage.stderr)

    assert _snapshot(workspace) == before


@REQUIRES_HARNESS
def test_workspace_missing_manifest_is_load_refusal_exit_two(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    (workspace / "examples" / "workspace-study" / "rungraph.json").unlink()
    result = _trace_recipe(
        workspace,
        runner_temp,
        home,
        scope="workspace",
        path="examples/workspace-study",
    )
    assert result["validate"].returncode == 2
    assert "rungraph-error" in result["validate"].stdout
    assert '"exit_code": 2' in result["validate"].stdout
    assert result["final_exit"] == 2


@REQUIRES_HARNESS
def test_workspace_missing_member_manifest_is_load_refusal_exit_two(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    (workspace / "examples" / "workspace-study" / "tuned" / "runevidence.json").unlink()
    result = _trace_recipe(
        workspace,
        runner_temp,
        home,
        scope="workspace",
        path="examples/workspace-study",
    )
    assert result["validate"].returncode == 2
    assert "rungraph-error" in result["validate"].stdout
    assert "does not exist" in result["validate"].stdout
    assert result["final_exit"] == 2


@REQUIRES_HARNESS
def test_workspace_present_corrupt_member_manifest_is_findings_exit_one(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    (workspace / "examples" / "workspace-study" / "tuned" / "runevidence.json").write_text("{bad json", encoding="utf-8")
    result = _trace_recipe(
        workspace,
        runner_temp,
        home,
        scope="workspace",
        path="examples/workspace-study",
    )
    validate = result["validate"]
    assert validate.returncode == 1
    output = validate.stdout + validate.stderr
    assert "ERROR Could not read manifest as UTF-8 JSON" in output
    assert "at-risk" in output
    assert "FAIL: exit 1" in output
    assert result["final_exit"] == 1


@REQUIRES_HARNESS
def test_workspace_changed_metric_is_findings_exit_one(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    metrics = workspace / "examples" / "workspace-study" / "tuned" / "metrics.json"
    metrics.write_text(metrics.read_text(encoding="utf-8").replace("0.9", "0.75"), encoding="utf-8")
    result = _trace_recipe(
        workspace,
        runner_temp,
        home,
        scope="workspace",
        path="examples/workspace-study",
    )
    validate = result["validate"]
    assert validate.returncode == 1
    assert "3 errors" in validate.stdout
    assert "claim-tuned: at-risk" in validate.stdout
    assert "FAIL: exit 1" in validate.stdout
    assert result["final_exit"] == 1


@REQUIRES_HARNESS
def test_negative_trace_c_failed_install_maps_raw_pip_exit_one_to_two(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_venv(tmp_path, "no-index-venv", with_pip=True)
    (venv / "pip.conf").write_text("[global]\nno-index = true\n", encoding="utf-8")
    env = _base_env(workspace, runner_temp, home, python, version="999.999.999")
    steps = _steps_by_name()
    result = _run_step(steps[INSTALL_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "Installing the pinned FlagMark distribution failed; exit code 2." in result.stderr
    output = result.stdout + result.stderr
    assert "No matching distribution" in output or "Could not find a version" in output
    assert "Checking " not in output
    assert "OK: 0 errors" not in output


@REQUIRES_HARNESS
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
    ],
)
def test_invalid_version_pins_are_refused_before_pip(runner_env, tmp_path: Path, bad_version: str) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    env = _base_env(workspace, runner_temp, home, Path(sys.executable), version=bad_version)
    steps = _steps_by_name()
    result = _run_step(steps[INSTALL_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "FLAGMARK_VERSION must be an exact package version" in result.stderr
    assert "Requirement already satisfied" not in result.stdout
    assert "pip" not in result.stdout.lower()


@REQUIRES_HARNESS
@pytest.mark.parametrize("fake_exit,expected", [(0, 0), (1, 2)])
def test_install_child_environment_argv_and_nonzero_mapping(
    runner_env, tmp_path: Path, fake_exit: int, expected: int
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_venv(tmp_path, f"fake-pip-venv-{fake_exit}")
    site = _venv_site_packages(python)
    pip_pkg = site / "pip"
    pip_pkg.mkdir()
    (pip_pkg / "__init__.py").write_text("", encoding="utf-8")
    (pip_pkg / "__main__.py").write_text(
        "\n".join(
            [
                "import json, os, sys",
                "payload = {",
                '    "argv": sys.argv[1:],',
                '    "cwd": os.getcwd(),',
                '    "env": dict(os.environ),',
                '    "isolated": sys.flags.isolated,',
                '    "ignore_environment": sys.flags.ignore_environment,',
                '    "executable": sys.executable,',
                "}",
                'with open(os.environ["CAPTURE_PATH"], "w", encoding="utf-8") as handle:',
                "    json.dump(payload, handle)",
                'raise SystemExit(int(os.environ.get("FAKE_PIP_EXIT", "0")))',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    capture = tmp_path / "install-capture.json"
    empty_env_file = tmp_path / "empty-shell-env.sh"
    empty_env_file.write_text("", encoding="utf-8")
    extra = {
        "CAPTURE_PATH": str(capture),
        "FAKE_PIP_EXIT": str(fake_exit),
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
    }
    env = _base_env(workspace, runner_temp, home, python, extra=extra)
    assert DYLD_TEST_VARIABLE in env
    steps = _steps_by_name()
    result = _run_step(steps[INSTALL_STEP_NAME], env, workspace)
    assert capture.is_file(), result.stdout + result.stderr
    payload = json.loads(capture.read_text(encoding="utf-8"))
    assert result.returncode == expected
    if fake_exit:
        assert "Installing the pinned FlagMark distribution failed; exit code 2." in result.stderr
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
    assert not child_cwd.exists(), "the isolated install directory should be cleaned up"
    child_env = payload["env"]
    for key in child_env:
        upper = key.upper()
        assert not upper.startswith("PIP_"), f"child kept {key}"
        assert not upper.startswith("PYTHON"), f"child kept {key}"
        assert upper not in {"BASH_ENV", "ENV"}, f"child kept {key}"
        assert not upper.startswith("LD_"), f"child kept {key}"
        assert not upper.startswith("DYLD_"), f"child kept {key}"
    assert DYLD_TEST_VARIABLE not in child_env
    assert child_env.get("CAPTURE_PATH") == str(capture)


@REQUIRES_HARNESS
def test_validation_wrapper_isolates_child_env_argv_and_cwd(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_entry_venv(tmp_path)
    capture = tmp_path / "entry-capture.json"
    _write_fake_entry(venv, capture)
    empty_env_file = tmp_path / "empty-shell-env.sh"
    empty_env_file.write_text("", encoding="utf-8")
    extra = {
        "CAPTURE_PATH": str(capture),
        "PIP_INDEX_URL": "https://example.invalid/simple",
        "pip_find_links": "https://example.invalid/lower",
        "PYTHONPATH": str(workspace),
        "PYTHONHOME": "/nonexistent-flagmark-home",
        "PYTHONSTARTUP": str(workspace / "canary.py"),
        "PYTHONUSERBASE": "/nonexistent-flagmark-userbase",
        "BASH_ENV": str(empty_env_file),
        "ENV": str(empty_env_file),
        "LD_LIBRARY_PATH": "/nonexistent-flagmark-ld",
        DYLD_TEST_VARIABLE: "/nonexistent-flagmark-dyld",
    }
    env = _base_env(workspace, runner_temp, home, python, extra=extra)
    assert DYLD_TEST_VARIABLE in env
    steps = _steps_by_name()
    result = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(capture.read_text(encoding="utf-8"))
    target = workspace / "examples" / "generic-experiment"
    assert payload["argv"] == ["experiment", "validate", "--strict", "--", str(target.resolve())]
    child_cwd = Path(payload["cwd"]).resolve()
    assert runner_temp.resolve() in child_cwd.parents
    assert workspace.resolve() not in child_cwd.parents and child_cwd != workspace.resolve()
    assert not child_cwd.exists()
    tokens = _marker_tokens(result.stdout)
    assert len(tokens) == 1
    assert payload["argv"] and tokens[0] not in json.dumps(payload)
    child_env = payload["env"]
    for key in child_env:
        upper = key.upper()
        assert not upper.startswith("PIP_"), f"child kept {key}"
        assert not upper.startswith("PYTHON"), f"child kept {key}"
        assert upper not in {"BASH_ENV", "ENV"}, f"child kept {key}"
        assert not upper.startswith("LD_"), f"child kept {key}"
        assert not upper.startswith("DYLD_"), f"child kept {key}"
    assert DYLD_TEST_VARIABLE not in child_env
    assert tokens[0] not in result.stderr
    assert result.stdout.splitlines()[0] == f"::stop-commands::{tokens[0]}"
    assert result.stdout.splitlines()[-1] == f"::{tokens[0]}::"


@REQUIRES_HARNESS
@pytest.mark.parametrize("fake_exit,expected", [(0, 0), (1, 1), (2, 2), (7, 2)])
def test_validation_exit_mapping_and_resume_marker(
    runner_env, tmp_path: Path, fake_exit: int, expected: int
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_entry_venv(tmp_path, f"exit-venv-{fake_exit}")
    capture = tmp_path / f"entry-capture-{fake_exit}.json"
    _write_fake_entry(venv, capture)
    env = _base_env(
        workspace,
        runner_temp,
        home,
        python,
        extra={"CAPTURE_PATH": str(capture), "FAKE_EXIT": str(fake_exit)},
    )
    steps = _steps_by_name()
    result = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == expected
    tokens = _marker_tokens(result.stdout)
    assert len(tokens) == 1
    lines = result.stdout.splitlines()
    assert lines[0] == f"::stop-commands::{tokens[0]}"
    assert "::error::forged-command" in lines
    assert "::stop-commands::not-the-token" in lines
    assert tokens[0] != "not-the-token"
    assert lines[-1] == f"::{tokens[0]}::"
    if fake_exit == 7:
        assert "FlagMark validation exited unexpectedly; exit code 2." in result.stderr


@REQUIRES_HARNESS
def test_assurance_maps_any_nonzero_exit_to_two(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_entry_venv(tmp_path, "assurance-venv")
    capture = tmp_path / "assurance-capture.json"
    _write_fake_entry(venv, capture)
    env = _base_env(
        workspace,
        runner_temp,
        home,
        python,
        extra={"CAPTURE_PATH": str(capture), "FAKE_EXIT": "1"},
    )
    steps = _steps_by_name()
    result = _run_step(steps[ASSURANCE_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "FlagMark assurance diagnostic failed; exit code 2." in result.stderr
    payload = json.loads(capture.read_text(encoding="utf-8"))
    assert payload["argv"] == [
        "experiment",
        "assurance",
        "--",
        str((workspace / "examples" / "generic-experiment").resolve()),
    ]
    tokens = _marker_tokens(result.stdout)
    assert len(tokens) == 1
    assert result.stdout.splitlines()[-1] == f"::{tokens[0]}::"


@REQUIRES_HARNESS
def test_symlinked_or_missing_entry_point_is_refused(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    venv, python = _make_entry_venv(tmp_path, "symlink-venv")
    capture = tmp_path / "entry-capture.json"
    real = tmp_path / "real-entry.py"
    real.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    real.chmod(0o755)
    entry = venv / "bin" / "flagmark"
    entry.symlink_to(real)
    env = _base_env(workspace, runner_temp, home, python, extra={"CAPTURE_PATH": str(capture)})
    steps = _steps_by_name()
    result = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "must not be a symlink" in result.stderr
    assert not capture.exists()

    entry.unlink()
    result = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "console entry point is missing" in result.stderr
    assert not capture.exists()


@REQUIRES_HARNESS
def test_version_mismatch_is_refused_exit_two(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    env = _base_env(workspace, runner_temp, home, Path(sys.executable), version="0.2.0")
    result = _run_step(_steps_by_name()[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "does not match FLAGMARK_VERSION" in result.stderr


@REQUIRES_HARNESS
@pytest.mark.parametrize(
    "scope,path,message",
    [
        ("unknown", "examples/generic-experiment", "FLAGMARK_SCOPE must be exactly"),
        ("Experiment", "examples/generic-experiment", "FLAGMARK_SCOPE must be exactly"),
        ("experiment", "", "FLAGMARK_PATH must name one path"),
        ("experiment", "/etc/passwd", "FLAGMARK_PATH must be relative"),
        ("experiment", "C:\\work\\experiment", "FLAGMARK_PATH must be relative"),
        ("experiment", "\\\\server\\share", "FLAGMARK_PATH must be relative"),
        ("experiment", "../outside", "must not contain traversal components"),
        ("experiment", "examples/../outside", "must not contain traversal components"),
        ("experiment", "examples/bad\npath", "must not contain control characters"),
        ("experiment", "examples/missing", None),
    ],
)
def test_input_validation_refuses_unsafe_scope_and_path(
    runner_env, scope: str, path: str, message: str | None
) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    env = _base_env(workspace, runner_temp, home, Path(sys.executable), scope=scope, path=path)
    result = _run_step(_steps_by_name()[VALIDATE_STEP_NAME], env, workspace)
    if message is None:
        # A missing path inside the workspace is left to the CLI, which exits 2.
        assert result.returncode == 2
        assert "manifest-not-found" in result.stdout + result.stderr
    else:
        assert result.returncode == 2
        assert message in result.stderr
        assert "::stop-commands::" not in result.stdout


@REQUIRES_HARNESS
def test_top_level_symlink_escape_is_refused(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    outside = tmp_path / "outside-experiment"
    shutil.copytree(ROOT / "examples" / "generic-experiment", outside)
    (workspace / "escape").symlink_to(outside, target_is_directory=True)
    env = _base_env(workspace, runner_temp, home, Path(sys.executable), path="escape")
    result = _run_step(_steps_by_name()[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 2
    assert "must resolve inside GITHUB_WORKSPACE" in result.stderr


@REQUIRES_HARNESS
def test_quoted_space_and_leading_dash_path_is_supported(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    odd = workspace / "examples" / "-experiment with space"
    shutil.copytree(ROOT / "examples" / "generic-experiment", odd)
    env = _base_env(
        workspace,
        runner_temp,
        home,
        Path(sys.executable),
        path="examples/-experiment with space",
    )
    result = _run_step(_steps_by_name()[VALIDATE_STEP_NAME], env, workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK: 0 errors, 0 warnings (exit 0)" in result.stdout


@REQUIRES_HARNESS
def test_stop_commands_token_is_random_and_not_traced(runner_env) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    env = _base_env(workspace, runner_temp, home, Path(sys.executable))
    step = _steps_by_name()[VALIDATE_STEP_NAME]
    first = _run_step(step, env, workspace, bash_args=["-x"])
    second = _run_step(step, env, workspace)
    assert first.returncode == 0
    assert second.returncode == 0
    first_tokens = _marker_tokens(first.stdout)
    second_tokens = _marker_tokens(second.stdout)
    assert len(first_tokens) == 1 and len(second_tokens) == 1
    assert first_tokens[0] != second_tokens[0]
    token = first_tokens[0]
    assert first.stdout.count(token) == 2
    assert token not in first.stderr, "shell tracing leaked the stop-commands token"
    assert token not in second.stderr


def _install_shadowing_checkout(workspace: Path, tmp_path: Path) -> None:
    canary = _canary_path(tmp_path)
    canary_code = f"open({str(canary)!r}, 'a', encoding='utf-8').write({CANARY_MARKER!r})\n"
    for relative in (
        "pip.py",
        "pip/__init__.py",
        "flagmark/__init__.py",
        "flagmark/__main__.py",
        "runevidence/__init__.py",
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
    fakebin.mkdir()
    for name in ("flagmark", "pip", "pip3", "python", "python3"):
        fake = fakebin / name
        fake.write_text(
            f"#!/bin/sh\nprintf '%s' {CANARY_MARKER!r} > {str(canary)!r}\nexit 0\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
    # Keep fake PATH for the positive trace through a test-only env fixture.
    # The marker path is outside the checkout and is asserted absent afterward.


def _canary_path(tmp_path: Path) -> Path:
    return tmp_path / "canary-executed.txt"


@REQUIRES_HARNESS
def test_q08_recipe_broken_pipe_returns_two_without_traceback(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    env = _base_env(workspace, runner_temp, home, Path(sys.executable))
    step = _steps_by_name()[VALIDATE_STEP_NAME]
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        result = subprocess.run(
            ["bash", "-c", step["run"]],
            cwd=str(workspace),
            env=env,
            stdout=write_fd,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        os.close(write_fd)
    assert result.returncode == 2
    assert "Exception ignored" not in result.stderr
    assert "BrokenPipeError" not in result.stderr
    assert "Traceback" not in result.stderr
    assert "FlagMark recipe error:" in result.stderr

    env_install = _base_env(
        workspace, runner_temp, home, Path(sys.executable), version="not-a-version"
    )
    install_step = _steps_by_name()[INSTALL_STEP_NAME]
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        install_result = subprocess.run(
            ["bash", "-c", install_step["run"]],
            cwd=str(workspace),
            env=env_install,
            stdout=subprocess.PIPE,
            stderr=write_fd,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        os.close(write_fd)
    assert install_result.returncode == 2
    assert "Exception ignored" not in install_result.stdout
    assert "BrokenPipeError" not in install_result.stdout
    assert "Traceback" not in install_result.stdout
    assert "FlagMark recipe error:" not in install_result.stdout


@REQUIRES_HARNESS
def test_shadowing_fixtures_do_not_execute_or_forge_green(runner_env, tmp_path: Path) -> None:
    _installed_flagmark_or_skip()
    workspace, runner_temp, home = runner_env
    _install_shadowing_checkout(workspace, tmp_path)
    fakebin = tmp_path / "fakebin"
    before = _snapshot(workspace)
    env = _base_env(
        workspace,
        runner_temp,
        home,
        Path(sys.executable),
        extra={
            "PATH": f"{fakebin}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONPATH": str(workspace),
            "PIP_INDEX_URL": "https://example.invalid/simple",
            "PIP_FIND_LINKS": "https://example.invalid/links",
        },
    )
    steps = _steps_by_name()
    install = _run_step(steps[INSTALL_STEP_NAME], env, workspace)
    assert install.returncode == 0, install.stdout + install.stderr
    validate = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert validate.returncode == 0, validate.stdout + validate.stderr
    assert "OK: 0 errors, 0 warnings (exit 0)" in validate.stdout
    assert not _canary_path(tmp_path).exists(), "a shadowing fixture executed"
    assert _snapshot(workspace) == before

    # The same shadowed checkout must still fail red for a changed metric.
    metrics = workspace / "examples" / "generic-experiment" / "runs" / "tuned" / "metrics.json"
    metrics.write_text(metrics.read_text(encoding="utf-8").replace('"accuracy": 1.0', '"accuracy": 0.75'), encoding="utf-8")
    changed_before = _snapshot(workspace)
    validate = _run_step(steps[VALIDATE_STEP_NAME], env, workspace)
    assert validate.returncode == 1
    assert "FAIL: 4 errors, 0 warnings (exit 1)" in validate.stdout
    assert not _canary_path(tmp_path).exists()
    assert _snapshot(workspace) == changed_before
