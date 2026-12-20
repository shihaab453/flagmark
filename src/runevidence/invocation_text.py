"""Presentation-only command spelling for human FlagMark output.

The FlagMark wrapper delegates to the legacy entry points in the same process.
While it is delegating, a context variable marks the invocation scope; human
hint templates read that context at print time and use FlagMark command
spellings. Legacy calls have no context and keep their exact historical text.

Context values are reset with the ``ContextVar`` token on every exit,
including exceptions, ``SystemExit`` and ``BrokenPipeError``. The command
paths are single-threaded: a raw ``threading.Thread`` starts with the default
context and therefore falls back to the legacy spelling, while any future
threaded output would need an explicit context copy.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator, Literal, Optional

InvocationScope = Literal["experiment", "workspace"]

_INVOCATION: ContextVar[Optional[InvocationScope]] = ContextVar(
    "flagmark_invocation_scope", default=None
)

_FINDING_HINT_PREFIXES: dict[str, tuple[tuple[str, str], ...]] = {
    "manifest-not-found": (
        (
            "Create one with: runevidence init ",
            "Create one with: flagmark experiment init ",
        ),
    ),
    "hash-mismatch": (
        (
            "This artifact feeds recorded values read through a structured locator. "
            "If every recorded TensorBoard locator still matches, refresh the bytes with "
            "`runevidence rehash <folder> ",
            "This artifact feeds recorded values read through a structured locator. "
            "If every recorded TensorBoard locator still matches, refresh the bytes with "
            "`flagmark experiment rehash <folder> ",
        ),
        (
            "This artifact feeds recorded values read through a structured locator, "
            "so `runevidence rehash` cannot accept its bytes.",
            "This artifact feeds recorded values read through a structured locator, "
            "so `flagmark experiment rehash` cannot accept its bytes.",
        ),
        (
            "If the change is intended, accept it with `runevidence rehash <folder> ",
            "If the change is intended, accept it with `flagmark experiment rehash <folder> ",
        ),
    ),
    "no-digest": (
        (
            "Record it with `runevidence rehash <folder> ",
            "Record it with `flagmark experiment rehash <folder> ",
        ),
    ),
}


def invocation_scope() -> Optional[InvocationScope]:
    """Return the active FlagMark scope, or ``None`` for a legacy call."""
    return _INVOCATION.get()


@contextmanager
def flagmark_invocation(scope: InvocationScope) -> Iterator[None]:
    """Mark the current delegated FlagMark call until this block exits."""
    token: Token[Optional[InvocationScope]] = _INVOCATION.set(scope)
    try:
        yield
    finally:
        _INVOCATION.reset(token)


def cli_command(family: Literal["runevidence", "rungraph"], suffix: str) -> str:
    """Render one human-only command hint for the active entry point.

    The family decides the scope: a ``runevidence`` hint always becomes
    ``flagmark experiment ...`` and a ``rungraph`` hint always becomes
    ``flagmark workspace ...``. With no FlagMark context the legacy spelling
    is returned byte for byte.
    """
    if family not in ("runevidence", "rungraph"):
        raise ValueError(f"unknown command family {family!r}")
    if _INVOCATION.get() is None:
        return f"{family} {suffix}"
    if family == "runevidence":
        return f"flagmark experiment {suffix}"
    return f"flagmark workspace {suffix}"


def display_finding_hint(code_value: str, hint: str) -> str:
    """Return the human display spelling of a shared Finding hint.

    The canonical ``Finding.hint`` stays a legacy string for JSON, equality and
    model copies. Only fixed literal prefixes at the start of the known
    command-bearing hints are replaced under FlagMark context, so interpolated
    paths and IDs are never parsed, rewritten or re-quoted.
    """
    if _INVOCATION.get() is None or not hint:
        return hint
    for legacy, display in _FINDING_HINT_PREFIXES.get(code_value, ()):
        if hint.startswith(legacy):
            return display + hint[len(legacy):]
    return hint
