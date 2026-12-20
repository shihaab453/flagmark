"""FlagMark command-line entry point.

This is a thin dispatcher over the two legacy command-line entry points. It
does not reimplement or alter any command behaviour: the ``experiment`` scope
calls ``runevidence.cli.main`` and the ``workspace`` scope calls
``runevidence.rungraph_cli.main`` with the remaining arguments unchanged.
"""

from __future__ import annotations

import os
import signal
import sys
from typing import Optional, Sequence

import runevidence
from runevidence import cli as experiment_cli
from runevidence import rungraph_cli as workspace_cli
from runevidence.invocation_text import flagmark_invocation

__all__ = ["main"]

EXIT_USAGE = 2

TAGLINE = "Verify the evidence behind your research."

HELP = f"""FlagMark: {TAGLINE}

Usage:
  flagmark experiment <args...>    Experiment evidence commands, e.g. flagmark experiment validate ./experiment
  flagmark workspace <args...>     Workspace commands, e.g. flagmark workspace report ./study
  flagmark --help                  Show this help
  flagmark --version               Show the FlagMark version

Scopes:
  experiment    Delegate to the runevidence CLI; human hints use FlagMark spellings.
  workspace     Delegate to the rungraph CLI; human hints use FlagMark spellings.

Exit codes:
  0  ok
  1  evidence problems found, or warnings under --strict
  2  could not check (bad manifest, bad arguments or a missing scope)

The scope is always explicit: there is no combined command and no automatic
guess between an experiment folder and a workspace.
"""


def _broken_pipe() -> int:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass
    try:
        sys.stdout.close()
    except (OSError, ValueError):
        pass
    return 1


def _write_stderr(message: str) -> None:
    stream = sys.stderr
    if stream is None:
        return
    try:
        stream.write(message)
        stream.flush()
    except (AttributeError, OSError, ValueError):
        pass


def _print_stdout(text: str, *, end: str = "\n") -> int:
    message = text + end
    stream = sys.stdout
    if stream is None:
        _write_stderr(message)
        return 0
    try:
        stream.write(message)
        stream.flush()
    except BrokenPipeError:
        return _broken_pipe()
    except (AttributeError, OSError, ValueError):
        _write_stderr(message)
    return 0


def _exit_code(exc: SystemExit) -> int:
    code = exc.code
    if code is None:
        return 0
    if isinstance(code, bool):
        return int(code)
    if isinstance(code, int):
        return code
    _write_stderr(f"{code}\n")
    return 1


def _scope_error(message: str) -> int:
    _write_stderr(
        f"flagmark: {message}; expected scope 'experiment' or 'workspace'\n"
    )
    return EXIT_USAGE


def main(argv: Optional[Sequence[str]] = None) -> int:
    if argv is None and hasattr(signal, "SIGPIPE"):
        try:
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        except (OSError, ValueError):
            pass
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return _scope_error("missing command scope")
    first = args[0]
    if first == "--version":
        return _print_stdout(f"flagmark {runevidence.__version__}")
    if first in ("-h", "--help"):
        return _print_stdout(HELP, end="")
    if first == "experiment":
        module = experiment_cli
        scope = "experiment"
    elif first == "workspace":
        module = workspace_cli
        scope = "workspace"
    else:
        return _scope_error(f"unknown command {first!r}")
    try:
        with flagmark_invocation(scope):
            return module.main(args[1:])
    except BrokenPipeError:
        return module._broken_pipe()
    except SystemExit as exc:
        return _exit_code(exc)


if __name__ == "__main__":
    raise SystemExit(main())
