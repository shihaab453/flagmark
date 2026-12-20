#!/usr/bin/env python3
"""Fixed launcher for the FlagMark composite verification Action.

The composite Action starts this file with ``python -I`` from the action
directory, never from the repository checkout. Inputs arrive only through
environment variables mapped by ``action.yml``. The launcher validates every
input before any network operation, installs FlagMark in an isolated temporary
directory outside the checkout, resolves the installed console entry point
from the interpreter scripts directory, and runs the existing read-only CLI
with fixed argument lists. Child output is wrapped in per-invocation random
stop-commands markers, and results are written only to the fixed Action
outputs.
"""

from __future__ import annotations

import dataclasses
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile

REPO_URL = "https://github.com/shihaab453/flagmark.git"
VERSION_RE = re.compile(
    r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?"
)
REVISION_RE = re.compile(r"[0-9a-f]{40}")
INSTALLED_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!-]*")
MAX_INPUT_LENGTH = 4096
MAX_VERSION_LENGTH = 200
MAX_METADATA_LENGTH = 200
GIT_ENV_DROP = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_CEILING_DIRECTORIES",
        "GIT_DISCOVERY_ACROSS_FILESYSTEM",
        "GIT_EXEC_PATH",
        "GIT_TEMPLATE_DIR",
        "GIT_SHALLOW_FILE",
        "GIT_GRAFT_FILE",
        "GIT_REPLACE_REF_BASE",
        "GIT_CONFIG",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_SYSTEM",
        "GIT_ASKPASS",
        "GIT_SSH_COMMAND",
        "GIT_PROXY_COMMAND",
    }
)
GIT_ENV_DROP_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
METADATA_SCRIPT = (
    "import importlib.metadata as metadata, json\n"
    "try:\n"
    "    value = metadata.version('flagmark')\n"
    "except Exception:\n"
    "    raise SystemExit(1)\n"
    "print(json.dumps({'version': value}))\n"
)


class ActionFailure(Exception):
    """A fixed, sanitized failure that maps to status error and exit code 2."""


@dataclasses.dataclass(frozen=True)
class Inputs:
    scope: str
    path: str
    strict: bool
    version: str | None
    source_revision: str | None


@dataclasses.dataclass(frozen=True)
class Outcome:
    exit_code: int
    status: str
    flagmark_version: str = ""


@dataclasses.dataclass(frozen=True)
class ChildResult:
    returncode: int | None
    stdout: str
    stderr: str
    start_failed: bool
    marker_failed: bool


def _failure(message: str) -> None:
    raise ActionFailure(message)


def _status_for(exit_code: int) -> str:
    if exit_code == 0:
        return "clean"
    if exit_code == 1:
        return "findings"
    return "error"


def _inside(path: str, root: str) -> bool:
    try:
        normalized_path = os.path.normcase(os.path.realpath(path))
        normalized_root = os.path.normcase(os.path.realpath(root))
        return os.path.commonpath([normalized_path, normalized_root]) == normalized_root
    except ValueError:
        return False


def _bounded_json(value: str, limit: int = MAX_METADATA_LENGTH) -> str:
    text = value
    if len(text) > limit:
        text = text[:limit] + "..."
    return json.dumps(text, ensure_ascii=True)


def _detach_broken_stream(stream: object) -> None:
    try:
        fileno = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, fileno)
        finally:
            os.close(devnull)
    except OSError:
        pass


def _log(line: str) -> None:
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        _detach_broken_stream(sys.stdout)
        _failure("Could not write Action output; exit code 2.")


def _log_error(message: str) -> bool:
    try:
        sys.stderr.write("FlagMark Action error: " + message + "\n")
        sys.stderr.flush()
        return True
    except (OSError, ValueError):
        _detach_broken_stream(sys.stderr)
        return False


def _write_marker(text: str) -> bool:
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
        return True
    except (OSError, ValueError):
        _detach_broken_stream(sys.stdout)
        return False


def _path_without_workspace(value: str, workspace_real: str) -> str:
    entries: list[str] = []
    for entry in value.split(os.pathsep):
        if entry and _inside(entry, workspace_real):
            continue
        entries.append(entry)
    return os.pathsep.join(entries)


def _scrubbed_env(workspace_real: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper.startswith("PIP_") or upper.startswith("PYTHON"):
            continue
        if upper in {"BASH_ENV", "ENV", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH"}:
            continue
        if upper.startswith("LD_") or upper.startswith("DYLD_"):
            continue
        if upper in GIT_ENV_DROP or upper.startswith(GIT_ENV_DROP_PREFIXES):
            continue
        if upper == "PATH":
            value = _path_without_workspace(value, workspace_real)
        env[key] = value
    return env


def _check_runtime() -> None:
    if sys.version_info < (3, 10):
        _failure("Python 3.10 or newer is required; exit code 2.")
    if not (sys.platform.startswith("linux") or sys.platform == "win32"):
        _failure("The FlagMark Action supports Linux and Windows runners only; exit code 2.")
    if not sys.executable or not os.path.isabs(sys.executable):
        _failure("The Python interpreter must be an absolute path; exit code 2.")


def _read_inputs() -> Inputs:
    scope = os.environ.get("FLAGMARK_INPUT_SCOPE", "")
    if scope not in {"experiment", "workspace"}:
        _failure("scope must be exactly experiment or workspace; exit code 2.")

    strict_raw = os.environ.get("FLAGMARK_INPUT_STRICT", "true")
    if strict_raw not in {"true", "false"}:
        _failure("strict must be exactly lowercase true or false; exit code 2.")
    strict = strict_raw == "true"

    version = os.environ.get("FLAGMARK_INPUT_VERSION", "")
    revision = os.environ.get("FLAGMARK_INPUT_SOURCE_REVISION", "")
    if bool(version) == bool(revision):
        _failure("Provide exactly one of version or source-revision; exit code 2.")

    if version:
        if len(version) > MAX_VERSION_LENGTH or not VERSION_RE.fullmatch(version):
            _failure("version must be an exact package version such as 0.2.0a2; exit code 2.")
        selected_version: str | None = version
        selected_revision: str | None = None
    else:
        if len(revision) != 40 or not REVISION_RE.fullmatch(revision):
            _failure(
                "source-revision must be exactly 40 lowercase hexadecimal characters; "
                "exit code 2."
            )
        selected_version = None
        selected_revision = revision

    raw_path = os.environ.get("FLAGMARK_INPUT_PATH", "")
    if not raw_path:
        _failure("path must name one path inside the checkout; exit code 2.")
    if len(raw_path) > MAX_INPUT_LENGTH:
        _failure("path is too long; exit code 2.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path):
        _failure("path must not contain control characters; exit code 2.")
    if os.path.isabs(raw_path) or raw_path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw_path):
        _failure("path must be relative to GITHUB_WORKSPACE; exit code 2.")
    if ".." in re.split(r"[\\/]+", raw_path):
        _failure("path must not contain traversal components; exit code 2.")

    return Inputs(
        scope=scope,
        path=raw_path,
        strict=strict,
        version=selected_version,
        source_revision=selected_revision,
    )


def _runner_paths() -> tuple[str, str]:
    workspace = os.environ.get("GITHUB_WORKSPACE", "")
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    if not workspace or not os.path.isabs(workspace):
        _failure("GITHUB_WORKSPACE must be an absolute path set by the runner; exit code 2.")
    if not runner_temp or not os.path.isabs(runner_temp):
        _failure("RUNNER_TEMP must be an absolute path set by the runner; exit code 2.")
    workspace_real = os.path.realpath(workspace)
    if _inside(runner_temp, workspace_real):
        _failure("RUNNER_TEMP must be outside GITHUB_WORKSPACE; exit code 2.")
    return workspace_real, runner_temp


def _resolve_target(workspace_real: str, raw_path: str) -> str:
    target = os.path.realpath(os.path.join(workspace_real, raw_path))
    try:
        relative = os.path.relpath(target, workspace_real)
    except ValueError:
        _failure("path must resolve inside GITHUB_WORKSPACE; exit code 2.")
    if (
        relative == os.pardir
        or relative.startswith(os.pardir + os.sep)
        or os.path.isabs(relative)
        or not _inside(target, workspace_real)
    ):
        _failure("path must resolve inside GITHUB_WORKSPACE; exit code 2.")
    return target


def _output_path() -> str | None:
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path or not os.path.isabs(path):
        return None
    workspace = os.environ.get("GITHUB_WORKSPACE", "")
    if workspace and os.path.isabs(workspace) and _inside(path, workspace):
        return None
    return path


def _write_outputs(path: str, outcome: Outcome) -> bool:
    version = outcome.flagmark_version
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in version) or len(version) > MAX_METADATA_LENGTH:
        return False
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"exit-code={outcome.exit_code}\n")
            handle.write(f"status={outcome.status}\n")
            handle.write(f"flagmark-version={version}\n")
    except OSError:
        return False
    return True


def _run_child(
    argv: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    capture: bool = False,
) -> ChildResult:
    token = secrets.token_hex(32)
    if not _write_marker(f"::stop-commands::{token}\n"):
        return ChildResult(None, "", "", False, True)

    returncode: int | None = None
    stdout = ""
    stderr = ""
    start_failed = False
    marker_failed = False
    try:
        try:
            if capture:
                completed = subprocess.run(
                    argv,
                    cwd=cwd,
                    env=env,
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                returncode = completed.returncode
                stdout = completed.stdout
                stderr = completed.stderr
            else:
                completed = subprocess.run(
                    argv,
                    cwd=cwd,
                    env=env,
                    check=False,
                    stderr=subprocess.STDOUT,
                )
                returncode = completed.returncode
        except OSError:
            start_failed = True
    finally:
        if not _write_marker(f"\n::{token}::\n"):
            marker_failed = True

    return ChildResult(returncode, stdout, stderr, start_failed, marker_failed)


def _create_work_root(runner_temp: str, workspace_real: str) -> str:
    try:
        work_root = tempfile.mkdtemp(prefix="flagmark-action-", dir=runner_temp)
    except OSError:
        _failure("Could not create the isolated temporary directory; exit code 2.")
    if _inside(work_root, workspace_real):
        shutil.rmtree(work_root, ignore_errors=True)
        _failure("The isolated temporary directory must be outside GITHUB_WORKSPACE; exit code 2.")
    return work_root


def _make_clean_dir(work_root: str, name: str, workspace_real: str) -> str:
    path = os.path.join(work_root, name)
    try:
        os.mkdir(path)
    except OSError:
        _failure("Could not create a clean working directory; exit code 2.")
    if _inside(path, workspace_real):
        _failure("The clean working directory must be outside GITHUB_WORKSPACE; exit code 2.")
    return path


def _enter_clean_cwd(path: str, workspace_real: str) -> None:
    path_real = os.path.realpath(path)
    if _inside(path_real, workspace_real):
        _failure("The working directory must be outside GITHUB_WORKSPACE; exit code 2.")
    try:
        os.chdir(path_real)
    except OSError:
        _failure("Could not change into the clean working directory; exit code 2.")


def _leave_work_root(runner_temp: str, workspace_real: str) -> None:
    safe = os.path.realpath(runner_temp)
    if _inside(safe, workspace_real):
        return
    try:
        os.chdir(safe)
    except OSError:
        pass


def _resolve_git(env: dict[str, str], workspace_real: str) -> str:
    git = shutil.which("git", path=env.get("PATH", ""))
    if not git:
        _failure("Could not run git to check out the requested source revision; exit code 2.")
    try:
        resolved = os.path.realpath(os.path.abspath(git))
    except OSError:
        _failure("Could not run git to check out the requested source revision; exit code 2.")
    if not os.path.isabs(resolved) or _inside(resolved, workspace_real):
        _failure(
            "The git executable must be an absolute path outside GITHUB_WORKSPACE; exit code 2."
        )
    try:
        git_stat = os.lstat(resolved)
    except OSError:
        _failure("Could not run git to check out the requested source revision; exit code 2.")
    if not stat.S_ISREG(git_stat.st_mode):
        _failure("The git executable must be a regular file; exit code 2.")
    return resolved


def _checkout_source(
    revision: str,
    work_root: str,
    run_dir: str,
    env: dict[str, str],
    workspace_real: str,
) -> str:
    source_dir = os.path.join(work_root, "source")
    if _inside(source_dir, workspace_real):
        _failure("The source checkout directory must be outside GITHUB_WORKSPACE; exit code 2.")
    git = _resolve_git(env, workspace_real)
    git_env = dict(env)
    git_env["GIT_TERMINAL_PROMPT"] = "0"

    clone = _run_child(
        [git, "clone", "--quiet", "--no-checkout", REPO_URL, source_dir],
        cwd=run_dir,
        env=git_env,
        capture=False,
    )
    if clone.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if clone.start_failed:
        _failure("Could not run git to check out the requested source revision; exit code 2.")
    if clone.returncode != 0:
        _failure("Could not check out the requested source revision; exit code 2.")

    checkout = _run_child(
        [git, "-C", source_dir, "checkout", "--quiet", "--detach", revision],
        cwd=run_dir,
        env=git_env,
        capture=False,
    )
    if checkout.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if checkout.start_failed:
        _failure("Could not run git to check out the requested source revision; exit code 2.")
    if checkout.returncode != 0:
        _failure("Could not check out the requested source revision; exit code 2.")

    verify = _run_child(
        [git, "-C", source_dir, "rev-parse", "HEAD"],
        cwd=run_dir,
        env=git_env,
        capture=True,
    )
    if verify.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if verify.start_failed:
        _failure("Could not run git to verify the source checkout; exit code 2.")
    if verify.returncode != 0:
        _failure("Could not verify the source checkout commit; exit code 2.")
    if verify.stdout.strip() != revision:
        _failure(
            "The verified source checkout commit does not match the requested "
            "source-revision; exit code 2."
        )
    return source_dir


def _pip_argv(version: str | None, source_dir: str | None) -> list[str]:
    argv = [
        sys.executable,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--disable-pip-version-check",
        "--no-input",
    ]
    if version is not None:
        argv.extend(["--only-binary=:all:", f"flagmark=={version}"])
    else:
        if source_dir is None:
            _failure("Missing source revision checkout; exit code 2.")
        argv.append(source_dir)
    return argv


def _install(
    inputs: Inputs,
    install_dir: str,
    env: dict[str, str],
    source_dir: str | None,
) -> None:
    argv = _pip_argv(inputs.version, source_dir)
    result = _run_child(argv, cwd=install_dir, env=env, capture=False)
    if result.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if result.start_failed:
        _failure("Could not start the isolated pip install; exit code 2.")
    if result.returncode != 0:
        if inputs.version is not None:
            _failure("Installing the pinned FlagMark distribution failed; exit code 2.")
        _failure("Installing FlagMark from the verified source revision failed; exit code 2.")


def _installed_version(run_dir: str, env: dict[str, str]) -> str:
    result = _run_child(
        [sys.executable, "-I", "-c", METADATA_SCRIPT],
        cwd=run_dir,
        env=env,
        capture=True,
    )
    if result.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if result.start_failed:
        _failure("Could not start the installed metadata query; exit code 2.")
    if result.returncode != 0:
        _failure("Could not read installed FlagMark distribution metadata; exit code 2.")
    try:
        payload = json.loads(result.stdout)
        version = payload["version"]
        if not isinstance(version, str):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        _failure("Could not read installed FlagMark distribution metadata; exit code 2.")
    if (
        not version
        or len(version) > MAX_METADATA_LENGTH
        or INSTALLED_VERSION_RE.fullmatch(version) is None
    ):
        _failure("Installed FlagMark version metadata is invalid; exit code 2.")
    return version


def _resolve_entry(workspace_real: str) -> str:
    scripts = sysconfig.get_path("scripts")
    if not scripts or not os.path.isabs(scripts):
        _failure("The interpreter scripts directory is not an absolute path; exit code 2.")
    name = "flagmark.exe" if os.name == "nt" else "flagmark"
    entry = os.path.join(scripts, name)
    try:
        entry_stat = os.lstat(entry)
    except OSError:
        _failure("The installed flagmark console entry point is missing; exit code 2.")
    if stat.S_ISLNK(entry_stat.st_mode):
        _failure("The installed flagmark console entry point must not be a symlink; exit code 2.")
    if not stat.S_ISREG(entry_stat.st_mode):
        _failure("The installed flagmark console entry point must be a regular file; exit code 2.")
    entry_real = os.path.realpath(entry)
    if not os.path.isabs(entry_real) or not os.path.isfile(entry_real) or os.path.islink(entry_real):
        _failure("The installed flagmark console entry point is not a regular file; exit code 2.")
    if _inside(entry_real, workspace_real):
        _failure(
            "The installed flagmark console entry point must be outside "
            "GITHUB_WORKSPACE; exit code 2."
        )
    return entry_real


def _version_output(
    entry: str,
    installed_version: str,
    run_dir: str,
    env: dict[str, str],
) -> str:
    result = _run_child(
        [entry, "--version"],
        cwd=run_dir,
        env=env,
        capture=True,
    )
    if result.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if result.start_failed:
        _failure("Could not start the installed flagmark console entry point; exit code 2.")
    if result.returncode != 0:
        _failure("The installed flagmark --version command failed; exit code 2.")
    output = result.stdout.strip()
    if not output or installed_version not in output:
        _failure("The installed flagmark --version output did not match the package version; exit code 2.")
    return output


def _validation_argv(entry: str, inputs: Inputs, target: str) -> list[str]:
    argv = [entry, inputs.scope, "validate"]
    if inputs.strict:
        argv.append("--strict")
    argv.extend(["--", target])
    return argv


def _validation(
    entry: str,
    inputs: Inputs,
    target: str,
    run_dir: str,
    env: dict[str, str],
) -> int:
    argv = _validation_argv(entry, inputs, target)
    result = _run_child(argv, cwd=run_dir, env=env, capture=False)
    if result.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if result.start_failed:
        _failure("Could not start the installed FlagMark console entry point; exit code 2.")
    if result.returncode in {0, 1, 2}:
        return result.returncode
    _failure("FlagMark validation exited unexpectedly or was terminated; exit code 2.")
    return 2


def _assurance(
    entry: str,
    target: str,
    run_dir: str,
    env: dict[str, str],
) -> None:
    argv = [entry, "experiment", "assurance", "--", target]
    result = _run_child(argv, cwd=run_dir, env=env, capture=False)
    if result.marker_failed:
        _failure("Could not write Action output; exit code 2.")
    if result.start_failed:
        _failure("Could not start the FlagMark assurance diagnostic; exit code 2.")
    if result.returncode != 0:
        _failure("FlagMark assurance diagnostic failed; exit code 2.")


def _run_action(
    inputs: Inputs,
    workspace_real: str,
    runner_temp: str,
    state: dict[str, str],
) -> Outcome:
    _log(
        "FlagMark Action: OS="
        + _bounded_json(platform.system(), 40)
        + " Python="
        + _bounded_json(
            f"{platform.python_implementation()} {platform.python_version()}",
            80,
        )
    )
    _log(
        f"FlagMark Action: scope={inputs.scope} strict={str(inputs.strict).lower()} "
        f"path={_bounded_json(inputs.path)}"
    )
    if inputs.version is not None:
        _log(f"FlagMark Action: requested-version={_bounded_json(inputs.version)}")
    else:
        _log(f"FlagMark Action: requested-source-revision={inputs.source_revision}")

    target = _resolve_target(workspace_real, inputs.path)
    work_root = _create_work_root(runner_temp, workspace_real)
    try:
        install_dir = _make_clean_dir(work_root, "install", workspace_real)
        run_dir = _make_clean_dir(work_root, "run", workspace_real)
        _enter_clean_cwd(run_dir, workspace_real)
        env = _scrubbed_env(workspace_real)
        for key in env:
            if key.upper() == "PATH":
                os.environ[key] = env[key]

        source_dir: str | None = None
        if inputs.source_revision is not None:
            source_dir = _checkout_source(
                inputs.source_revision,
                work_root,
                run_dir,
                env,
                workspace_real,
            )
            _log(
                "FlagMark Action: verified-source-revision="
                + inputs.source_revision
            )

        _install(inputs, install_dir, env, source_dir)
        installed_version = _installed_version(run_dir, env)
        if inputs.version is not None and installed_version != inputs.version:
            _failure(
                "The installed FlagMark version does not match the requested version; "
                "exit code 2."
            )
        state["flagmark_version"] = installed_version
        _log(f"FlagMark Action: installed-version={_bounded_json(installed_version)}")

        entry = _resolve_entry(workspace_real)
        version_output = _version_output(entry, installed_version, run_dir, env)
        _log(f"FlagMark Action: version-output={_bounded_json(version_output)}")

        exit_code = _validation(entry, inputs, target, run_dir, env)
        if exit_code == 0 and inputs.scope == "experiment":
            _assurance(entry, target, run_dir, env)
            _log(
                "FlagMark Action: assurance=completed "
                "(non-gating diagnostic; categories are not a policy gate)"
            )
        elif exit_code == 0 and inputs.scope == "workspace":
            _log(
                "FlagMark Action: assurance=skipped "
                "(workspace scope has no workspace-level assurance diagnostic)"
            )
        return Outcome(exit_code, _status_for(exit_code), state["flagmark_version"])
    finally:
        _leave_work_root(runner_temp, workspace_real)
        shutil.rmtree(work_root, ignore_errors=True)


def main() -> int:
    output_path = _output_path()
    if output_path is None:
        _log_error("GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2.")
        return 2

    state = {"flagmark_version": ""}
    try:
        _check_runtime()
        inputs = _read_inputs()
        workspace_real, runner_temp = _runner_paths()
        outcome = _run_action(inputs, workspace_real, runner_temp, state)
    except ActionFailure as error:
        _log_error(str(error))
        outcome = Outcome(2, "error", state["flagmark_version"])
    except Exception:
        _log_error("unexpected launcher failure; exit code 2.")
        outcome = Outcome(2, "error", state["flagmark_version"])

    final_line = (
        f"FlagMark Action: exit-code={outcome.exit_code} status={outcome.status} "
        f"flagmark-version={_bounded_json(outcome.flagmark_version)}"
    )
    try:
        _log(final_line)
    except ActionFailure:
        outcome = Outcome(2, "error", state["flagmark_version"])
        _log_error("Could not write Action output; exit code 2.")

    if not _write_outputs(output_path, outcome):
        _log_error("Could not write GITHUB_OUTPUT; exit code 2.")
        return 2
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
