"""Recognise a closed output pipe on every platform.

POSIX reports a reader that went away as ``BrokenPipeError``. Windows often
reports the same thing as a plain ``OSError`` with ``EINVAL`` and no file name,
depending on when the reader closed the pipe.
"""

from __future__ import annotations

import errno
import os
import stat
import sys


def _stdout_is_pipe() -> bool:
    try:
        return stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode)
    except (AttributeError, OSError, ValueError):
        return False


def is_closed_output_pipe(exc: OSError) -> bool:
    """True when ``exc`` means the program reading our output has gone."""
    if isinstance(exc, BrokenPipeError):
        return True
    return (
        os.name == "nt"
        and exc.errno == errno.EINVAL
        and exc.filename is None
        and _stdout_is_pipe()
    )
