"""Runtime swallowed-pin guard for the row 8 pin nodes.

This is a test-only pytest plugin. It records ``AssertionError`` exception
events raised while a registered pin node runs and fails a node whose traced and
bound assertion was swallowed. It reads the exact 65 collected node ids of the
two row 8 pin functions and nothing else, and it changes no product behavior.

Two results are kept apart, and the difference is part of the claim:

* ``swallowed`` and ``tamper`` evidence fails the node that produced it, and the
  run exits nonzero even when the node was skipped or xfailed afterwards.
* ``unproven`` evidence is reported per node and in the summary line, and it
  never changes the exit status on its own. A node with unproven evidence can
  still pass. Every limit below produces unproven evidence rather than a
  failure.

So the promise is scoped and stated exactly: an ``AssertionError`` the guard can
trace and bind to a node cannot leave that node passing, and an assertion the
guard cannot bind is recorded as unproven instead of being reported proven.

Two scoping rules make that promise hold for an object that outlives one node.
An event is claimed once per node, phase, thread and recorded site, so a stored
exception object that an earlier node raised, including the exception an
expected ``xfail`` raised, is a new claim and is counted again when a later
guarded node swallows it. The thread is part of the claim because two threads
can raise the same stored object at the same site, and one thread's event must
never absorb another's: a worker that outlives the phase would otherwise hide a
main-thread swallow at the same line. Within one phase the same object and
thread at the same recorded site is claimed once, so a retry that re-raises the
stored object at the same line is not counted twice. A phase's claims are
released with its events, so the claim set is bounded by the evidence of one
phase rather than by the whole run. Unproven evidence is claimed the same way,
once per object, attribution node, thread and site.

The previous tracer is chained exactly as CPython calls it. A frame's local
tracer receives every later event of its frame and its return value is ignored;
only the global tracer's return on a ``call`` event installs or declines a local
for the frame. A local that returns ``None`` therefore keeps receiving the
frame's ``line``, ``return`` and ``exception`` events, and the guard forwards
every one of them to the previous local while keeping its own record.

The static reader in ``tests/test_repo_hygiene.py`` owns what can be decided
from source: reachability, never-raises pins, catcher shapes and pins that no
fixture executes. This hook owns whether an executed guarded fixture actually
swallowed an ``AssertionError``. The two duties are complementary; neither
closes the other.

Limits are recorded with the design and are not closed here:

* threads that already exist when a phase starts, thread pools created earlier
  and child processes are untraced;
* a thread alive at phase end is reported ``thread outlived the phase`` and its
  node is unproven for that thread, not failed;
* import-time and collection-time asserts run outside every phase;
* a session-scoped fixture initialized by an unguarded item first leaves its
  setup pin unproven;
* the guard cannot prove a pin that never raises;
* a claim is per exception object, thread and recording site, so one stored
  object raised repeatedly at the same line by one thread inside one node and
  phase is counted once. The node fails on the first claim and a later node is a
  new claim, so the count is the only thing this costs;
* ``frame.f_trace = None`` and a C-level ``PyEval_SetTrace`` call are not
  caught;
* ``--noconftest`` and ``PYTEST_ADDOPTS=--noconftest`` skip the conftest, so
  the guard is absent with no error. The meta-test's subprocess summary-line
  assertion is the only enforcement until a CI log check is approved;
* a worker started with ``_thread.start_new_thread`` receives no tracer of its
  own. The phase wraps every raw-start module attribute this runtime has: that
  one, the deprecated ``_thread.start_new`` alias, the
  ``_thread.start_joinable_thread`` underlying launch, and
  ``threading._start_new_thread`` or, from 3.13, the
  ``threading._start_joinable_thread`` that replaced it. A call through a
  wrapped name is recorded as a tamper and the node fails; nothing executed
  inside that worker is attributed to the node. A saved alias taken before the
  phase, such as ``from _thread import start_new_thread``, a fresh module object
  obtained through ``sys.modules``, or the original function recovered from a
  wrapper's ``__closure__`` is not the wrapped attribute, so a start through one
  is a surviving raw-start evasion and is recorded nowhere: the child is
  untraced, no event from it reaches the guard, and the unproven count does not
  move. A pre-phase ``Thread.start`` alias or an overridden ``_bootstrap`` can
  likewise leave a swallowed exception reported only as unproven rather than
  failed;
* a thread start that raises after the operating system launched the thread but
  before the child's first trace event leaves the child unbound, because the
  guard decides "did it run" from its own first-event record. Its later
  assertions are reported ``AssertionError from an untracked thread``, unproven
  and never a failure. This window is not exotic: ``Thread.start`` launches the
  thread and then waits on the thread's started event, so any exception a caller
  catches from ``start`` during that wait reaches it, which includes a signal
  raised into the wait, an overridden ``start`` that raises after
  ``super().start()``, and a second ``start`` on a thread that has not produced a
  trace event yet. A failed start never removes evidence: the main thread, which
  carries every phase's main-thread events, and any thread the dispatcher has
  already seen keep their events and tampers, and the purge that drops a
  never-seen binding cannot reach them.

The runtime rebind limit is the behavioral backstop for the static reader's
binding analysis: a module name rebound at runtime through ``global``,
``globals()`` or ``setattr`` is not read statically, and this hook is what
catches a swallow that the rebound binding causes inside a guarded node.
"""

from __future__ import annotations

import _thread
import os
import re
import sys
import threading
import weakref
from dataclasses import dataclass, field

import pytest

# A guard frame must never be recorded against itself. The conftest is also
# excluded because its only asserts are registration checks that run outside
# every guarded phase.
_GUARD_FILE = os.path.realpath(__file__)
_TESTS_ROOT = os.path.dirname(_GUARD_FILE)
_CONFTEST_FILE = os.path.join(_TESTS_ROOT, "conftest.py")
_DECOMPOSITION_FILE = os.path.join(_TESTS_ROOT, "test_full_set_decomposition.py")

# The trace root is a module global so the meta-test's planted trees can point
# it at their own directory. The shipped value is the repository tests tree.
TRACE_ROOT = _TESTS_ROOT

# The exact 65 collected ids: 5 scale and 60 decomposition. The registry has no
# exemptions. A marker is rejected because removing it would silently remove the
# guard; an exact-id list is what the collection comparison can check.
PIN = (
    "tests/test_scale_memory.py::test_full_set_baseline_250_rows[identical]",
    "tests/test_scale_memory.py::test_full_set_baseline_250_rows[changed]",
    "tests/test_scale_memory.py::test_full_set_baseline_250_rows[re-keyed]",
    "tests/test_scale_memory.py::test_full_set_baseline_250_rows[re-pathed]",
    "tests/test_scale_memory.py::test_full_set_baseline_250_rows[baseline-missing]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[validate-text]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[validate-json]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[validate-strict]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[validate-directory]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[validate-strict-json]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-text]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-json]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-markdown]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-strict]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-directory]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[impact-resolving]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[impact-unresolved]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-json]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-dot]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-json-fail]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-dot-fail]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-dot-detail]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[graph-json-detail]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-identical]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-changed]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-re-keyed]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-re-pathed]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-baseline-missing]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-identical-text]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-identical-markdown]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-identical-strict]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-added]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-removed]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-target-invalid]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-two-to-one]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-reordered]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-format-only]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-metadata-change]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-document-error]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-absent]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-baseline-missing]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[report-baseline-edge-four-object]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[claims-rich-validate]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[claims-rich-graph]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[claims-rich-dot]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[claims-rich-report]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[failed-duplicate-validate]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[failed-duplicate-report]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[failed-duplicate-graph]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[rich-object-graph]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[one-member-validate]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[empty-members]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[zero-byte-document]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[missing-manifest]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-patch-claim-write]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-patch-claim-dry]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-member-add-write]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-member-add-dry]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-claim-add-write]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-claim-add-dry]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-relationship-add-write]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-relationship-add-dry]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-bad-format]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-empty-operations]",
    "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base[author-stale]",
)

@dataclass(frozen=True)
class Exemption:
    """One reviewed opt-out keyed by node, raise site and authored message."""

    nodeid: str
    file: str
    line: int
    function: str
    exception: type[BaseException]
    message: str


# The shipped registry has no exemptions. The three dropped candidates are
# intentional raise-and-catch shapes outside this 65-node scope: the reader
# reads the two pin functions, these nodes are not among them, and excusing
# them would guard no pin.
EXEMPT: tuple[Exemption, ...] = ()
PIN_SET = frozenset(PIN)
EXPECTED_PIN_COUNT = 65

_NODE_ID = re.compile(r"^[^\s:]+\.py::[A-Za-z_]\w*(?:\[[^\]\s]*\])?$")


@dataclass(frozen=True)
class _Event:
    instance: BaseException
    filename: str
    lineno: int
    function: str
    thread: object


@dataclass
class _PhaseState:
    nodeid: str
    phase: str
    dispatcher: object
    sys_wrapper: object
    thread_wrapper: object
    previous_main: object
    previous_thread: object
    saved_sys_settrace: object
    saved_thread_settrace: object
    saved_thread_start: object = None
    before_threads: set = field(default_factory=set)
    saved_raw_starts: tuple = ()
    raw_start_wrappers: tuple = ()


_LOCK = threading.RLock()
_EVENTS: dict[tuple[str, str], list[_Event]] = {}
_TAMPER: dict[tuple[str, str], list[tuple[object, str]]] = {}
_OUTLIVED: dict[tuple[str, str], list[str]] = {}
# Evidence is claimed once per node, phase, thread and recorded site, and each
# claim holds the exception object itself. Holding the object, never only its
# address, means a freed object's address reused by a later one cannot be
# mistaken for the object already claimed. The thread is part of the claim
# because two threads can raise the same stored object at the same site, and one
# thread's event must never absorb another's. The site is part of the claim
# because one raise delivers one event per frame it passes through: the same
# object at the same site in one phase is that one event, while a stored object
# an earlier node raised is a new claim in every later node. A phase's claims are
# released with its events.
_CLAIMS: dict[tuple[object, ...], list[BaseException]] = {}
_CURRENT: dict[str, object] = {
    "nodeid": None,
    "phase": None,
    "main_ident": None,
    "previous_main": None,
    "previous_thread": None,
}
# Ownership is keyed by the Thread object, not by its ident. An OS ident can be
# reused by a later thread, and a weak key lets a finished thread's entry go
# when the object is collected.
_THREAD_OWNERS = weakref.WeakKeyDictionary()
_THREAD_PHASE = weakref.WeakKeyDictionary()
_THREAD_SEEN = weakref.WeakSet()
_UNOWNED_THREADS = weakref.WeakSet()
_SELECTED: set[str] = set()
_EXECUTED: set[str] = set()
_CALLED: set[str] = set()
_SKIPPED: set[str] = set()
_UNPROVEN: dict[str, list[str]] = {}
_UNVERIFIED: list[str] = []
_FIXTURE_OUTSIDE: list[str] = []
_EXCUSED_NODES: set[str] = set()
_STALE: list[str] = []
_SWALLOWED = 0
_TAMPER_TOTAL = 0
_ORIGINAL_SYS_SETTRACE = sys.settrace
_ORIGINAL_THREAD_SETTRACE = threading.settrace
_ORIGINAL_THREAD_START = threading.Thread.start
# The code object of the real ``Thread.start``: the only launch of a raw thread
# that a phase treats as its own coverage rather than an evasion.
_ORIGINAL_THREAD_START_CODE = _ORIGINAL_THREAD_START.__code__
_MISSING = object()
# Every module attribute that launches a raw thread, with the ``_thread`` names
# first. Each is read with ``getattr`` because a runtime may not have it: 3.13
# replaced ``threading._start_new_thread`` with
# ``threading._start_joinable_thread``, and the ``_thread`` joinable form does
# not exist before 3.13. ``_thread.start_new`` is a deprecated alias that is a
# distinct function from ``_thread.start_new_thread``, and each name launches a
# worker with no tracer, so every present name is wrapped on its own. A saved
# alias of one is not, and the docstring records that limit.
_RAW_START_NAMES = (
    (_thread, ("start_new_thread", "start_new", "start_joinable_thread")),
    (threading, ("_start_new_thread", "_start_joinable_thread")),
)


def _present_raw_starts() -> tuple[tuple[object, str, object], ...]:
    """The raw-start attributes this runtime has, as (module, name, function).

    A name the runtime lacks is skipped, never imported and never created, so
    the module imports on every runtime the suite runs on. Only an absent
    attribute is skipped: a name a runtime has is wrapped whatever it holds, so
    a value rebound outside a phase still fails closed. A phase reads the set
    again when it starts, so it saves and restores what the attributes hold then
    rather than a value captured at import.
    """
    sites: list[tuple[object, str, object]] = []
    for owner, names in _RAW_START_NAMES:
        for name in names:
            function = getattr(owner, name, _MISSING)
            if function is not _MISSING:
                sites.append((owner, name, function))
    return tuple(sites)


_TRACE_BUSY = threading.local()


def _scope_of(filename: str) -> bool:
    """Evaluate scope without letting the tracer recurse into its own calls."""
    if getattr(_TRACE_BUSY, "flag", False):
        return False
    _TRACE_BUSY.flag = True
    try:
        return _in_scope(filename)
    finally:
        _TRACE_BUSY.flag = False


def _validate_registry(pin, exempt) -> None:
    """Raise a usage error for a malformed registry.

    Every id must be a string of node-id shape, the list must not repeat an id,
    and it must hold the expected number of entries. A malformed registry is a
    usage error, not a silent no-op, so the run exits 4 before any node runs.
    """
    if not isinstance(pin, (tuple, list)):
        raise pytest.UsageError(
            "runtime_pin_guard: the registry must be a tuple or list of node ids"
        )
    seen: set[str] = set()
    for nodeid in pin:
        if not isinstance(nodeid, str):
            raise pytest.UsageError(
                f"runtime_pin_guard: registry entry {nodeid!r} is not a string"
            )
        if _NODE_ID.match(nodeid) is None:
            raise pytest.UsageError(
                f"runtime_pin_guard: registry entry {nodeid!r} is not a collected "
                "node id of the form path.py::test_name[param]"
            )
        if nodeid in seen:
            raise pytest.UsageError(
                f"runtime_pin_guard: registry entry {nodeid!r} is duplicated"
            )
        seen.add(nodeid)
    if len(pin) != EXPECTED_PIN_COUNT:
        raise pytest.UsageError(
            f"runtime_pin_guard: the registry has {len(pin)} ids, expected "
            f"{EXPECTED_PIN_COUNT}"
        )
    for exemption in exempt:
        if not isinstance(exemption, Exemption):
            raise pytest.UsageError(
                "runtime_pin_guard: an exemption must be an Exemption instance"
            )


def configure(pin=None, exempt=None, trace_root=None, expected_count=None) -> None:
    """Point the guard at a registry and trace root.

    The shipped values are used when an argument is omitted. The meta-test's
    planted subprocess trees call this before registering the plugin; the live
    suite never calls it. The registry is validated here so a malformed one is
    a usage error before any node runs.
    """
    global PIN, EXEMPT, PIN_SET, TRACE_ROOT, EXPECTED_PIN_COUNT
    if expected_count is not None:
        EXPECTED_PIN_COUNT = int(expected_count)
    if pin is not None:
        PIN = tuple(pin)
    if exempt is not None:
        EXEMPT = tuple(exempt)
    if trace_root is not None:
        TRACE_ROOT = os.path.realpath(os.fspath(trace_root))
    _validate_registry(PIN, EXEMPT)
    PIN_SET = frozenset(PIN)


# The trace root is resolved once. A frame is in scope when its absolute path is
# lexically under that root; only an in-root path is resolved with realpath, so a
# symlink retarget is seen and a working-directory change is felt through the
# fresh abspath. Out-of-root frames, which are most frames, take one string
# comparison and no filesystem call.
def _in_scope(filename: str) -> bool:
    try:
        absolute = os.path.abspath(filename)
    except (OSError, TypeError):
        return False
    if not absolute.startswith(TRACE_ROOT + os.sep):
        return False
    try:
        resolved = os.path.realpath(absolute)
    except (OSError, TypeError):
        return False
    if resolved in (_GUARD_FILE, _CONFTEST_FILE):
        return False
    return resolved.startswith(TRACE_ROOT + os.sep)


def _prune_threads() -> None:
    """Drop ownership and tracer entries for threads that have finished."""
    with _LOCK:
        for thread in list(_THREAD_OWNERS):
            if thread.is_alive():
                continue
            _THREAD_OWNERS.pop(thread, None)
            _THREAD_PHASE.pop(thread, None)
            _UNOWNED_THREADS.discard(thread)
        for thread in list(_THREAD_PHASE):
            if not thread.is_alive():
                _THREAD_PHASE.pop(thread, None)


def _claim_exception(scope: tuple, exc: BaseException) -> bool:
    """Claim one exception event for a scope, once per object and site.

    ``scope`` names the evidence bucket, the thread and the recorded site, and
    the claim keeps the exception object itself. A stored object raised by an
    earlier node or in an earlier phase, or by another thread at the same site,
    is therefore claimed again, while the same object, thread and site inside one
    phase is the one claim that deduplication needs.
    """
    with _LOCK:
        claimed = _CLAIMS.setdefault(scope, [])
        for instance in claimed:
            if instance is exc:
                return False
        claimed.append(exc)
        return True


def _release_exception(scope: tuple, exc: BaseException) -> None:
    """Drop a claim whose event is no longer the node's recorded evidence."""
    with _LOCK:
        claimed = _CLAIMS.get(scope)
        if not claimed:
            return
        kept = [instance for instance in claimed if instance is not exc]
        if kept:
            _CLAIMS[scope] = kept
        else:
            _CLAIMS.pop(scope, None)


def _release_phase_claims(nodeid: str, phase: str) -> None:
    """Release every bound claim of one node and phase."""
    with _LOCK:
        for scope in [
            key
            for key in _CLAIMS
            if len(key) > 2
            and key[0] == "bound"
            and key[1] == nodeid
            and key[2] == phase
        ]:
            _CLAIMS.pop(scope, None)


def _record_exception(frame, exc: BaseException) -> None:
    current = _CURRENT
    nodeid = current["nodeid"]
    phase = current["phase"]
    thread = threading.current_thread()
    origin = _THREAD_OWNERS.get(thread)
    unowned = thread in _UNOWNED_THREADS
    is_main = thread is threading.main_thread()
    bound = is_main or origin == (str(nodeid), str(phase))
    site = (frame.f_code.co_filename, frame.f_lineno, frame.f_code.co_name)
    if not bound:
        if origin is not None:
            scope = ("outlived", origin[0], thread, *site)
            reason = "late AssertionError from a thread that outlived its phase"
            owner = origin[0]
        elif unowned:
            if nodeid is None:
                return
            scope = ("unowned", str(nodeid), thread, *site)
            reason = "AssertionError from an unowned thread"
            owner = str(nodeid)
        elif nodeid is not None:
            scope = ("untracked", str(nodeid), thread, *site)
            reason = "AssertionError from an untracked thread"
            owner = str(nodeid)
        else:
            return
        if not _claim_exception(scope, exc):
            return
        with _LOCK:
            _UNPROVEN.setdefault(owner, []).append(reason)
        return
    if nodeid is None:
        return
    scope = ("bound", str(nodeid), str(phase), thread, *site)
    if not _claim_exception(scope, exc):
        return
    with _LOCK:
        event = _Event(
            exc,
            frame.f_code.co_filename,
            frame.f_lineno,
            frame.f_code.co_name,
            thread,
        )
        _EVENTS.setdefault((str(nodeid), str(phase)), []).append(event)


def _record_tamper(message: str, thread=None) -> None:
    global _TAMPER_TOTAL
    thread = thread or threading.current_thread()
    current = _CURRENT
    nodeid = current["nodeid"]
    phase = current["phase"]
    origin = _THREAD_OWNERS.get(thread)
    is_main = thread is threading.main_thread()
    if nodeid is not None and (is_main or origin == (str(nodeid), str(phase))):
        with _LOCK:
            _TAMPER.setdefault((str(nodeid), str(phase)), []).append((thread, message))
            _TAMPER_TOTAL += 1
    elif origin is not None:
        with _LOCK:
            _UNPROVEN.setdefault(origin[0], []).append(
                "late tamper from a thread that outlived its phase"
            )
    elif nodeid is not None:
        with _LOCK:
            _UNPROVEN.setdefault(str(nodeid), []).append(
                "tamper from an untracked thread"
            )


def _local(frame, event, arg):
    if event == "exception":
        exc_type = arg[0]
        if isinstance(exc_type, type) and issubclass(exc_type, AssertionError):
            _record_exception(frame, arg[1])
    return _local


def _chained(previous_local):
    state = {"previous": previous_local}

    def local(frame, event, arg):
        if event == "exception":
            exc_type = arg[0]
            if isinstance(exc_type, type) and issubclass(exc_type, AssertionError):
                _record_exception(frame, arg[1])
        callback = state["previous"]
        if callable(callback):
            try:
                result = callback(frame, event, arg)
            except BaseException as exc:  # noqa: BLE001 - a chained tracer must not vanish
                _record_tamper(
                    f"previous tracer raised {type(exc).__name__}: {exc}"
                )
                return local
            if result is None:
                # CPython calls a frame's local tracer for every later event of
                # that frame and ignores its return value: only the global
                # tracer's return on a ``call`` event installs or declines a
                # local. Clearing the previous local here starved the previous
                # chain of every later event in the frame, forwarding one event
                # where native tracing delivers the line, return and exception
                # events too. Keep calling it.
                pass
            elif not callable(result):
                _record_tamper("previous tracer returned a non-callable local tracer")
                return local
            else:
                state["previous"] = result
        return local

    return local


def _chain_previous(previous, frame, event, arg, thread):
    """Call a previous tracer for one call event and return its local unchanged."""
    try:
        previous_local = previous(frame, event, arg)
    except BaseException as exc:  # noqa: BLE001
        _record_tamper(f"previous tracer raised {type(exc).__name__}: {exc}", thread)
        return None
    if previous_local is None:
        return None
    if not callable(previous_local):
        _record_tamper("previous tracer returned a non-callable local tracer", thread)
        return None
    return previous_local


def _worker_frame_local(thread, previous_local):
    """A per-frame worker tracer that chains the previous tracer's local.

    The previous *global* tracer is called by the dispatcher for every worker
    call event, during the phase and after it closes. This local only receives
    the later events of its own frame. Assertion recording is scoped by
    ownership in ``_record_exception``.
    """
    state = {"previous": previous_local}

    def local(frame, event, arg):
        if event == "exception":
            exc_type = arg[0]
            if (
                isinstance(exc_type, type)
                and issubclass(exc_type, AssertionError)
                and _scope_of(frame.f_code.co_filename)
            ):
                _record_exception(frame, arg[1])
        callback = state["previous"]
        if callable(callback):
            try:
                result = callback(frame, event, arg)
            except BaseException as exc:  # noqa: BLE001
                _record_tamper(
                    f"previous tracer raised {type(exc).__name__}: {exc}", thread
                )
                return local
            if result is None:
                # Same contract as ``_chained``: a frame's local tracer keeps
                # receiving the frame's events and its return value is ignored,
                # so a None does not detach the previous local.
                pass
            elif not callable(result):
                _record_tamper(
                    "previous tracer returned a non-callable local tracer", thread
                )
            else:
                state["previous"] = result
        return local

    return local


def _dispatcher(frame, event, arg):
    if event != "call":
        return None
    current = _CURRENT
    thread = threading.current_thread()
    if thread is not threading.main_thread():
        entry = _THREAD_PHASE.get(thread)
        if entry is None:
            previous = None
        else:
            origin_node, origin_phase, previous = entry
            with _LOCK:
                _THREAD_SEEN.add(thread)
            if origin_node is None:
                _UNOWNED_THREADS.add(thread)
            else:
                with _LOCK:
                    _THREAD_OWNERS[thread] = (str(origin_node), str(origin_phase))
        previous_local = None
        if callable(previous):
            previous_local = _chain_previous(previous, frame, event, arg, thread)
        if previous_local is None:
            try:
                frame.f_trace_lines = False
                frame.f_trace_opcodes = False
            except (AttributeError, ValueError):
                pass
        return _worker_frame_local(thread, previous_local)
    nodeid = current["nodeid"]
    previous = current["previous_main"]
    if nodeid is None or not _scope_of(frame.f_code.co_filename):
        if callable(previous):
            return _chain_previous(previous, frame, event, arg, thread)
        return None
    previous_local = None
    if callable(previous):
        previous_local = _chain_previous(previous, frame, event, arg, thread)
    if previous_local is not None:
        return _chained(previous_local)
    try:
        frame.f_trace_lines = False
        frame.f_trace_opcodes = False
    except (AttributeError, ValueError):
        pass
    return _local


def _sys_settrace_wrapper(state: _PhaseState):
    def wrapper(tracefunc=None):
        if tracefunc is state.dispatcher:
            return _ORIGINAL_SYS_SETTRACE(tracefunc)
        _record_tamper(f"sys.settrace was called with {tracefunc!r}")
        return None

    return wrapper


def _thread_settrace_wrapper(state: _PhaseState):
    def wrapper(tracefunc=None):
        _record_tamper(f"threading.settrace was called with {tracefunc!r}")
        return None

    return wrapper


def _start_new_thread_wrapper(label: str, original):
    """Record a raw start, which creates a worker no per-thread tracer reaches.

    The one launch that is not an evasion is the call made by ``Thread.start``
    itself, which is the frame the phase's start wrapper calls into. It is
    recognised by its code object rather than by a flag, so a raw start from any
    other frame, including an overridden ``start`` or a custom started-event
    callback running inside ``Thread.start``, is still recorded. The wrapper
    launches the thread anyway: the guard reports the evasion and fails the node
    rather than changing what the code under test does. Nothing executed inside
    that worker can be attributed to the node, so this record is the whole of
    the guard's answer to it.

    Arguments are forwarded unchanged, because the wrapped names do not share a
    signature: ``start_new_thread`` and ``start_new`` take a function and an
    argument tuple with an optional keyword mapping, while the joinable form
    takes a function, a thread handle and a daemon flag.
    """

    def wrapper(*args, **kwargs):
        if sys._getframe(1).f_code is not _ORIGINAL_THREAD_START_CODE:
            _record_tamper(
                f"a worker was started with {label}, which no tracer reaches"
            )
        return original(*args, **kwargs)

    return wrapper


def _thread_start_wrapper(state: _PhaseState):
    """Associate a thread with the phase that owns its starter.

    A child of the phase owner inherits the current phase. A child of another
    owned thread inherits that thread's phase, so an outliving worker's child
    belongs to the older node. A child of an unowned thread is bound as unowned,
    and its events are unproven rather than blamed on the active node. The
    child's previous tracer is the global thread tracer installed when it
    starts, not the one its starter saw.
    """

    def wrapper(thread, *args, **kwargs):
        global _TAMPER_TOTAL
        if thread is threading.main_thread():
            # The main thread is not a worker: every phase's main-thread events
            # are bound to it directly, and a start call on it can only raise.
            # Binding it here would put the main thread's own evidence in reach
            # of the failed-start purge below, which is how a caught
            # ``RuntimeError`` from ``threading.current_thread().start()`` used
            # to delete a swallow the node had already raised.
            return _ORIGINAL_THREAD_START(thread, *args, **kwargs)
        with _LOCK:
            existing_owner = _THREAD_OWNERS.get(thread)
            existing_phase = _THREAD_PHASE.get(thread)
        if existing_owner is not None or existing_phase is not None:
            # The thread already ran or is pending. A retry will raise and must
            # not change its binding or purge evidence it already produced.
            return _ORIGINAL_THREAD_START(thread, *args, **kwargs)
        starter = threading.current_thread()
        previous = state.previous_thread
        if starter is threading.main_thread():
            origin = (state.nodeid, state.phase)
        else:
            origin = _THREAD_OWNERS.get(starter)
        with _LOCK:
            old_phase = _THREAD_PHASE.get(thread, _MISSING)
            old_owner = _THREAD_OWNERS.get(thread, _MISSING)
            old_unowned = thread in _UNOWNED_THREADS
            if origin is None:
                _UNOWNED_THREADS.add(thread)
                _THREAD_PHASE[thread] = (None, None, previous)
            else:
                _THREAD_PHASE[thread] = (origin[0], origin[1], previous)
        try:
            return _ORIGINAL_THREAD_START(thread, *args, **kwargs)
        except BaseException:
            with _LOCK:
                # Re-read the guard's own evidence after the raise. A thread
                # object that the dispatcher has seen has produced at least one
                # trace event, so it ran, and its events and tampers are its
                # only record. A failed start never removes them: "did it run"
                # is decided from this record, not from Thread internals, and a
                # thread that reached it is never purged.
                started = thread in _THREAD_SEEN
            if started:
                raise
            with _LOCK:
                if old_phase is _MISSING:
                    _THREAD_PHASE.pop(thread, None)
                else:
                    _THREAD_PHASE[thread] = old_phase
                if old_owner is _MISSING:
                    _THREAD_OWNERS.pop(thread, None)
                else:
                    _THREAD_OWNERS[thread] = old_owner
                if old_unowned:
                    _UNOWNED_THREADS.add(thread)
                else:
                    _UNOWNED_THREADS.discard(thread)
                dropped = 0
                for key, events in list(_EVENTS.items()):
                    kept = [
                        event for event in events if event.thread is not thread
                    ]
                    dropped += len(events) - len(kept)
                    if len(kept) != len(events):
                        for event in events:
                            if event.thread is thread:
                                _release_exception(
                                    (
                                        "bound",
                                        key[0],
                                        key[1],
                                        event.thread,
                                        event.filename,
                                        event.lineno,
                                        event.function,
                                    ),
                                    event.instance,
                                )
                        if kept:
                            _EVENTS[key] = kept
                        else:
                            _EVENTS.pop(key, None)
                for key, tampers in list(_TAMPER.items()):
                    kept_tampers = [
                        entry for entry in tampers if entry[0] is not thread
                    ]
                    removed = len(tampers) - len(kept_tampers)
                    dropped += removed
                    if removed:
                        _TAMPER_TOTAL -= removed
                        if kept_tampers:
                            _TAMPER[key] = kept_tampers
                        else:
                            _TAMPER.pop(key, None)
                if dropped and state.nodeid is not None:
                    _UNPROVEN.setdefault(state.nodeid, []).append(
                        "event from a thread whose start failed"
                    )
            raise

    return wrapper


class _Phase:
    def __init__(self, item, phase: str) -> None:
        self.item = item
        self.phase = phase
        self.state: _PhaseState | None = None

    def __enter__(self):
        _prune_threads()
        nodeid = self.item.nodeid
        state = _PhaseState(
            nodeid=nodeid,
            phase=self.phase,
            dispatcher=_dispatcher,
            previous_main=sys.gettrace(),
            previous_thread=threading.gettrace(),
            saved_sys_settrace=sys.settrace,
            saved_thread_settrace=threading.settrace,
            saved_thread_start=threading.Thread.start,
            sys_wrapper=None,
            thread_wrapper=None,
        )
        state.sys_wrapper = _sys_settrace_wrapper(state)
        state.thread_wrapper = _thread_settrace_wrapper(state)
        state.saved_raw_starts = _present_raw_starts()
        state.raw_start_wrappers = tuple(
            _start_new_thread_wrapper(f"{owner.__name__}.{name}", function)
            for owner, name, function in state.saved_raw_starts
        )
        _CURRENT["nodeid"] = nodeid
        _CURRENT["phase"] = self.phase
        _CURRENT["main_ident"] = threading.get_ident()
        _CURRENT["previous_main"] = state.previous_main
        _CURRENT["previous_thread"] = state.previous_thread
        with _LOCK:
            _EXECUTED.add(nodeid)
            if self.phase == "call":
                _CALLED.add(nodeid)
        state.before_threads = set(threading.enumerate())
        _ORIGINAL_THREAD_SETTRACE(_dispatcher)
        _ORIGINAL_SYS_SETTRACE(_dispatcher)
        sys.settrace = state.sys_wrapper
        threading.settrace = state.thread_wrapper
        threading.Thread.start = _thread_start_wrapper(state)
        for (owner, name, _function), wrapper in zip(
            state.saved_raw_starts, state.raw_start_wrappers
        ):
            setattr(owner, name, wrapper)
        self.state = state
        return state

    def __exit__(self, exc_type, exc, traceback):
        global _TAMPER_TOTAL
        state = self.state
        if state is None:
            return False
        if sys.settrace is not state.sys_wrapper:
            _record_tamper("the sys.settrace module attribute was rebound")
        if threading.settrace is not state.thread_wrapper:
            _record_tamper("the threading.settrace module attribute was rebound")
        for (owner, name, _function), wrapper in zip(
            state.saved_raw_starts, state.raw_start_wrappers
        ):
            if getattr(owner, name, None) is not wrapper:
                _record_tamper(
                    f"the {owner.__name__}.{name} module attribute was rebound"
                )
        if sys.gettrace() is not state.dispatcher:
            _record_tamper("the main thread tracer is not the guard dispatcher")
        after_threads = set(threading.enumerate())
        new_threads = after_threads - state.before_threads
        key = (state.nodeid, state.phase)
        outlived = set()
        with _LOCK:
            if new_threads:
                bucket = _OUTLIVED.setdefault(key, [])
                for thread in new_threads:
                    bucket.append(f"thread outlived the phase: {thread.name}")
                    if _THREAD_OWNERS.get(thread) == key:
                        outlived.add(thread)
                _UNPROVEN.setdefault(state.nodeid, []).append(
                    "thread outlived the phase"
                )
            events = _EVENTS.get(key, [])
            moved_events = [event for event in events if event.thread in outlived]
            if moved_events:
                for event in moved_events:
                    _release_exception(
                        (
                            "bound",
                            key[0],
                            key[1],
                            event.thread,
                            event.filename,
                            event.lineno,
                            event.function,
                        ),
                        event.instance,
                    )
                _EVENTS[key] = [event for event in events if event.thread not in outlived]
                _UNPROVEN.setdefault(state.nodeid, []).append(
                    "AssertionError from a thread that outlived the phase"
                )
            tampers = _TAMPER.get(key, [])
            moved_tampers = [
                entry for entry in tampers if entry[0] in outlived
            ]
            if moved_tampers:
                _TAMPER[key] = [
                    entry for entry in tampers if entry[0] not in outlived
                ]
                _TAMPER_TOTAL -= len(moved_tampers)
                _UNPROVEN.setdefault(state.nodeid, []).append(
                    "tamper from a thread that outlived the phase"
                )
        _prune_threads()
        sys.settrace = state.saved_sys_settrace
        threading.settrace = state.saved_thread_settrace
        threading.Thread.start = state.saved_thread_start
        for (owner, name, function), _wrapper in zip(
            state.saved_raw_starts, state.raw_start_wrappers
        ):
            setattr(owner, name, function)
        _ORIGINAL_SYS_SETTRACE(state.previous_main)
        _ORIGINAL_THREAD_SETTRACE(state.previous_thread)
        _CURRENT["nodeid"] = None
        _CURRENT["phase"] = None
        _CURRENT["main_ident"] = None
        _CURRENT["previous_main"] = None
        _CURRENT["previous_thread"] = None
        self.state = None
        return False


def _guarded(item) -> bool:
    return item.nodeid in PIN_SET


def pytest_fixture_setup(fixturedef, request):
    """Record the decomposition session fixture initialized outside a guarded phase."""
    if fixturedef.argname != "base_root":
        return None
    code = getattr(fixturedef.func, "__code__", None)
    if code is None or os.path.realpath(code.co_filename) != _DECOMPOSITION_FILE:
        return None
    if _CURRENT["nodeid"] in PIN_SET:
        return None
    item = getattr(request, "_pyfuncitem", None)
    label = (
        getattr(item, "nodeid", "")
        or getattr(request.node, "nodeid", "")
        or getattr(request.node, "name", "")
        or type(request.node).__name__
    )
    with _LOCK:
        _FIXTURE_OUTSIDE.append(
            f"base_root initialized outside a guarded phase (node: {label})"
        )
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    if not _guarded(item):
        return (yield)
    with _Phase(item, "setup"):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    if not _guarded(item):
        return (yield)
    with _Phase(item, "call"):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    if not _guarded(item):
        return (yield)
    with _Phase(item, "teardown"):
        return (yield)


def _diagnostic(event: _Event, nodeid: str, phase: str) -> str:
    return (
        "L9 runtime pin guard: swallowed AssertionError\n"
        f"node: {nodeid}\n"
        f"phase: {phase}\n"
        f"site: {event.filename}:{event.lineno} in {event.function}\n"
        f"exception: {type(event.instance).__name__}({str(event.instance)!r})"
    )


def _tamper_diagnostic(messages: list[str], nodeid: str, phase: str) -> str:
    details = "\n".join(f"tamper: {message}" for message in messages)
    return (
        "L9 runtime pin guard: the guarded trace was tampered with\n"
        f"node: {nodeid}\n"
        f"phase: {phase}\n"
        f"{details}"
    )


def _authored_match(exemption: Exemption, event: _Event) -> bool:
    """Exact match, or the authored message plus pytest's own explanation.

    No whitespace is stripped anywhere. The two-space indent pytest writes on a
    rewritten continuation line is the signal that separates it from pytest's
    column-0 explanation, so stripping would delete the signal and accept a
    changed author message.
    """
    if os.path.realpath(event.filename) != os.path.realpath(exemption.file):
        return False
    if event.lineno != exemption.line:
        return False
    if event.function != exemption.function:
        return False
    if type(event.instance) is not exemption.exception:
        return False
    text = str(event.instance)
    authored = exemption.message
    if text == authored:
        return True
    prefix = authored + "\n"
    if not text.startswith(prefix):
        return False
    explanation = text[len(prefix):]
    return explanation.startswith("assert ") or explanation.startswith("assertion")


def _apply_exemptions(nodeid: str, events: list[_Event]) -> list[_Event]:
    if not EXEMPT:
        return events
    remaining = list(events)
    for exemption in EXEMPT:
        if exemption.nodeid != nodeid:
            continue
        if nodeid in _EXCUSED_NODES:
            continue
        for index, event in enumerate(remaining):
            if _authored_match(exemption, event):
                del remaining[index]
                _EXCUSED_NODES.add(nodeid)
                break
    return remaining


def _mark_failed(report, item, text: str) -> None:
    report.outcome = "failed"
    report.longrepr = text
    if hasattr(report, "wasxfail"):
        item.session.testsfailed += 1
        item.session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _append_evidence(report, text: str) -> None:
    section = getattr(report, "sections", None)
    if section is not None:
        section.append(("runtime pin guard", text))
    else:
        report.longrepr = f"{report.longrepr}\n{text}"


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    nodeid = item.nodeid
    with _LOCK:
        events = _EVENTS.pop((nodeid, report.when), [])
        tampers = _TAMPER.pop((nodeid, report.when), [])
        _release_phase_claims(nodeid, report.when)
    global _SWALLOWED
    if not events and not tampers:
        final = report
    elif tampers:
        diagnostic = _tamper_diagnostic(
            [message for _thread, message in tampers], nodeid, report.when
        )
        if report.failed:
            _append_evidence(report, diagnostic)
        else:
            _mark_failed(report, item, diagnostic)
        final = report
    else:
        remaining = _apply_exemptions(nodeid, events)
        if not remaining:
            final = report
        else:
            excinfo = call.excinfo
            expected_xfail = (
                report.skipped
                and hasattr(report, "wasxfail")
                and excinfo is not None
                and all(event.instance is excinfo.value for event in remaining)
            )
            if expected_xfail:
                final = report
            else:
                diagnostic = _diagnostic(remaining[0], nodeid, report.when)
                if report.failed:
                    _append_evidence(report, diagnostic)
                else:
                    _SWALLOWED += 1
                    _mark_failed(report, item, diagnostic)
                final = report
    if final.skipped and not hasattr(final, "wasxfail"):
        with _LOCK:
            _SKIPPED.add(nodeid)
    return final


def pytest_collection_finish(session):
    global _SELECTED
    with _LOCK:
        _SELECTED = {item.nodeid for item in session.items} & PIN_SET


def pytest_sessionfinish(session):
    global _STALE, _UNVERIFIED
    stale: list[str] = []
    unverified: list[str] = []
    for exemption in EXEMPT:
        if exemption.nodeid not in PIN_SET:
            continue
        if exemption.nodeid not in _SELECTED:
            continue
        if exemption.nodeid in _SKIPPED:
            unverified.append(
                f"unverified exemption: {exemption.nodeid} was skipped"
            )
            continue
        if exemption.nodeid not in _EXECUTED:
            continue
        if exemption.nodeid in _EXCUSED_NODES:
            continue
        stale.append(
            f"stale exemption: {exemption.nodeid} no longer raises "
            f"{exemption.exception.__name__}({exemption.message!r}) at "
            f"{exemption.file}:{exemption.line} in {exemption.function}"
        )
    _UNVERIFIED = unverified
    if stale:
        _STALE = stale
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _counts() -> dict[str, int]:
    with _LOCK:
        selected = len(_SELECTED)
        executed = len(_CALLED & PIN_SET)
        skipped = len(_SKIPPED & PIN_SET)
        not_selected = len(PIN_SET) - selected
        tamper = _TAMPER_TOTAL
        threads = sum(len(names) for names in _OUTLIVED.values())
        unproven = len(_UNPROVEN) + len(_FIXTURE_OUTSIDE)
        exemptions = len(_EXCUSED_NODES)
        unverified_count = len(_UNVERIFIED)
    return {
        "guarded": len(PIN),
        "pin": len(PIN),
        "exempt": len(EXEMPT),
        "selected": selected,
        "executed": executed,
        "not_selected": not_selected,
        "skipped": skipped,
        "swallowed": _SWALLOWED,
        "tamper": tamper,
        "threads": threads,
        "exemptions": exemptions,
        "unverified": unverified_count,
        "unproven": unproven,
    }


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    counts = _counts()
    integrity = "tampered" if counts["tamper"] or _STALE else "ok"
    machine = (
        "runtime pin guard: "
        f"guarded={counts['guarded']} pin={counts['pin']} exempt={counts['exempt']} "
        f"selected={counts['selected']} executed={counts['executed']} "
        f"not_selected={counts['not_selected']} skipped={counts['skipped']} "
        f"swallowed={counts['swallowed']} integrity={integrity} "
        f"tamper={counts['tamper']} threads_outliving={counts['threads']} "
        f"exemptions={counts['exemptions']} unverified={counts['unverified']} "
        f"unproven={counts['unproven']}"
    )
    terminalreporter.write_sep("=", "runtime pin guard")
    terminalreporter.write_line(machine)
    terminalreporter.write_line(
        f"guarded nodes: {counts['guarded']} ({counts['pin']} pin, "
        f"{counts['exempt']} exempt)"
    )
    terminalreporter.write_line(
        f"selected: {counts['selected']}, executed: {counts['executed']}, "
        f"not selected: {counts['not_selected']}, skipped: {counts['skipped']}"
    )
    terminalreporter.write_line(
        f"swallowed AssertionError: {counts['swallowed']}"
    )
    terminalreporter.write_line(f"trace integrity: {integrity}")
    terminalreporter.write_line(f"tamper: {counts['tamper']}")
    terminalreporter.write_line(
        f"threads outliving their phase: {counts['threads']}"
    )
    terminalreporter.write_line(f"exemptions: {counts['exemptions']}")
    terminalreporter.write_line(f"unverified exemptions: {counts['unverified']}")
    terminalreporter.write_line(f"unproven: {counts['unproven']}")
    terminalreporter.write_line(
        "unproven evidence is reported, not failed: it does not change the "
        "exit status"
    )
    for line in _FIXTURE_OUTSIDE:
        terminalreporter.write_line(line)
    for line in _UNVERIFIED:
        terminalreporter.write_line(line)
    for nodeid, reasons in sorted(_UNPROVEN.items()):
        for reason in reasons:
            terminalreporter.write_line(f"unproven: {nodeid} ({reason})")
    for (nodeid, phase), names in sorted(_OUTLIVED.items()):
        for name in names:
            terminalreporter.write_line(f"{name} (node: {nodeid}, phase: {phase})")
    for line in _STALE:
        terminalreporter.write_line(line)


_validate_registry(PIN, EXEMPT)
