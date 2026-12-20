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
outputs and a bounded Markdown summary.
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
import threading
import unicodedata

REPO_URL = "https://github.com/shihaab453/flagmark.git"
VERSION_RE = re.compile(
    r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?"
)
REVISION_RE = re.compile(r"[0-9a-f]{40}")
INSTALLED_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!-]*")
MAX_INPUT_LENGTH = 4096
MAX_VERSION_LENGTH = 200
MAX_METADATA_LENGTH = 200
MAX_JSON_CAPTURE_BYTES = 2097152
MAX_SUMMARY_BYTES = 32768
MAX_STEP_SUMMARY_FILE_BYTES = 1048576
STEP_SUMMARY_CORRECTION_RESERVE = 256
MAX_FINDING_ROWS = 50
MAX_MEMBER_ROWS = 25
MAX_CLAIM_ROWS = 25
MAX_SUBJECT = 120
MAX_PATH = 240
MAX_MESSAGE = 300
MAX_HINT = 300
MAX_CODE = 80
MAX_ID = 120
MAX_LABEL = 80
CAPTURE_LIMIT_REASON = "Validation JSON exceeded the 2097152 byte capture limit."
MALFORMED_JSON_REASON = "Validation output was not complete JSON."
CONSISTENCY_REASON = (
    "Validation JSON was missing required fields, inconsistent, or had an unexpected format."
)
CORRECTION_LINE = (
    "_Correction: Action output failed while writing the summary or outputs; "
    "final Action status is error (exit 2)._\n"
)
CORRECTION_LINE_BYTES = CORRECTION_LINE.encode("utf-8")
OUTPUT_ERROR = "Could not write Action output; exit code 2."
OUTPUT_CORRECTION_ERROR = "Could not write the Action output correction; exit code 2."
STEP_SUMMARY_ERROR = "Could not write the Action step summary; exit code 2."
STEP_SUMMARY_CORRECTION_ERROR = (
    "Could not append the Action step summary correction; exit code 2."
)
GITHUB_OUTPUT_ERROR = "Could not write GITHUB_OUTPUT; exit code 2."
OVERRIDE_ERROR = "Could not append GITHUB_OUTPUT error overrides; exit code 2."
STARTUP_OUTPUT_ERROR = (
    "GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2."
)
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
ESCAPE_CHARS = frozenset("\\|[]`*_~:@#!")
LOCAL_PREFIXES = (
    "home",
    "Users",
    "tmp",
    "var",
    "private",
    "opt",
    "mnt",
    "workspace",
    "github",
    "runner",
    "builds",
    "root",
    "etc",
    "usr",
    "srv",
    "data",
)
_PATH_TOKEN = r"[^\s'\"`(){}\[\],;<>|=]+"
ABS_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_.~-])(?:"
    r"[A-Za-z]:[\\/]" + _PATH_TOKEN + r"|"
    r"\\\\" + _PATH_TOKEN + r"|"
    r"(?<![:/])//" + _PATH_TOKEN + r"|"
    r"/(?:" + "|".join(re.escape(prefix) for prefix in LOCAL_PREFIXES) + r")/" + _PATH_TOKEN +
    r")"
)
_POINTER_SEGMENT_RE = re.compile(r"[A-Za-z0-9_~-]+\Z")
_STDOUT_BROKEN = False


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


@dataclasses.dataclass(frozen=True)
class ValidationRun:
    ran: bool = False
    returncode: int | None = None
    stdout_bytes: bytes = b""
    capture_overflow: bool = False
    output_failed: bool = False
    start_failed: bool = False
    marker_failed: bool = False


@dataclasses.dataclass(frozen=True)
class StepSummaryResult:
    ok: bool
    path: str | None
    maybe_written: bool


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
    global _STDOUT_BROKEN
    if stream is sys.stdout:
        _STDOUT_BROKEN = True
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
    try:
        replacement = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        return
    if stream is sys.stdout:
        sys.stdout = replacement
    elif stream is sys.stderr:
        sys.stderr = replacement


def _write_stdout_bytes(data: bytes) -> None:
    stream = sys.stdout
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(data)
        buffer.flush()
    else:
        stream.write(data.decode("utf-8", "replace"))
        stream.flush()


def _write_text_line(line: str) -> bool:
    if _STDOUT_BROKEN:
        return False
    try:
        _write_stdout_bytes((line + "\n").encode("utf-8"))
        return True
    except (OSError, ValueError):
        _detach_broken_stream(sys.stdout)
        return False


def _log(line: str) -> None:
    if not _write_text_line(line):
        _failure(OUTPUT_ERROR)


def _log_error(message: str) -> bool:
    try:
        sys.stderr.write("FlagMark Action error: " + message + "\n")
        sys.stderr.flush()
        return True
    except (OSError, ValueError):
        _detach_broken_stream(sys.stderr)
        return False


def _write_marker(text: str) -> bool:
    if _STDOUT_BROKEN:
        return False
    try:
        _write_stdout_bytes(text.encode("utf-8"))
        return True
    except (OSError, ValueError):
        _detach_broken_stream(sys.stdout)
        return False


def _emit_framed_bytes(data: bytes) -> bool:
    if _STDOUT_BROKEN:
        return False
    token = secrets.token_hex(32)
    try:
        _write_stdout_bytes(f"::stop-commands::{token}\n".encode("ascii"))
        _write_stdout_bytes(data)
        _write_stdout_bytes(f"\n::{token}::\n".encode("ascii"))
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
    if (
        not path
        or "\x00" in path
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
        or not os.path.isabs(path)
    ):
        return None
    workspace = os.environ.get("GITHUB_WORKSPACE", "")
    if workspace and os.path.isabs(workspace) and _inside(path, workspace):
        return None
    return path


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


def _run_validation(
    entry: str,
    inputs: Inputs,
    target: str,
    run_dir: str,
    env: dict[str, str],
) -> ValidationRun:
    argv = _validation_argv(entry, inputs, target)
    token = secrets.token_hex(32)
    if not _write_marker(f"::stop-commands::{token}\n"):
        return ValidationRun(
            ran=False,
            output_failed=True,
            marker_failed=True,
        )

    stream_state = {"output_failed": False}
    lock = threading.Lock()
    capture = bytearray()
    totals = {"stdout": 0}
    overflow = {"value": False}

    def tee(chunk: bytes) -> None:
        with lock:
            if stream_state["output_failed"]:
                return
            try:
                _write_stdout_bytes(chunk)
            except (OSError, ValueError):
                stream_state["output_failed"] = True
                _detach_broken_stream(sys.stdout)

    def drain(pipe: object, capture_stdout: bool) -> None:
        try:
            while True:
                chunk = pipe.read(65536)  # type: ignore[attr-defined]
                if not chunk:
                    break
                if capture_stdout:
                    totals["stdout"] += len(chunk)
                    if totals["stdout"] > MAX_JSON_CAPTURE_BYTES:
                        overflow["value"] = True
                    if len(capture) < MAX_JSON_CAPTURE_BYTES:
                        remaining = MAX_JSON_CAPTURE_BYTES - len(capture)
                        capture.extend(chunk[:remaining])
                tee(chunk)
        except (OSError, ValueError):
            pass
        finally:
            try:
                pipe.close()  # type: ignore[attr-defined]
            except OSError:
                pass

    process: subprocess.Popen[bytes] | None = None
    start_failed = False
    try:
        process = subprocess.Popen(
            argv,
            cwd=run_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError:
        start_failed = True

    returncode: int | None = None
    if process is not None:
        stdout_thread = threading.Thread(
            target=drain, args=(process.stdout, True), daemon=True
        )
        stderr_thread = threading.Thread(
            target=drain, args=(process.stderr, False), daemon=True
        )
        stdout_thread.start()
        stderr_thread.start()
        returncode = process.wait()
        stdout_thread.join()
        stderr_thread.join()

    marker_failed = bool(stream_state["output_failed"])
    if not marker_failed:
        if not _write_marker(f"\n::{token}::\n"):
            marker_failed = True
            stream_state["output_failed"] = True
    return ValidationRun(
        ran=not start_failed,
        returncode=returncode,
        stdout_bytes=bytes(capture),
        capture_overflow=overflow["value"],
        output_failed=bool(stream_state["output_failed"]),
        start_failed=start_failed,
        marker_failed=marker_failed,
    )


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
        _failure(OUTPUT_ERROR)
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
        _failure(OUTPUT_ERROR)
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
        _failure(OUTPUT_ERROR)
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
        _failure(OUTPUT_ERROR)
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
        _failure(OUTPUT_ERROR)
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
        _failure(OUTPUT_ERROR)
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
    argv.extend(["--json", "--", target])
    return argv


def _assurance(
    entry: str,
    target: str,
    run_dir: str,
    env: dict[str, str],
) -> ChildResult:
    argv = [entry, "experiment", "assurance", "--", target]
    return _run_child(argv, cwd=run_dir, env=env, capture=False)


# ---------------------------------------------------------------------------
# Q09 summary builder, sanitizer, redaction and validation consistency
# ---------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        value = str(value)
    text = unicodedata.normalize("NFC", value)
    truncated = len(text) > limit
    if truncated:
        text = text[:limit]
    out: list[str] = []
    for index, ch in enumerate(text):
        if not ch.isprintable():
            code = ord(ch)
            if code <= 0xFF:
                out.append("\\x%02x" % code)
            elif code <= 0xFFFF:
                out.append("\\u%04x" % code)
            else:
                out.append("\\U%08x" % code)
        elif ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == "@":
            out.append("\\x40")
        elif ch in ESCAPE_CHARS:
            out.append("\\" + ch)
        elif ch == "." and text[max(0, index - 3) : index].lower() == "www":
            out.append("\\.")
        else:
            out.append(ch)
    result = "".join(out)
    if truncated:
        if text[-3:].lower() == "www":
            result += "\\..."
        else:
            result += "..."
    return result


def _is_json_pointer_like_data_path(token: str) -> bool:
    if not token.startswith("/data/"):
        return False
    segments = token[1:].split("/")
    if len(segments) < 3:
        return False
    if any(_POINTER_SEGMENT_RE.fullmatch(segment) is None for segment in segments):
        return False
    return any(segment.isdigit() for segment in segments[1:])


def _redact_abs_match(match: re.Match[str]) -> str:
    token = match.group(0)
    if _is_json_pointer_like_data_path(token):
        return token
    return "<absolute-path>"


def _redact_text(value: str, roots: list[tuple[str, str]], exact_paths: list[str]) -> str:
    text = value
    for needle, replacement in sorted(roots, key=lambda item: len(item[0]), reverse=True):
        if needle:
            text = text.replace(needle, replacement)
    for path in sorted(set(exact_paths), key=len, reverse=True):
        if path:
            text = text.replace(path, "<redacted-path>")
    return ABS_PREFIX_RE.sub(_redact_abs_match, text)


def _is_abs_like(raw: str) -> bool:
    return (
        raw.startswith(("/", "\\"))
        or bool(re.match(r"^[A-Za-z]:", raw))
        or raw.startswith("//")
    )


def _is_unc_or_device_path(raw: str) -> bool:
    return len(raw) >= 2 and raw[0] in "/\\" and raw[1] in "/\\"


def _lexically_inside(path: str, root: str) -> bool:
    try:
        normalized_path = os.path.normcase(os.path.normpath(path))
        normalized_root = os.path.normcase(os.path.normpath(root))
        return os.path.commonpath([normalized_path, normalized_root]) == normalized_root
    except (OSError, ValueError):
        return False


def _safe_relative_member(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        return ""
    if _is_abs_like(raw) or any(not ch.isprintable() for ch in raw):
        return ""
    if "\\" in raw or ":" in raw:
        return ""
    if raw == ".":
        return ""
    segments = raw.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return ""
    return raw


def _encode_segment(segment: str) -> str:
    out: list[str] = []
    for ch in segment:
        if ch.isascii() and (ch.isalnum() or ch in "-._~"):
            out.append(ch)
        else:
            for byte in ch.encode("utf-8"):
                out.append("%%%02X" % byte)
    return "".join(out)


def _render_path(
    raw: object,
    workspace_real: str,
    exact_paths: list[str],
    base_rel: str = "",
    member_rel: str = "",
    roots: list[tuple[str, str]] | None = None,
) -> str:
    if raw is None:
        return "none"
    if not isinstance(raw, str):
        raw = str(raw)
    if not raw:
        return "<redacted-path>"
    if any(not ch.isprintable() for ch in raw):
        return "<redacted-path>"
    if _is_abs_like(raw):
        if _is_unc_or_device_path(raw):
            exact_paths.append(raw)
            return "<redacted-path>"
        rel: str | None = None
        if _lexically_inside(raw, workspace_real):
            try:
                resolved = os.path.realpath(raw)
                if _lexically_inside(resolved, workspace_real):
                    candidate_rel = os.path.relpath(resolved, workspace_real)
                    posix = candidate_rel.replace(os.sep, "/")
                    if (
                        not _is_abs_like(posix)
                        and ".." not in posix.split("/")
                        and not any(not ch.isprintable() for ch in posix)
                    ):
                        rel = posix
            except (OSError, ValueError):
                pass
        if rel is None:
            exact_paths.append(raw)
            return "<redacted-path>"
    else:
        parts = [part for part in (base_rel, member_rel, raw) if part]
        rel = "/".join(parts)
        if any(not ch.isprintable() for ch in rel):
            return "<redacted-path>"
    redacted_rel = _redact_text(rel, roots or [], exact_paths)
    segments = rel.split("/")
    link_ok = (
        bool(rel)
        and redacted_rel == rel
        and not rel.startswith("/")
        and "\\" not in rel
        and ":" not in rel
        and "\x00" not in rel
        and not any(seg in ("", ".", "..") for seg in segments)
        and not any(not ch.isprintable() for ch in rel)
    )
    if not link_ok:
        if redacted_rel and not any(not ch.isprintable() for ch in redacted_rel):
            return _safe_text(redacted_rel, MAX_PATH)
        return "<redacted-path>"
    display = _safe_text(rel, MAX_PATH)
    candidate = os.path.join(workspace_real, *segments)
    try:
        exists = os.path.exists(candidate) and _inside(candidate, workspace_real)
    except OSError:
        exists = False
    if not exists:
        return display
    target = "/".join(_encode_segment(segment) for segment in segments)
    return f"[{display}]({target})"


def _valid_finding_shape(
    finding: object,
    *,
    require_hint: bool,
    allow_hint: bool,
) -> tuple[bool, str | None]:
    if not isinstance(finding, dict):
        return False, None
    code = finding.get("code")
    if not isinstance(code, str) or not code:
        return False, None
    severity = finding.get("severity")
    if severity not in {"error", "warning", "info"}:
        return False, None
    if not isinstance(finding.get("message"), str):
        return False, None
    for key in ("subject", "path"):
        if key not in finding:
            return False, None
        value = finding.get(key)
        if value is not None and not isinstance(value, str):
            return False, None
    if require_hint and "hint" not in finding:
        return False, None
    if allow_hint and "hint" in finding:
        hint = finding.get("hint")
        if hint is not None and not isinstance(hint, str):
            return False, None
    return True, severity


def _valid_experiment(data: dict, returncode: int, strict: bool) -> bool:
    if not isinstance(data, dict):
        return False
    if not isinstance(data.get("manifest"), str):
        return False
    exit_code = data.get("exit_code")
    if not _is_int(exit_code) or exit_code != returncode:
        return False
    ok = data.get("ok")
    if type(ok) is not bool or ok != (returncode == 0):
        return False
    counts = data.get("counts")
    findings = data.get("findings")
    if not isinstance(counts, dict) or not isinstance(findings, list):
        return False
    for key in ("error", "warning", "info"):
        value = counts.get(key)
        if not _is_int(value) or value < 0:
            return False
    seen = {"error": 0, "warning": 0, "info": 0}
    for finding in findings:
        valid, severity = _valid_finding_shape(
            finding, require_hint=True, allow_hint=True
        )
        if not valid or severity is None:
            return False
        seen[severity] += 1
    for key in seen:
        if seen[key] != counts[key]:
            return False
    if returncode == 0:
        if counts["error"] != 0:
            return False
        if strict and counts["warning"] != 0:
            return False
    elif returncode == 1:
        if not (counts["error"] > 0 or (strict and counts["warning"] > 0)):
            return False
    elif returncode == 2:
        pass
    else:
        return False
    return True


def _valid_workspace(data: dict, returncode: int, strict: bool) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("format") != "rungraph-validate":
        return False
    if data.get("version") != "0.1" or not isinstance(data.get("version"), str):
        return False
    exit_code = data.get("exit_code")
    if not _is_int(exit_code) or exit_code != returncode or returncode not in {0, 1}:
        return False
    members = data.get("members")
    claims = data.get("claims")
    impact = data.get("impact")
    if not isinstance(members, list) or not isinstance(claims, list) or not isinstance(impact, list):
        return False
    member_ids: set[str] = set()
    total_error = 0
    total_warning = 0
    any_load_error = False
    for member in members:
        if not isinstance(member, dict):
            return False
        member_id = member.get("id")
        if not isinstance(member_id, str) or not member_id or member_id in member_ids:
            return False
        member_ids.add(member_id)
        if not isinstance(member.get("path"), str):
            return False
        if "schema_version" not in member:
            return False
        schema_version = member.get("schema_version")
        if schema_version is not None and not isinstance(schema_version, str):
            return False
        if "load_error" not in member:
            return False
        load_error = member.get("load_error")
        if load_error is not None and (not isinstance(load_error, str) or not load_error):
            return False
        if load_error is not None:
            any_load_error = True
        counts = member.get("counts")
        findings = member.get("findings")
        if not isinstance(counts, dict) or set(counts) != {"error", "warning"}:
            return False
        for key in ("error", "warning"):
            value = counts.get(key)
            if not _is_int(value) or value < 0:
                return False
        if not isinstance(findings, list):
            return False
        seen = {"error": 0, "warning": 0, "info": 0}
        for finding in findings:
            valid, severity = _valid_finding_shape(
                finding, require_hint=False, allow_hint=True
            )
            if not valid or severity is None:
                return False
            seen[severity] += 1
        if seen["error"] != counts["error"] or seen["warning"] != counts["warning"]:
            return False
        if load_error is not None and (
            counts["error"] != 0
            or counts["warning"] != 0
            or seen["error"] != 0
            or seen["warning"] != 0
        ):
            return False
        total_error += counts["error"]
        total_warning += counts["warning"]

    allowed_labels = {
        "unresolved",
        "contradiction-recorded",
        "at-risk",
        "supported",
        "uncited",
    }
    precedence = (
        "unresolved",
        "contradiction-recorded",
        "at-risk",
        "supported",
        "uncited",
    )
    claim_ids: set[str] = set()
    has_non_supported_claim = False
    for claim in claims:
        if not isinstance(claim, dict):
            return False
        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or not claim_id or claim_id in claim_ids:
            return False
        claim_ids.add(claim_id)
        if "member" not in claim:
            return False
        member = claim.get("member")
        if member is not None and not isinstance(member, str):
            return False
        if not isinstance(claim.get("text"), str):
            return False
        labels = claim.get("labels")
        if not isinstance(labels, list):
            return False
        seen_labels: set[str] = set()
        for label in labels:
            if (
                not isinstance(label, str)
                or not label
                or label not in allowed_labels
                or label in seen_labels
            ):
                return False
            seen_labels.add(label)
        claim_label = claim.get("label")
        if not isinstance(claim_label, str):
            return False
        expected_label = next(
            (item for item in precedence if item in seen_labels), "uncited"
        )
        if claim_label != expected_label:
            return False
        if claim_label != "supported":
            has_non_supported_claim = True

    for item in impact:
        if not isinstance(item, dict):
            return False
        member = item.get("member")
        if not isinstance(member, str) or member not in member_ids:
            return False
        for key in ("subject", "node", "code"):
            value = item.get(key)
            if not isinstance(value, str) or not value:
                return False
        item_claims = item.get("claims")
        if not isinstance(item_claims, list):
            return False
        seen_claim_ids: set[str] = set()
        for claim_id in item_claims:
            if (
                not isinstance(claim_id, str)
                or claim_id not in claim_ids
                or claim_id in seen_claim_ids
            ):
                return False
            seen_claim_ids.add(claim_id)

    if returncode == 0:
        if any_load_error or total_error != 0:
            return False
        if strict and total_warning != 0:
            return False
    elif returncode == 1:
        if not (
            total_error > 0
            or any_load_error
            or (strict and total_warning > 0)
            or has_non_supported_claim
        ):
            return False
    else:
        return False
    return True


def _valid_workspace_error(data: dict, returncode: int) -> bool:
    if not isinstance(data, dict) or data.get("format") != "rungraph-error":
        return False
    exit_code = data.get("exit_code")
    if not _is_int(exit_code) or exit_code != returncode or returncode != 2:
        return False
    error = data.get("error")
    if not isinstance(error, dict):
        return False
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str) or not code:
        return False
    if not isinstance(message, str):
        return False
    return True


def _decode_validation_stdout(validation: dict) -> str:
    raw = validation.get("stdout", "")
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    if isinstance(raw, str):
        return raw
    raise TypeError


def _evaluate_validation(
    scope: object,
    strict: object,
    validation: object,
) -> tuple[str | None, dict | None, str | None]:
    if not isinstance(validation, dict):
        return None, None, None
    if not validation.get("ran"):
        return None, None, None
    returncode = validation.get("returncode")
    if not _is_int(returncode) or returncode not in {0, 1, 2}:
        return None, None, None
    if validation.get("capture_overflow"):
        return None, None, CAPTURE_LIMIT_REASON
    try:
        stdout = _decode_validation_stdout(validation)
        candidate = json.loads(stdout)
    except (UnicodeDecodeError, ValueError, TypeError):
        return None, None, MALFORMED_JSON_REASON
    if not isinstance(candidate, dict):
        return None, None, CONSISTENCY_REASON
    if scope == "experiment" and isinstance(strict, bool):
        if _valid_experiment(candidate, returncode, strict):
            return "experiment", candidate, None
    elif scope == "workspace" and isinstance(strict, bool):
        if _valid_workspace(candidate, returncode, strict):
            return "workspace", candidate, None
        if _valid_workspace_error(candidate, returncode):
            return "workspace-error", candidate, None
    return None, None, CONSISTENCY_REASON


def _render_omission_line(
    finding_omitted: int, member_omitted: int, claim_omitted: int
) -> str:
    parts: list[str] = []
    if finding_omitted:
        parts.append(f"{finding_omitted} finding(s)")
    if member_omitted:
        parts.append(f"{member_omitted} workspace member(s)")
    if claim_omitted:
        parts.append(f"{claim_omitted} affected claim(s)")
    return (
        "_Summary truncated: omitted "
        + ", ".join(parts)
        + "; see the job log for the complete output._"
    )


def _build_summary_bundle(state: dict, outcome: Outcome) -> dict:
    validation = state.get("validation", ValidationRun())
    inputs = state.get("inputs")
    return {
        "workspace_real": state.get("workspace_real") or os.getcwd(),
        "workspace_raw": state.get("workspace_raw", ""),
        "runner_temp": state.get("runner_temp", ""),
        "work_root": state.get("work_root", ""),
        "install_dir": state.get("install_dir", ""),
        "run_dir": state.get("run_dir", ""),
        "target_rel": state.get("target_rel", ""),
        "experiment_base_rel": state.get("experiment_base_rel", ""),
        "scope": inputs.scope if inputs is not None else None,
        "path": inputs.path if inputs is not None else None,
        "strict": inputs.strict if inputs is not None else None,
        "flagmark_version": outcome.flagmark_version,
        "action_exit_code": outcome.exit_code,
        "action_status": outcome.status,
        "assurance_status": state.get("assurance_status", "not_run"),
        "failure_reason": state.get("failure_reason"),
        "validation": {
            "ran": validation.ran,
            "returncode": validation.returncode,
            "stdout": validation.stdout_bytes,
            "capture_overflow": validation.capture_overflow,
        },
        "evaluation": state.get("evaluation"),
    }


def _build_summary(bundle: dict) -> str:
    workspace_input = bundle["workspace_real"]
    workspace_real = os.path.realpath(workspace_input) if workspace_input else os.getcwd()
    roots: list[tuple[str, str]] = []
    exact_paths: list[str] = []

    def add_root(value: object, replacement: str) -> None:
        if not isinstance(value, str) or not value:
            return
        candidates = [value]
        if os.path.isabs(value):
            try:
                candidates.append(os.path.realpath(value))
            except OSError:
                pass
        if os.name == "nt":
            candidates.extend(item.replace("/", "\\") for item in list(candidates))
        for candidate in set(candidates):
            if candidate:
                roots.append((candidate, replacement))

    add_root(workspace_real, "<workspace>")
    add_root(bundle.get("workspace_raw"), "<workspace>")
    for key in ("runner_temp", "work_root", "install_dir", "run_dir"):
        add_root(bundle.get(key), "<runner-temp>")

    scope = bundle.get("scope")
    path_input = bundle.get("path")
    target_rel = bundle.get("target_rel", "")
    if isinstance(bundle.get("experiment_base_rel"), str):
        base_rel = bundle["experiment_base_rel"].strip("/")
    elif isinstance(target_rel, str):
        base_rel = target_rel.strip("/")
    else:
        base_rel = ""
    strict = bundle.get("strict")
    version = bundle.get("flagmark_version") or ""
    outcome_exit = bundle["action_exit_code"]
    outcome_status = bundle["action_status"]
    failure_reason = bundle.get("failure_reason")
    assurance = bundle.get("assurance_status", "not_run")
    validation = bundle.get("validation") or {}
    ran = bool(validation.get("ran"))
    returncode = validation.get("returncode")
    valid_returncode = returncode if _is_int(returncode) and returncode in {0, 1, 2} else None
    returncode_label = valid_returncode if valid_returncode is not None else "unknown"

    evaluation = bundle.get("evaluation")
    if evaluation is not None:
        parsed_kind, parsed, parse_error = evaluation
    else:
        parsed_kind, parsed, parse_error = _evaluate_validation(
            scope,
            strict,
            validation,
        )

    if parsed_kind in ("experiment", "workspace") and parsed is not None:
        path_candidates: list[object] = []
        if parsed_kind == "experiment":
            for finding in parsed["findings"]:
                path_candidates.append(finding.get("path"))
        else:
            for member in parsed["members"]:
                path_candidates.append(member.get("path"))
                for finding in member["findings"]:
                    path_candidates.append(finding.get("path"))
        for candidate_path in path_candidates:
            if isinstance(candidate_path, str) and _is_abs_like(candidate_path):
                exact_paths.append(candidate_path)

    header: list[str] = ["# FlagMark verification summary", ""]
    header.append(
        f"- Action status: {_safe_text(outcome_status, 20)} (exit code {outcome_exit})"
    )
    if ran:
        header.append(f"- Validation CLI exit code: {returncode_label}")
    else:
        header.append("- Validation CLI exit code: not run")
    if isinstance(scope, str) and scope in ("experiment", "workspace"):
        header.append(f"- Scope: {scope}")
    else:
        header.append("- Scope: not validated")
    if isinstance(path_input, str) and path_input:
        header.append(
            f"- Path: {_safe_text(_redact_text(path_input, roots, exact_paths), MAX_PATH)}"
        )
    else:
        header.append("- Path: not validated")
    if isinstance(strict, bool):
        header.append(f"- Strict: {'true' if strict else 'false'}")
    else:
        header.append("- Strict: not validated")
    if version:
        header.append(
            f"- FlagMark version: "
            f"{_safe_text(_redact_text(version, roots, exact_paths), MAX_METADATA_LENGTH)}"
        )
    else:
        header.append("- FlagMark version: not installed")
    assurance_labels = {
        "completed": "completed (non-gating)",
        "skipped": "skipped (workspace scope)",
        "failed": "failed",
        "not_run": "not run",
    }
    header.append(
        f"- Assurance diagnostic: {assurance_labels.get(assurance, 'not run')}"
    )
    header.append("")

    header.extend(["## Result", ""])
    if outcome_status == "clean":
        if strict is False:
            header.append(
                "Validation exited 0 with strict disabled. Warnings shown below did not fail this run; "
                "this is not a claim of scientific validity. Scientific validity: not evaluated."
            )
        else:
            header.append(
                "Validation exited 0 under the selected checks in this run. Recorded evidence is consistent "
                "with the manifest; this is not a claim of scientific validity. Scientific validity: not evaluated."
            )
    elif outcome_status == "findings":
        header.append(
            "Validation exited 1 with evidence findings or strict warnings. Changed evidence is not necessarily "
            "a false scientific claim: the manifest no longer matches the checked bytes or values. Review the "
            "findings and either restore the recorded evidence or intentionally update and review the manifest "
            "with the normal authoring tools. Scientific validity: not evaluated."
        )
    else:
        if not ran:
            header.append(
                "The Action could not run validation (error exit 2). No clean result is claimed. "
                "Scientific validity: not evaluated."
            )
        elif assurance == "failed":
            header.append(
                "Validation exited 0, but the non-gating assurance diagnostic failed. The Action reports error "
                "(exit 2) and does not claim success. Scientific validity: not evaluated."
            )
        elif parse_error is not None:
            header.append(
                f"Validation exited {returncode_label}, but the Action could not verify a complete and consistent result. "
                "The Action reports error (exit 2) and does not claim success. Scientific validity: not evaluated."
            )
        elif valid_returncode == 2:
            header.append(
                "Validation could not check the evidence (exit 2). This is a could-not-check result, not a clean "
                "result. Scientific validity: not evaluated."
            )
        else:
            header.append(
                "The Action reports error (exit 2) and does not claim success. Scientific validity: not evaluated."
            )
    header.append("")

    if parsed_kind == "workspace-error" and parsed is not None:
        error = parsed["error"]
        code = _safe_text(_redact_text(error["code"], roots, exact_paths), MAX_CODE)
        message = _safe_text(
            _redact_text(error["message"], roots, exact_paths), MAX_MESSAGE
        )
        header.extend(["## Failure", "", f"{code}: {message}", ""])
    elif failure_reason:
        reason = _safe_text(
            _redact_text(failure_reason, roots, exact_paths), MAX_MESSAGE
        )
        header.extend(["## Failure", "", reason, ""])
    elif parse_error is not None and outcome_status == "error" and parsed_kind is None:
        header.extend(
            [
                "## Failure",
                "",
                _safe_text(_redact_text(parse_error, roots, exact_paths), MAX_MESSAGE),
                "",
            ]
        )

    member_lines: list[str] = []
    total_members = 0
    if parsed_kind == "workspace" and parsed is not None:
        members = parsed["members"]
        total_members = len(members)
        shown_members_for_lines = members[:MAX_MEMBER_ROWS]
        member_lines = [
            "| Member | Path | Errors | Warnings | Load error |",
            "| --- | --- | --- | --- | --- |",
        ]
        for member in shown_members_for_lines:
            member_id = _safe_text(
                _redact_text(member["id"], roots, exact_paths), MAX_ID
            )
            member_path = _render_path(
                member["path"], workspace_real, exact_paths, base_rel, roots=roots
            )
            errors = member["counts"]["error"]
            warnings = member["counts"]["warning"]
            load_error = member["load_error"]
            if load_error is None:
                load_error_text = "none"
            else:
                load_error_text = _safe_text(
                    _redact_text(load_error, roots, exact_paths), MAX_MESSAGE
                )
            member_lines.append(
                f"| {member_id} | {member_path} | {errors} | {warnings} | {load_error_text} |"
            )

    finding_lines: list[str] = []
    total_findings = 0
    if parsed_kind in ("experiment", "workspace") and parsed is not None:
        rows: list[tuple[str, str, dict]] = []
        if parsed_kind == "experiment":
            for finding in parsed["findings"]:
                rows.append(("", "", finding))
        else:
            for member in parsed["members"]:
                member_rel = _safe_relative_member(member["path"])
                for finding in member["findings"]:
                    rows.append((member["id"], member_rel, finding))
        total_findings = len(rows)
        shown_rows = rows[:MAX_FINDING_ROWS]
        if shown_rows:
            if parsed_kind == "experiment":
                finding_lines = [
                    "| Severity | Code | Subject | Path | Message | Hint |",
                    "| --- | --- | --- | --- | --- | --- |",
                ]
            else:
                finding_lines = [
                    "| Member | Severity | Code | Subject | Path | Message | Hint |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                ]
            for member_id, member_rel, finding in shown_rows:
                severity = finding["severity"]
                code = _safe_text(
                    _redact_text(finding["code"], roots, exact_paths), MAX_CODE
                )
                subject = finding.get("subject")
                subject_text = (
                    "none"
                    if subject is None
                    else _safe_text(
                        _redact_text(subject, roots, exact_paths), MAX_SUBJECT
                    )
                )
                path_text = _render_path(
                    finding.get("path"),
                    workspace_real,
                    exact_paths,
                    base_rel,
                    member_rel if parsed_kind == "workspace" else "",
                    roots=roots,
                )
                message_text = _safe_text(
                    _redact_text(finding["message"], roots, exact_paths), MAX_MESSAGE
                )
                hint = finding.get("hint")
                hint_text = (
                    "none"
                    if hint is None
                    else _safe_text(_redact_text(hint, roots, exact_paths), MAX_HINT)
                )
                if parsed_kind == "experiment":
                    finding_lines.append(
                        f"| {severity} | {code} | {subject_text} | {path_text} | {message_text} | {hint_text} |"
                    )
                else:
                    member_text = _safe_text(
                        _redact_text(member_id, roots, exact_paths), MAX_ID
                    )
                    finding_lines.append(
                        f"| {member_text} | {severity} | {code} | {subject_text} | "
                        f"{path_text} | {message_text} | {hint_text} |"
                    )
        else:
            finding_lines = ["No findings."]

    claim_lines: list[str] = []
    total_claims = 0
    if parsed_kind in ("experiment", "workspace") and parsed is not None:
        if parsed_kind == "experiment":
            seen_claims: set[str] = set()
            for finding in parsed["findings"]:
                if finding["code"] != "claim-at-risk" or finding.get("subject") is None:
                    continue
                subject = finding["subject"]
                if subject in seen_claims:
                    continue
                seen_claims.add(subject)
                claim_lines.append(
                    f"- {_safe_text(_redact_text(subject, roots, exact_paths), MAX_ID)}: at-risk"
                )
        else:
            for claim in parsed["claims"]:
                labels = claim["labels"]
                label = claim.get("label")
                if label == "supported":
                    continue
                label_text = ", ".join(
                    _safe_text(_redact_text(item, roots, exact_paths), MAX_LABEL)
                    for item in labels
                ) or _safe_text(
                    _redact_text(label, roots, exact_paths), MAX_LABEL
                )
                member = claim.get("member")
                where = (
                    "workspace"
                    if member is None
                    else f"member {_safe_text(_redact_text(member, roots, exact_paths), MAX_ID)}"
                )
                claim_lines.append(
                    f"- {_safe_text(_redact_text(claim['id'], roots, exact_paths), MAX_ID)} "
                    f"({where}): {label_text}"
                )
        total_claims = len(claim_lines)
        claim_lines = claim_lines[:MAX_CLAIM_ROWS]
        if not claim_lines:
            claim_lines = ["None."]

    shown_findings = (
        total_findings if total_findings <= MAX_FINDING_ROWS else MAX_FINDING_ROWS
    )
    shown_members = (
        total_members if total_members <= MAX_MEMBER_ROWS else MAX_MEMBER_ROWS
    )
    shown_claims = total_claims if total_claims <= MAX_CLAIM_ROWS else MAX_CLAIM_ROWS

    def render() -> str:
        lines = list(header)
        if parsed_kind == "workspace":
            lines.extend(["## Workspace members", ""])
            if total_members == 0:
                lines.append("No members.")
            elif shown_members == 0:
                lines.extend(member_lines[:2])
            else:
                lines.extend(member_lines[: 2 + shown_members])
            lines.append("")
        if parsed_kind in ("experiment", "workspace"):
            lines.extend(["## Findings", ""])
            if total_findings == 0:
                lines.append("No findings.")
            elif shown_findings == 0:
                lines.extend(finding_lines[:2])
            else:
                lines.extend(finding_lines[: 2 + shown_findings])
            lines.append("")
            lines.extend(["## Affected claims", ""])
            if total_claims == 0:
                lines.append("None.")
            elif shown_claims > 0:
                lines.extend(claim_lines[:shown_claims])
            lines.append("")
        finding_omitted = total_findings - shown_findings
        member_omitted = total_members - shown_members
        claim_omitted = total_claims - shown_claims
        if finding_omitted or member_omitted or claim_omitted:
            lines.extend(
                [
                    _render_omission_line(
                        finding_omitted, member_omitted, claim_omitted
                    ),
                    "",
                ]
            )
        return "\n".join(lines).rstrip("\n") + "\n"

    text = render()
    while len(text.encode("utf-8")) > MAX_SUMMARY_BYTES:
        if shown_findings > 0:
            shown_findings -= 1
        elif shown_claims > 0:
            shown_claims -= 1
        elif parsed_kind == "workspace" and shown_members > 0:
            shown_members -= 1
        else:
            minimal = [
                "# FlagMark verification summary",
                "",
                f"- Action status: {_safe_text(outcome_status, 20)} (exit code {outcome_exit})",
                "",
                "_Summary truncated to fit the size limit; see the job log for the complete output._",
                "",
            ]
            return "\n".join(minimal)
        text = render()
    return text


# ---------------------------------------------------------------------------
# Step summary and GITHUB_OUTPUT writes and correction paths
# ---------------------------------------------------------------------------


def _control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _append_step_summary(
    raw_path: str, data: bytes, workspace_real: str
) -> StepSummaryResult:
    if (
        not raw_path
        or _control_chars(raw_path)
        or not os.path.isabs(raw_path)
    ):
        return StepSummaryResult(False, None, False)
    parent = os.path.dirname(raw_path)
    if not parent:
        return StepSummaryResult(False, None, False)
    try:
        parent_real = os.path.realpath(parent)
        if not os.path.isdir(parent_real):
            return StepSummaryResult(False, None, False)
        workspace_abs = os.path.realpath(workspace_real)
        if _inside(parent_real, workspace_abs):
            return StepSummaryResult(False, None, False)
        if _inside(os.path.realpath(raw_path), workspace_abs):
            return StepSummaryResult(False, None, False)
        if os.path.islink(raw_path):
            return StepSummaryResult(False, None, False)
        if os.path.exists(raw_path):
            existing = os.lstat(raw_path)
            if not stat.S_ISREG(existing.st_mode):
                return StepSummaryResult(False, None, False)
            size = existing.st_size
        else:
            size = 0
        if size + len(data) + STEP_SUMMARY_CORRECTION_RESERVE > MAX_STEP_SUMMARY_FILE_BYTES:
            return StepSummaryResult(False, None, False)
    except OSError:
        return StepSummaryResult(False, None, False)

    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd: int | None = None
    write_attempted = False
    try:
        fd = os.open(raw_path, flags, 0o666)
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            return StepSummaryResult(False, None, False)
        if (
            opened.st_size + len(data) + STEP_SUMMARY_CORRECTION_RESERVE
            > MAX_STEP_SUMMARY_FILE_BYTES
        ):
            return StepSummaryResult(False, None, False)
        write_attempted = True
        written = 0
        while written < len(data):
            count = os.write(fd, data[written:])
            if count <= 0:
                raise OSError
            written += count
        return StepSummaryResult(True, raw_path, True)
    except OSError:
        return StepSummaryResult(
            False, raw_path if write_attempted else None, write_attempted
        )
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _append_step_summary_correction(path: str, workspace_real: str) -> bool:
    if not path or _control_chars(path) or not os.path.isabs(path):
        return False
    try:
        if os.path.islink(path):
            return False
        if _inside(os.path.realpath(path), os.path.realpath(workspace_real)):
            return False
    except OSError:
        return False
    data = b"\n" + CORRECTION_LINE_BYTES
    flags = os.O_WRONLY | os.O_APPEND
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd: int | None = None
    try:
        fd = os.open(path, flags)
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            return False
        if opened.st_size + len(data) > MAX_STEP_SUMMARY_FILE_BYTES:
            return False
        written = 0
        while written < len(data):
            count = os.write(fd, data[written:])
            if count <= 0:
                raise OSError
            written += count
        return True
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _write_outputs_payload(path: str, outcome: Outcome) -> bool:
    version = outcome.flagmark_version
    if _control_chars(version) or len(version) > MAX_METADATA_LENGTH:
        return False
    payload = (
        f"exit-code={outcome.exit_code}\n"
        f"flagmark-version={version}\n"
        f"status={outcome.status}\n"
    ).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd: int | None = None
    try:
        fd = os.open(path, flags, 0o666)
        start_size = os.fstat(fd).st_size
        count = os.write(fd, payload)
        end_size = os.fstat(fd).st_size
        if count != len(payload) or end_size != start_size + len(payload):
            return False
        return True
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _output_tail_needs_newline(path: str) -> bool:
    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd: int | None = None
    try:
        fd = os.open(path, flags)
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            return True
        if opened.st_size <= 0:
            return False
        os.lseek(fd, -1, os.SEEK_END)
        last = os.read(fd, 1)
        if last == b"":
            return True
        return last != b"\n"
    except FileNotFoundError:
        return False
    except OSError:
        return True
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _append_output_overrides(path: str) -> bool:
    prefix = b"\n" if _output_tail_needs_newline(path) else b""
    payload = prefix + b"exit-code=2\nstatus=error\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd: int | None = None
    try:
        fd = os.open(path, flags, 0o666)
        count = os.write(fd, payload)
        return count == len(payload)
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Action flow
# ---------------------------------------------------------------------------


def _experiment_base_rel(target: str, workspace_real: str) -> tuple[str, str]:
    try:
        target_rel = os.path.relpath(target, workspace_real).replace(os.sep, "/")
    except ValueError:
        target_rel = ""
    if target_rel in (".", ""):
        target_rel = ""
    basename = os.path.basename(target_rel)
    looks_like_manifest = basename in {"runevidence.json", "rungraph.json"}
    if os.path.isdir(target) or (not os.path.isfile(target) and not looks_like_manifest):
        base_rel = target_rel
    else:
        base_rel = os.path.dirname(target_rel).replace(os.sep, "/")
    return target_rel, base_rel


def _run_action(
    inputs: Inputs,
    workspace_real: str,
    runner_temp: str,
    state: dict,
) -> None:
    state["inputs"] = inputs
    state["workspace_real"] = workspace_real
    state["runner_temp"] = runner_temp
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
    state["target"] = target
    target_rel, experiment_base_rel = _experiment_base_rel(target, workspace_real)
    state["target_rel"] = target_rel
    state["experiment_base_rel"] = experiment_base_rel
    work_root = _create_work_root(runner_temp, workspace_real)
    state["work_root"] = work_root
    try:
        install_dir = _make_clean_dir(work_root, "install", workspace_real)
        run_dir = _make_clean_dir(work_root, "run", workspace_real)
        state["install_dir"] = install_dir
        state["run_dir"] = run_dir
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

        validation = _run_validation(entry, inputs, target, run_dir, env)
        state["validation"] = validation
        if validation.start_failed:
            _failure("Could not start the installed FlagMark console entry point; exit code 2.")
        if validation.output_failed:
            state["failure_reason"] = OUTPUT_ERROR
            state["assurance_status"] = "not_run"
            return
        returncode = validation.returncode
        if returncode not in {0, 1, 2}:
            _failure("FlagMark validation exited unexpectedly or was terminated; exit code 2.")
        if returncode == 0 and inputs.scope == "experiment":
            result = _assurance(entry, target, run_dir, env)
            if result.marker_failed:
                state["assurance_status"] = "failed"
                state["failure_reason"] = OUTPUT_ERROR
            elif result.start_failed:
                state["assurance_status"] = "failed"
                state["failure_reason"] = (
                    "Could not start the FlagMark assurance diagnostic; exit code 2."
                )
            elif result.returncode != 0:
                state["assurance_status"] = "failed"
                state["failure_reason"] = (
                    "FlagMark assurance diagnostic failed; exit code 2."
                )
            else:
                state["assurance_status"] = "completed"
                _log(
                    "FlagMark Action: assurance=completed "
                    "(non-gating diagnostic; categories are not a policy gate)"
                )
        elif returncode == 0 and inputs.scope == "workspace":
            state["assurance_status"] = "skipped"
            _log(
                "FlagMark Action: assurance=skipped "
                "(workspace scope has no workspace-level assurance diagnostic)"
            )
        else:
            state["assurance_status"] = "not_run"
    finally:
        _leave_work_root(runner_temp, workspace_real)
        shutil.rmtree(work_root, ignore_errors=True)


def _candidate_outcome(
    inputs: Inputs,
    state: dict,
) -> Outcome:
    validation: ValidationRun = state.get("validation", ValidationRun())
    evaluation = _evaluate_validation(
        inputs.scope,
        inputs.strict,
        {
            "ran": validation.ran,
            "returncode": validation.returncode,
            "stdout": validation.stdout_bytes,
            "capture_overflow": validation.capture_overflow,
        },
    )
    state["evaluation"] = evaluation
    parsed_kind, _parsed, parse_error = evaluation
    failure_reason = state.get("failure_reason")
    version = state.get("flagmark_version", "")
    if validation.output_failed:
        return Outcome(2, "error", version)
    if state.get("assurance_status") == "failed":
        return Outcome(2, "error", version)
    if parse_error is not None:
        if not failure_reason:
            state["failure_reason"] = parse_error
        return Outcome(2, "error", version)
    if not validation.ran:
        return Outcome(2, "error", version)
    if validation.returncode == 2:
        return Outcome(2, "error", version)
    if validation.returncode == 1:
        return Outcome(1, "findings", version)
    if validation.returncode == 0:
        return Outcome(0, "clean", version)
    return Outcome(2, "error", version)


def _summary_for_state(state: dict, outcome: Outcome) -> bytes:
    return _build_summary(_build_summary_bundle(state, outcome)).encode("utf-8")


def _fallback_workspace_real(state: dict) -> str:
    workspace = state.get("workspace_real")
    if isinstance(workspace, str) and workspace:
        return workspace
    raw = os.environ.get("GITHUB_WORKSPACE", "")
    if raw and os.path.isabs(raw):
        return os.path.realpath(raw)
    return os.getcwd()


def main() -> int:
    global _STDOUT_BROKEN
    _STDOUT_BROKEN = False
    state: dict = {
        "inputs": None,
        "flagmark_version": "",
        "validation": ValidationRun(),
        "assurance_status": "not_run",
        "failure_reason": None,
        "failure_logged": False,
        "evaluation": None,
        "workspace_raw": os.environ.get("GITHUB_WORKSPACE", ""),
        "workspace_real": "",
        "runner_temp": "",
        "work_root": "",
        "install_dir": "",
        "run_dir": "",
        "target_rel": "",
        "experiment_base_rel": "",
    }

    output_path = _output_path()
    if output_path is None:
        _log_error(STARTUP_OUTPUT_ERROR)
        if os.environ.get("GITHUB_STEP_SUMMARY", ""):
            _log_error(STEP_SUMMARY_ERROR)
        state["failure_reason"] = STARTUP_OUTPUT_ERROR
        outcome = Outcome(2, "error", "")
        summary = _summary_for_state(state, outcome)
        if not _emit_framed_bytes(summary):
            _log_error(OUTPUT_ERROR)
        return 2

    state["workspace_real"] = _fallback_workspace_real(state)
    outcome = Outcome(2, "error", "")
    runner_valid = False
    workspace_real = ""
    runner_temp = ""
    try:
        _check_runtime()
        workspace_real, runner_temp = _runner_paths()
        runner_valid = True
        state["workspace_real"] = workspace_real
        state["runner_temp"] = runner_temp
        inputs = _read_inputs()
        _run_action(inputs, workspace_real, runner_temp, state)
        outcome = _candidate_outcome(inputs, state)
        if (
            outcome.status == "error"
            and state.get("failure_reason")
            and not state.get("failure_logged")
        ):
            _log_error(str(state["failure_reason"]))
            state["failure_logged"] = True
    except ActionFailure as error:
        message = str(error)
        _log_error(message)
        state["failure_reason"] = message
        state["failure_logged"] = True
        outcome = Outcome(2, "error", state.get("flagmark_version", ""))
    except Exception:
        message = "unexpected launcher failure; exit code 2."
        _log_error(message)
        state["failure_reason"] = message
        state["failure_logged"] = True
        outcome = Outcome(2, "error", state.get("flagmark_version", ""))

    state["workspace_real"] = state.get("workspace_real") or _fallback_workspace_real(state)

    step_summary_env = os.environ.get("GITHUB_STEP_SUMMARY", "")
    step_summary_written = False
    step_summary_path: str | None = None
    if step_summary_env:
        if not runner_valid:
            _log_error(STEP_SUMMARY_ERROR)
            state["failure_logged"] = True
        else:
            summary = _summary_for_state(state, outcome)
            result = _append_step_summary(
                step_summary_env, summary, state["workspace_real"]
            )
            if result.ok:
                step_summary_written = True
                step_summary_path = result.path
            else:
                _log_error(STEP_SUMMARY_ERROR)
                if result.maybe_written and result.path:
                    if not _append_step_summary_correction(
                        result.path, state["workspace_real"]
                    ):
                        _log_error(STEP_SUMMARY_CORRECTION_ERROR)
                outcome = Outcome(2, "error", state.get("flagmark_version", ""))
                state["failure_reason"] = STEP_SUMMARY_ERROR
                state["failure_logged"] = True

    summary = _summary_for_state(state, outcome)
    stdout_ok = _emit_framed_bytes(summary)
    if not stdout_ok:
        outcome = Outcome(2, "error", state.get("flagmark_version", ""))
        state["failure_reason"] = OUTPUT_ERROR
        if not state.get("failure_logged"):
            _log_error(OUTPUT_ERROR)
            state["failure_logged"] = True
        if step_summary_written and step_summary_path:
            if not _append_step_summary_correction(
                step_summary_path, state["workspace_real"]
            ):
                _log_error(STEP_SUMMARY_CORRECTION_ERROR)
    else:
        final_line = (
            f"FlagMark Action: exit-code={outcome.exit_code} status={outcome.status} "
            f"flagmark-version={_bounded_json(outcome.flagmark_version)}"
        )
        if not _write_text_line(final_line):
            outcome = Outcome(2, "error", state.get("flagmark_version", ""))
            state["failure_reason"] = OUTPUT_ERROR
            _log_error(OUTPUT_ERROR)
            state["failure_logged"] = True
            if step_summary_written and step_summary_path:
                if not _append_step_summary_correction(
                    step_summary_path, state["workspace_real"]
                ):
                    _log_error(STEP_SUMMARY_CORRECTION_ERROR)

    if not _write_outputs_payload(output_path, outcome):
        _log_error(GITHUB_OUTPUT_ERROR)
        if _STDOUT_BROKEN:
            _log_error(OUTPUT_CORRECTION_ERROR)
        elif not _emit_framed_bytes(CORRECTION_LINE_BYTES):
            _log_error(OUTPUT_CORRECTION_ERROR)
        if step_summary_written and step_summary_path:
            if not _append_step_summary_correction(
                step_summary_path, state["workspace_real"]
            ):
                _log_error(STEP_SUMMARY_CORRECTION_ERROR)
        if not _append_output_overrides(output_path):
            _log_error(OVERRIDE_ERROR)
        return 2
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
