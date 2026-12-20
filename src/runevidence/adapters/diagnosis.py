"""Read-only adapter diagnosis for the opt-in ``adapters --diagnose`` flag.

This module is imported lazily only by the diagnostic branch of
``runevidence.cli.cmd_adapters``. Normal adapter discovery, validation and
authoring never import or call it.

Diagnosis enumerates installed ``runevidence.adapters`` entry points and
mirrors the registry's import rules, but records why an entry point is not
active instead of silently skipping it. It prints fixed text or one stable JSON
document built from a closed status vocabulary and bounded safe labels. It
never includes exception messages, tracebacks, raw entry point values, module
paths, environment values or user input, and it never offers a raw detail mode.

During ``ep.load()`` only, Python-level ``sys.stdout`` and ``sys.stderr`` are
redirected to bounded discard streams and restored in a ``finally`` block.
Accepted residual limits are documented in ``docs/adapters.md``: output after
load (``atexit`` handlers, background threads, object finalizers, class checks),
tracebacks from propagated ``BaseException`` subclasses such as
``KeyboardInterrupt``, direct file-descriptor writes, writes through saved
stream references such as ``sys.__stdout__``, and ``os._exit()`` are not
suppressed. Plugin imports are not sandboxed.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
from importlib.metadata import EntryPoint, entry_points

from . import BUILTIN, ENTRY_POINT_GROUP
from .base import Adapter

FORMAT = "runevidence-adapters-diagnosis-v1"
VERSION = "0.1"
MAX_ENTRY_POINTS = 256

HEALTHY = "healthy"
MISSING_DEPENDENCY = "missing-dependency"
IMPORT_FAILED = "import-failed"
MALFORMED_ENTRY_POINT = "malformed-entry-point"
INVALID_ADAPTER = "invalid-adapter"
BUILT_IN_CONFLICT = "built-in-conflict"
DUPLICATE_NAME = "duplicate-name"
ABSENT = "absent"

PROBLEM_STATUSES = frozenset({
    MISSING_DEPENDENCY,
    IMPORT_FAILED,
    MALFORMED_ENTRY_POINT,
    INVALID_ADAPTER,
    BUILT_IN_CONFLICT,
    DUPLICATE_NAME,
})

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
DISTRIBUTION_PATTERN = NAME_PATTERN
VERSION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,39}")

ERROR_TEXT = {
    "diagnose-required": "ERROR: --adapter requires --diagnose",
    "invalid-adapter-name": "ERROR: invalid adapter name",
    "too-many-entry-points": "ERROR: too many adapter entry points (limit 256)",
    "entry-point-enumeration-failed": "ERROR: could not enumerate adapter entry points",
}

RECOVERY = {
    MISSING_DEPENDENCY: (
        "Reinstall the exact-pinned adapter package and its dependencies in "
        "this Python environment; do not rely on --no-deps."
    ),
    IMPORT_FAILED: (
        "Reinstall the exact-pinned adapter package in this Python environment "
        "and check its Python version compatibility; inspect the package only "
        "as trusted local code."
    ),
    MALFORMED_ENTRY_POINT: (
        "Reinstall the adapter package from its wheel, or its author should "
        "correct the entry point declaration."
    ),
    INVALID_ADAPTER: (
        "Install an adapter version compatible with this FlagMark; the package "
        "must point at an Adapter subclass."
    ),
    BUILT_IN_CONFLICT: (
        "Rename or remove the conflicting plugin entry point; built-in names "
        "always win."
    ),
    DUPLICATE_NAME: (
        "Uninstall one of the conflicting distributions so one provider remains."
    ),
    ABSENT: (
        "Check the spelling, install the exact-pinned adapter package in the "
        "same interpreter, or choose another installed adapter."
    ),
}

_MAX_DISCARD_CHARS = 4096
_UNSET = object()


class _DiscardBytesStream:
    """Small binary sink paired with a discard text stream."""

    def __init__(self, parent: "_DiscardTextStream") -> None:
        self._parent = parent

    def write(self, data: object) -> int:
        try:
            if isinstance(data, (bytes, bytearray, memoryview)):
                length = len(data)
                self._parent._account(length)
                return length
        except Exception:
            pass
        return 0

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def close(self) -> None:
        return None


class _DiscardTextStream(io.TextIOBase):
    """Bounded discard sink used only while a plugin import runs.

    ``write`` and ``flush`` never raise, no captured text is stored, the
    encoding is exposed and ``isatty()`` is False. ``fileno`` lazily opens the
    platform null device so plugin code that calls ``os.write(fd, ...)`` on
    this stream still has a valid descriptor; direct writes to the process's
    real stdout/stderr descriptors (1 and 2) remain an accepted residual limit.
    """

    errors = "replace"

    def __init__(self) -> None:
        super().__init__()
        self._written = 0
        self._fd: int | None = None
        self.buffer = _DiscardBytesStream(self)

    @property
    def encoding(self) -> str:
        return "utf-8"

    @property
    def newlines(self) -> None:
        return None

    def _account(self, length: int) -> None:
        try:
            if length <= 0:
                return
            remaining = _MAX_DISCARD_CHARS - self._written
            if remaining > 0:
                self._written += min(length, remaining)
        except Exception:
            pass

    def write(self, text: object) -> int:
        try:
            if isinstance(text, str):
                length = len(text)
                self._account(length)
                return length
        except Exception:
            pass
        return 0

    def writelines(self, lines: object) -> None:
        try:
            for item in lines:  # type: ignore[union-attr]
                self.write(item)
        except Exception:
            pass

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def reconfigure(self, **kwargs: object) -> None:
        return None

    def fileno(self) -> int:
        if self._fd is None:
            self._fd = os.open(
                os.devnull, os.O_WRONLY | getattr(os, "O_BINARY", 0)
            )
        return self._fd

    def close(self) -> None:
        try:
            fd = self._fd
            self._fd = None
            if fd is not None:
                os.close(fd)
        except Exception:
            pass


def _safe_label(value: object, pattern: re.Pattern[str]) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        if pattern.fullmatch(value) is None:
            return None
    except Exception:
        return None
    return value


def _record(
    name: str | None,
    kind: str,
    status: str,
    distribution: str | None,
    version: str | None,
) -> dict[str, object]:
    return {
        "name": name,
        "kind": kind,
        "status": status,
        "distribution": distribution,
        "version": version,
    }


def _entry_name(ep: object) -> tuple[str | None, bool]:
    """Return ``(raw_name, malformed)`` without letting metadata errors escape."""
    try:
        name = getattr(ep, "name")
    except Exception:
        return None, True
    if not isinstance(name, str):
        return None, True
    return name, False


def _metadata_fields(ep: object) -> tuple[str | None, str | None]:
    """Return safe ``(distribution, version)`` labels, guarding each access."""
    try:
        dist = getattr(ep, "dist")
    except Exception:
        return None, None
    if dist is None:
        return None, None
    try:
        raw_name = getattr(dist, "name")
    except Exception:
        raw_name = None
    try:
        raw_version = getattr(dist, "version")
    except Exception:
        raw_version = None
    return (
        _safe_label(raw_name, DISTRIBUTION_PATTERN),
        _safe_label(raw_version, VERSION_PATTERN),
    )


def _shape_ok(ep: object) -> bool:
    """Apply exactly the standard library's EntryPoint.pattern to ep.value."""
    try:
        value = getattr(ep, "value")
        if not isinstance(value, str):
            return False
        match = EntryPoint.pattern.match(value)
        return match is not None
    except Exception:
        return False


def _classify(ep: object) -> str:
    """Load one entry point with Python-level stream redirection and classify it."""
    cls: object = _UNSET
    status: str | None = None
    saved_out = sys.stdout
    saved_err = sys.stderr
    out_sink = _DiscardTextStream()
    err_sink = _DiscardTextStream()
    try:
        try:
            sys.stdout = out_sink
            sys.stderr = err_sink
            try:
                cls = ep.load()  # type: ignore[attr-defined]
            except ModuleNotFoundError:
                status = MISSING_DEPENDENCY
            except SystemExit:
                status = IMPORT_FAILED
            except Exception:
                status = IMPORT_FAILED
        finally:
            sys.stdout = saved_out
            sys.stderr = saved_err
    finally:
        out_sink.close()
        err_sink.close()
    if status is not None:
        return status
    try:
        if isinstance(cls, type) and issubclass(cls, Adapter):
            return HEALTHY
    except Exception:
        return INVALID_ADAPTER
    return INVALID_ADAPTER


def _sort_key(record: dict[str, object]) -> tuple[object, ...]:
    # Python string ordering is codepoint order. Null labels sort last.
    def nullable(value: object) -> tuple[bool, str]:
        return (value is None, "" if value is None else str(value))

    return (
        nullable(record["name"]),
        record["kind"],
        record["status"],
        nullable(record["distribution"]),
        nullable(record["version"]),
    )


def _summarize(records: list[dict[str, object]]) -> dict[str, int]:
    healthy = sum(1 for r in records if r["status"] == HEALTHY)
    problems = sum(1 for r in records if r["status"] in PROBLEM_STATUSES)
    absent = sum(1 for r in records if r["status"] == ABSENT)
    return {
        "healthy": healthy,
        "problems": problems,
        "absent": absent,
        "total": len(records),
    }


def _diagnose(entry_points_list: list[object], requested: str | None) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    if requested is None:
        for builtin_name in sorted(BUILTIN):
            records.append(_record(builtin_name, "built-in", HEALTHY, None, None))
    elif requested in BUILTIN:
        records.append(_record(requested, "built-in", HEALTHY, None, None))

    loaded: set[str] = set(BUILTIN)
    for ep in entry_points_list:
        raw_name, malformed_name = _entry_name(ep)
        if malformed_name:
            if requested is not None:
                continue
            distribution, version = _metadata_fields(ep)
            records.append(
                _record(None, "entry-point", MALFORMED_ENTRY_POINT, distribution, version)
            )
            continue
        if raw_name is None:
            continue
        if requested is not None and raw_name != requested:
            continue
        emitted_name = _safe_label(raw_name, NAME_PATTERN)
        distribution, version = _metadata_fields(ep)
        if raw_name in BUILTIN:
            records.append(
                _record(
                    emitted_name,
                    "entry-point",
                    BUILT_IN_CONFLICT,
                    distribution,
                    version,
                )
            )
            continue
        if raw_name in loaded:
            records.append(
                _record(
                    emitted_name,
                    "entry-point",
                    DUPLICATE_NAME,
                    distribution,
                    version,
                )
            )
            continue
        if not _shape_ok(ep):
            records.append(
                _record(
                    emitted_name,
                    "entry-point",
                    MALFORMED_ENTRY_POINT,
                    distribution,
                    version,
                )
            )
            continue
        raw_status = _classify(ep)
        if raw_status == HEALTHY:
            loaded.add(raw_name)
        records.append(
            _record(
                emitted_name,
                "entry-point",
                raw_status,
                distribution,
                version,
            )
        )

    if requested is not None and not records:
        records.append(_record(requested, "absent", ABSENT, None, None))
    records.sort(key=_sort_key)
    return records


def _origin(record: dict[str, object]) -> str:
    kind = record["kind"]
    if kind == "built-in":
        return "built-in"
    if kind == "absent":
        return "not installed"
    distribution = record["distribution"]
    version = record["version"]
    if distribution is not None and version is not None:
        return f"package {distribution} {version}"
    return "installed entry point"


def _render_text(
    records: list[dict[str, object]], summary: dict[str, int]
) -> str:
    lines = [
        f"Adapter diagnosis ({ENTRY_POINT_GROUP})",
        "NAME  STATUS  ORIGIN",
    ]
    for record in records:
        name = record["name"]
        display = "<invalid-name>" if name is None else name
        lines.append(f"{display}  {record['status']}  {_origin(record)}")
    lines.append(
        "Summary: "
        f"healthy={summary['healthy']} "
        f"problems={summary['problems']} "
        f"absent={summary['absent']} "
        f"total={summary['total']}"
    )
    problem_records = [
        record
        for record in records
        if record["status"] in PROBLEM_STATUSES or record["status"] == ABSENT
    ]
    if problem_records:
        lines.append("Next steps:")
        for record in problem_records:
            status = record["status"]
            lines.append(f"{status}: {RECOVERY[status]}")
    return "\n".join(lines) + "\n"


def _emit_json(document: dict[str, object]) -> None:
    text = json.dumps(
        document,
        indent=2,
        sort_keys=False,
        ensure_ascii=True,
        allow_nan=False,
    )
    sys.stdout.write(text + "\n")


def _emit_error(code: str, as_json: bool) -> int:
    if as_json:
        _emit_json(
            {
                "format": FORMAT,
                "version": VERSION,
                "error": code,
                "exit_code": 2,
            }
        )
    else:
        sys.stderr.write(ERROR_TEXT[code] + "\n")
    return 2


def run(args: object) -> int:
    as_json = bool(getattr(args, "json", False))
    if not getattr(args, "diagnose", False):
        return _emit_error("diagnose-required", as_json)
    requested_raw = getattr(args, "adapter", None)
    requested: str | None = None
    if requested_raw is not None:
        requested = _safe_label(requested_raw, NAME_PATTERN)
        if requested is None:
            return _emit_error("invalid-adapter-name", as_json)
    try:
        entries = list(entry_points(group=ENTRY_POINT_GROUP))
    except Exception:
        return _emit_error("entry-point-enumeration-failed", as_json)
    if len(entries) > MAX_ENTRY_POINTS:
        return _emit_error("too-many-entry-points", as_json)
    records = _diagnose(entries, requested)
    summary = _summarize(records)
    exit_code = 0 if summary["problems"] == 0 and summary["absent"] == 0 else 1
    if as_json:
        _emit_json(
            {
                "format": FORMAT,
                "version": VERSION,
                "entry_point_group": ENTRY_POINT_GROUP,
                "requested_adapter": requested,
                "adapters": records,
                "summary": summary,
                "exit_code": exit_code,
            }
        )
    else:
        sys.stdout.write(_render_text(records, summary))
    return exit_code
