# Adapter diagnosis RFC (Q22)

Status: design proposal for the Q22 design gate, amendment 2, documentation
only. It approves nothing and changes no source, tests, fixtures, schemas,
adapters, workflows, release files or runtime behaviour. Q23 is a separate
implementation PR and needs this RFC accepted first. Design acceptance is not
implementation acceptance.

This RFC is written against `main` at
`840e65ef4d7bacddfec58fb6dc20098028c1c02c`, which includes the merged Q01, Q02,
Q04, Q05, Q06, Q10, Q12 and Q28 work. Reproduction and prototype runs used only
disposable locations outside the repository; no tracked file other than this
RFC is added.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. Adapter discovery imports
installed plugin code, which is an execution boundary. Eligible panel: Opus
direct route, Sol and DeepSeek only. Neon, Gemini and any hosted fallback
(including a hosted Opus fallback route) are excluded for planning,
implementation and review of this unit; the ordinary four-seat panel is not
eligible. An unavailable seat is recorded as unavailable, never as ACCEPT, and
is never replaced. No implementation starts until all three eligible seats
accept this RFC unanimously.

Amendment history:

- Amendment 1 (20 December 2026): folds design-gate review findings. Opus
  returned REJECT with blockers B1 and B2; DeepSeek returned ACCEPT WITH
  LIMITATIONS; Sol was unavailable (HTTP 429). This amendment changes the
  unsafe-name rule so entry points are loaded and classified as the registry
  would classify them, aligns the value-shape check with
  `EntryPoint.pattern`, catches `SystemExit` and redirects Python-level
  stdout/stderr around plugin import in diagnose mode only, defines fixed text
  and JSON errors for every exit-2 error code, adds metadata access guards and
  Q23 fixtures, documents metadata and scoped-query limits, and updates the
  text example, error labels and test plan.
- Amendment 2 (20 December 2026): folds the final design-gate findings. One
  eligible seat returned ACCEPT WITH LIMITATIONS with non-blocking
  clarifications, one returned REJECT solely on the section 4.4 example
  summary arithmetic and the section 4.5 column wording, and the third
  eligible seat remained unavailable (HTTP 429). This amendment corrects the
  text example summary to `healthy=2 problems=1 absent=0 total=3`, renames the
  section 4.5 writes column to filesystem writes and records every exit code
  as writing no files with output described separately, scopes the load-time
  Python-level stdout/stderr redirection and records its residual limits,
  documents registry parity exclusions and the `SystemExit` trust boundary,
  and decides and adds Q23 tests for error precedence, the 256-record cap
  under `--adapter`, `finally` stream restoration and unsafe-name query
  refusal. The RFC still needs a fresh unanimous eligible panel review before
  Q23 starts.

## 1. Summary and decision

`flagmark experiment adapters` and legacy `runevidence adapters` list adapters
that the current interpreter can load. `available_adapters()` silently skips an
installed entry point when its `ep.load()` raises any `Exception`, so an
installed adapter whose module fails to import produces exactly the same output
and exit code as an adapter that was never installed. The default list is
therefore unable to answer the first-use question "why is my adapter missing
from this list?". Existing output is not already explanatory, so the Q22
SKIP/NOT JUSTIFIED condition is not met (evidence in section 2.4).

Decision: add one narrow, read-only, opt-in diagnostic branch to the existing
`adapters` command:

```text
flagmark experiment adapters --diagnose [--json] [--adapter NAME]
runevidence adapters --diagnose [--json] [--adapter NAME]
```

`--diagnose` enumerates installed entry points in the `runevidence.adapters`
entry point group, classifies each one safely, and prints either a fixed text
report or one stable JSON document. The optional `--adapter NAME` restricts the
report to one adapter name and explicitly reports `absent` when neither a
built-in nor an installed entry point has that name. Default `adapters` and
`adapters --json` keep their exact bytes, exit codes, latency and code path.

The design deliberately:

- adds no new top-level command and no new route to the workspace CLI;
- changes no normal registry, validation or authoring semantics;
- never auto-installs, uninstalls, resolves dependencies, accesses the network,
  reads an experiment folder, takes a writer lock or writes anything;
- never calls adapter methods such as `discover`, `extract`, `claims_summary`,
  `read_summary`, `schema_for_flags` or `_tag_inventory`;
- reports fixed status codes and fixed remediation lines, never an exception
  message, class name, traceback, entry point value, module file path,
  interpreter path, environment value or traceback frame;
- does not include a raw or verbose detail mode in Q23.

## 2. Current-code, test, documentation and reproduction inventory

### 2.1 Entry point group, registry and discovery import behaviour

`src/runevidence/adapters/__init__.py` owns the registry:

- `ENTRY_POINT_GROUP` at `src/runevidence/adapters/__init__.py:23` is
  `runevidence.adapters`.
- `BUILTIN` at `src/runevidence/adapters/__init__.py:24` contains only
  `GenericAdapter`, registered under the name `generic`. There is no other
  built-in adapter.
- `available_adapters` at `src/runevidence/adapters/__init__.py:27` starts
  with a copy of `BUILTIN`, iterates `entry_points(group=ENTRY_POINT_GROUP)`,
  and checks `if ep.name in found` before loading. A built-in name therefore
  always wins and a plugin cannot shadow `generic`.
- For every other entry point it calls `ep.load()` at
  `src/runevidence/adapters/__init__.py:33` inside `try ... except Exception`,
  and on failure silently `continue`s at lines 34 and 35. It never logs,
  records or reports the failure. It then accepts the result only when
  `isinstance(cls, type) and issubclass(cls, Adapter)` at
  `src/runevidence/adapters/__init__.py:36`. A non-class or wrong class is
  also skipped silently. A later entry point with the same name is tried only
  when no earlier load succeeded, because only successful loads are inserted
  into `found` at `src/runevidence/adapters/__init__.py:37`.
- `get_adapter` at `src/runevidence/adapters/__init__.py:41` calls
  `available_adapters()` again for each lookup and raises
  `KeyError("Unknown adapter ... Available: ...")` at line 44 when the name is
  absent. It instantiates the selected class with `adapters[name]()` at
  `src/runevidence/adapters/__init__.py:45`; discovery loads every eligible
  plugin module even when the caller asks for one adapter name.
- `summary_claimants` at `src/runevidence/adapters/__init__.py:48` calls
  `available_adapters()` at line 56, then inspects only manifest metadata keys
  present in the installed registry. Exceptions from `claims_summary` become
  the reason `broken` at lines 71 to 73; a broken plugin cannot suppress the
  unverified warning, but the default `adapters` list still does not name it.

There is no shape check on the entry point value before `ep.load()`, no check
that a loaded adapter class's `name` attribute equals the entry point name, no
error counter, no stderr warning and no stable diagnostic status. The
silent-skip rule is intentional for ordinary CLI resilience and must remain
unchanged for normal discovery.

### 2.2 CLI and adapter loading in normal commands

- `src/runevidence/cli.py`: `cmd_adapters` at `src/runevidence/cli.py:4306`
  calls `available_adapters()` at line 4307 and renders only the successful
  entries. Text output at line 4327 is the fixed-width name plus description.
  JSON output at line 4309 emits `format: "runevidence-adapters-v1"`,
  `version: "0.1"`, a sorted `adapters` list with `name`, `description` and
  `module`, and `exit_code: 0`; it always returns `EXIT_OK`. Errors from
  `ep.load()` are already swallowed before either renderer runs.
- The parser at `src/runevidence/cli.py:4851` registers `adapters` with only
  `--json`; `add_argument` at `src/runevidence/cli.py:4852` is the only option.
- `src/runevidence/flagmark_cli.py`: `experiment_cli` at
  `src/runevidence/flagmark_cli.py:123` routes `flagmark experiment ...` to
  `runevidence.cli.main` with the remaining arguments unchanged. Both
  `flagmark experiment adapters` and legacy `runevidence adapters` therefore
  execute the same handler and currently produce byte-identical output. The
  `workspace` scope delegates to `rungraph_cli` and has no `adapters` route.
- `cmd_init` calls `get_adapter(args.adapter)` at
  `src/runevidence/cli.py:2666`; an unknown or broken name prints
  `ERROR: Unknown adapter ...` and exits 2, but cannot distinguish a never
  installed name from an installed plugin that silently failed to load.
- `cmd_rescan` calls `get_adapter` for an explicit adapter at
  `src/runevidence/cli.py:2049` and `_infer_rescan_adapter` calls
  `available_adapters()` at `src/runevidence/cli.py:1662`. `adapter_tags` calls
  `get_adapter(adapter_name)` at `src/runevidence/adapter_tags.py:264` and maps
  any failure to fixed `UNKNOWN_ADAPTER`.
- `cmd_validate` at `src/runevidence/cli.py:318` runs `run_checks` at line 323.
  Ordinary local file, locator and claim checks do not consult the adapter
  registry. The only normal validation path that does is the schema 0.1/0.2
  MLflow-summary shape check in `src/runevidence/checks/results.py`: it imports
  `summary_owner` at line 1455 and calls it at line 1510 only inside the
  locator-less `SUMMARY_SCHEMAS` branch guarded by `summary_shape` at line
  1496. `summary_owner` at `src/runevidence/summaries.py:73` delegates to
  `summary_claimants(manifest, result)` at line 76, which calls
  `available_adapters()`. The same summary-claim path is used by `rehash`/edit
  refresh at `src/runevidence/edit.py:380`. Normal validation without such a
  result never loads plugin entry points, and diagnostic work must not add a
  load to it.

### 2.3 Existing tests and documentation

Relevant tests at this base:

- `tests/test_cli.py`: `test_adapters_lists_the_builtin_generic_adapter` at
  `tests/test_cli.py:272` calls `main(["adapters"])` at line 273 and asserts
  exit 0 and `generic` in stdout.
- `tests/test_cli_adapters_json.py`:
  `test_adapters_json_lists_every_installed_adapter` at
  `tests/test_cli_adapters_json.py:10` pins `adapters --json`, includes
  `main(["adapters", "--json"])` at line 11, and checks format, sorted names,
  `generic` module and description.
- `tests/test_adapters.py`: `test_unknown_adapter_raises_key_error` at
  `tests/test_adapters.py:322` checks `get_adapter("nope")` at line 324;
  `test_core_never_imports_tool_libraries` at `tests/test_adapters.py:360`
  forbids core imports of tool libraries; init refusal tests cover adapter
  errors but not broken entry point discovery.
- `tests/test_summaries.py`:
  `test_an_eligible_adapter_claims_and_a_raising_one_is_broken` at
  `tests/test_summaries.py:66` pins the `broken` summary reason through
  `summary_claimants(manifest, result)` at line 72.
- `tests/test_migrate_core.py` line 1465 and `tests/test_rescan_cli.py` line
  328 monkeypatch `available_adapters` for unrelated read-only/writer tests.
- `tests/test_flagmark_packaging.py` line 143 pins the seven adapter
  distributions' `project.entry-points."runevidence.adapters"` table and
  `runevidence_<adapter>:<class>` values.
- Parser-route snapshots in `tests/test_experimental_cli_parser_contract.py`,
  `tests/test_experimental_staged_reader.py` and
  `tests/test_experimental_versioned_manifest.py` pin the route set; adding
  flags to an existing route must not add a route. The same parser contract
  file pins the reviewed current `CLI_HASH` as an exact byte digest: Q23 must
  update that current pin for its reviewed CLI bytes while preserving every
  historical pin, and must update any route snapshot only if its current
  expectation changes.
- `tests/test_release_workflow.py` lines 1079 and 1249 run the existing
  `flagmark experiment adapters --json` in release/wheel jobs; their default
  JSON shape must stay byte-compatible.
- `tests/test_docs_contract.py`:
  `test_cli_reference_names_every_public_cli_route_and_flagmark_form` at
  `tests/test_docs_contract.py:174` checks every route name;
  `test_every_public_route_flag_is_named_in_the_reference` at
  `tests/test_docs_contract.py:460` requires every new public option such as
  `--diagnose` and `--adapter` to be documented in `docs/cli-reference.md`.
  `tests/test_docs_contract.py:397` also checks relative links on the listed
  public pages.

Documentation inventory at this base:

- `docs/adapters.md` lines 86 to 97 show the entry point snippet and state that
  built-in names cannot be overridden and a plugin that fails to import is
  skipped rather than breaking the CLI. It does not tell a user how to see
  which installed plugin was skipped or why.
- `docs/cli-reference.md` line 355 documents `adapters` and
  `flagmark experiment adapters` with `--json` only.
- `docs/migration-to-flagmark.md` lines 133 to 136 document checking discovery
  with the two `adapters` commands and the unchanged entry point group.
- `docs/limits-and-platform.md` lines 253 to 255 list `adapters` among
  read-only or diagnostic commands.
- `docs/platform.md` lines 18 to 35 record the adapter platform matrix:
  `generic`, `hydra`, `mlflow` and `tensorboard` work on Linux and Windows;
  `keras`, `lightning`, `sacred` and `wandb` refuse on Windows because they
  require POSIX directory-descriptor reads. That refusal happens in adapter
  execution, not at entry point import, and is not a missing dependency.

### 2.4 Q22 reproduction: healthy, missing and installed-but-broken fixtures

Reproduced on 20 December 2026 in a disposable Python 3.12.3 virtual
environment with published `flagmark==0.2.0a2` and no repository checkout on
`sys.path`. Two local fixture packages were built from disposable sources:

- `flagmark-healthy-fixture` version `0.0.1` registers entry point
  `healthyfixture = healthy_fixture:Adapter`; its module subclasses
  `GenericAdapter` with `name = "healthyfixture"`.
- `flagmark-broken-fixture` version `0.0.1` registers entry point
  `brokenfixture = broken_fixture:Adapter`; its module imports a nonexistent
  module at import time, so `ep.load()` raises `ModuleNotFoundError`.

`flagmark experiment adapters` and `runevidence adapters` always exited 0,
wrote nothing to stderr, and produced identical bytes for the same
environment. Five timed runs per mode gave the following observed shapes
(times include Python startup on the shared host and are not a benchmark):

| Installed state | Text bytes | Text SHA-256 | JSON bytes | JSON SHA-256 | Median text / JSON |
| --- | --- | --- | --- | --- | --- |
| Neither fixture installed | 81 | `196e569514302f7c3baa3b2ad7d9025c35346a9996446df9772127f82f2cb593` | 277 | `4e468394bff1ab80fd45a514516d5baa71b23878fa377c8ae49af5ecc6b8b91b` | 289.7 ms / 345.6 ms |
| Healthy fixture only | 164 | `0d12280bef1fc7b6fe5bf1b8f7a985e9a039bb8d034259c410adce4c5409f2ca` | 448 | `2faf4bf405bb5092c1d9468a64d0ecf86327d0d919ce80566aa9a00d17746228` | 362.1 ms / 305.3 ms |
| Healthy and broken installed | 164 | `0d12280bef1fc7b6fe5bf1b8f7a985e9a039bb8d034259c410adce4c5409f2ca` | 448 | `2faf4bf405bb5092c1d9468a64d0ecf86327d0d919ce80566aa9a00d17746228` | 238.8 ms / 218.1 ms |
| Broken fixture only | 81 | `196e569514302f7c3baa3b2ad7d9025c35346a9996446df9772127f82f2cb593` | 277 | `4e468394bff1ab80fd45a514516d5baa71b23878fa377c8ae49af5ecc6b8b91b` | 231.7 ms / 295.3 ms |

The healthy-and-broken output was byte-identical to healthy-only in both text
and JSON. The broken-only output was byte-identical to the baseline with
neither fixture. In the healthy-and-broken state,
`importlib.metadata.entry_points(group="runevidence.adapters")` listed both
`brokenfixture = broken_fixture:Adapter` (distribution
`flagmark-broken-fixture` 0.0.1) and `healthyfixture =
healthy_fixture:Adapter` (distribution `flagmark-healthy-fixture` 0.0.1).
Direct `ep.load()` of `brokenfixture` raised `ModuleNotFoundError` for its
missing dependency. Default `adapters` showed only `generic` and
`healthyfixture`.

Calling `flagmark experiment init EMPTY --adapter brokenfixture` in the
healthy-and-broken environment exited 2 with:

```text
ERROR: Unknown adapter 'brokenfixture'. Available: generic, healthyfixture
```

Calling the same command with the never-installed name `missingfixture` exited
2 with the same shape:

```text
ERROR: Unknown adapter 'missingfixture'. Available: generic, healthyfixture
```

The only visible difference between the two cases requires the user to inspect
package metadata or know the entry point group manually. `flagmark` and
`runevidence` forms matched byte-for-byte. This is the observed usability gap:
not-installed, installed-but-broken and built-in-conflict cases are not
distinguishable from the public CLI today, although an installation diagnostic
can make them explicit without changing normal discovery.

## 3. Trust boundary and threat model

### 3.1 What diagnosis executes and what it does not

`--diagnose` runs in the selected interpreter and enumerates its installed
distributions through `importlib.metadata.entry_points`. Classifying a healthy
versus broken entry point requires calling `ep.load()` for entries that normal
discovery would attempt. That executes the plugin module's import-time code,
including package `__init__.py` and module top-level statements. This is the
same trust boundary as the existing `adapters` command, `init --adapter`,
`rescan`, `adapter-tags` and the summary-shaped validation path. The
diagnostic is not a sandbox, signature verifier, package provenance check or
security scanner. An installed plugin already has the user's process
permissions and can read, write, spawn processes, mutate the environment, print
or use the network during import; redaction of the diagnostic's own fields and
Python-level stream redirection during load in diagnose mode cannot stop a
malicious plugin from writing directly to file descriptors, producing output
after load, calling `os._exit`, or performing side effects. Only install
trusted adapter distributions.

Diagnosis itself does not read a manifest or experiment folder, create a
writer lock, write a backup or manifest, open a SQLite cache, call `discover`,
`extract`, `claims_summary`, `read_summary`, `schema_for_flags`,
`_tag_inventory` or any other adapter method, or probe host filesystem
capabilities. It imports entry points only.

### 3.2 Environment contamination, malicious `__init__`, import cycles and partial state

- Entry point metadata comes from the current interpreter's installed
  distributions, including anything on `sys.path` and `PYTHONPATH`. Running a
  different interpreter or virtual environment produces that interpreter's
  view; the command cannot inspect another environment.
- `importlib.metadata` keeps at most one distribution per normalized
  distribution name. Duplicate-name fixtures therefore use distinct installed
  distributions with distinct normalized distribution names that both declare
  the same adapter entry point name; fixtures cannot create two distributions
  by reusing one normalized distribution name.
- A plugin's `__init__.py` may mutate `sys.modules`, `sys.path`, `os.environ`,
  warnings, monkeypatch core modules or leave files behind. Diagnosis neither
  rolls these effects back nor isolates them. In diagnose mode only, the
  duration of each `ep.load()` call redirects Python-level `sys.stdout` and
  `sys.stderr` to a bounded discard sink and restores both streams in a
  `finally` block immediately after the call, so ordinary `print()` calls,
  warnings or uncaught import messages during load do not corrupt the JSON or
  text envelope or leak canary text; captured text is never echoed. This
  redirection covers Python-level writes to the current stream objects during
  `ep.load()` only. It does not cover output after load such as `atexit`
  handlers, background threads or object finalizers, tracebacks from propagated
  `KeyboardInterrupt` or custom `BaseException` subclasses that the interpreter
  prints after the redirection is restored, direct writes to file descriptors
  1 or 2 (`os.write`, native extension output), writes through saved stream
  references such as `sys.__stdout__` or `sys.__stderr__`, or `os._exit()`,
  which bypasses Python exception handling and stream redirection. Those are
  accepted residual limits: a hostile or careless plugin can still write
  arbitrary bytes, truncate the document, emit a traceback or terminate the
  process. The stable envelope is therefore guaranteed for the command's own
  fields only when plugin imports make no writes through those channels during
  or after load and raise no propagated `BaseException` whose traceback
  reaches the terminal. Normal `available_adapters()` behaviour is unchanged
  and adds no redirection.
- A failed import can leave partially initialised modules or submodules in
  `sys.modules` and can leave other side effects. Later entries in the same
  invocation see that partial state. For a full diagnosis the diagnostic
  mirrors normal discovery's import attempt order so it does not introduce a
  different execution order, and it makes no cleanup guarantee. With
  `--adapter NAME`, unrelated entries are not loaded, so module import order
  and plugin side effects may differ from a full discovery or from normal
  `available_adapters()` in the same environment.
- Import cycles can raise `ImportError`, `RecursionError` or another `Exception`;
  these are classified as `import-failed`. `ModuleNotFoundError` is classified
  as `missing-dependency`, but that status is a best-effort guess: a
  `ModuleNotFoundError` can mean the plugin's own module or one of its
  submodules is missing, not only that a third-party dependency is absent.
  Partial state remains.
- In diagnose mode only, `ep.load()` is additionally guarded against
  `SystemExit`: a plugin that calls `sys.exit()` at import is classified as
  `import-failed`, and its exit code or message is never printed. This
  prevents a plugin from ending the diagnostic process early, producing an
  empty JSON document, or leaking a `SystemExit` message to stderr.
  `KeyboardInterrupt` and other `BaseException` subclasses still propagate;
  the diagnostic never catches `BaseException` wholesale and does not swallow a
  user interrupt. A traceback printed for a propagated `KeyboardInterrupt` or
  custom `BaseException` is outside the load-time stream redirection and
  remains a residual limit. This guarded behaviour is a deliberate difference
  from normal discovery within the same plugin trust boundary: normal
  `available_adapters()` stays unchanged and continues to catch only
  `Exception`, so a `SystemExit` propagates there and stops discovery before
  later entry points. Diagnosis instead classifies that entry as
  `import-failed` and may continue importing later entries that normal
  discovery would not reach. Likewise, if normal discovery's unwrapped
  `isinstance`/`issubclass` check raises, that exception propagates, while
  diagnosis reports `invalid-adapter` and may continue. Both paths execute the
  same trusted installed plugin code, so the additional later imports create
  no new trust boundary, only different reachable import side effects and
  statuses in the same process.
- The entry point value shape check accepts exactly what the standard library
  `EntryPoint.pattern` accepts, including Unicode word characters in module and
  dotted attribute names, whitespace allowed by the pattern, and `[extras]`
  suffixes; no narrower or ASCII-only custom regex is used. An entry point
  whose value does not match that pattern, or whose required shape attributes
  are missing or raise, is reported as `malformed-entry-point` before
  `ep.load()`. That pre-load skip only applies where normal discovery would
  also fail inside `ep.load()` before importing a module and end with no active
  adapter. An entry point that imports a module but resolves to an object that
  is not a class subclassing `Adapter`, or whose class check raises, is
  `invalid-adapter`.
- Built-in conflicts and duplicate names match the normal registry's order and
  skip behaviour: an entry point named `generic` is skipped with
  `built-in-conflict` and never loaded by discovery or diagnosis, and a later
  entry whose actual name was already loaded successfully earlier is skipped
  with `duplicate-name` and never loaded by either path. Only a successful
  load of a valid `Adapter` subclass reserves a name; a failed or invalid
  earlier entry does not prevent a later same-name entry from being attempted.
  Entry point name safety is display-only and never decides whether to load:
  unsafe or odd string names are loaded and classified exactly as the registry
  would classify them, even though their emitted name is null or
  `<invalid-name>` and they can still be active in default `adapters`.

### 3.3 Redaction, error classification and bounded output

Every diagnostic output is built from a closed vocabulary and safe labels:

- Status values are the fixed set `healthy`, `missing-dependency`,
  `import-failed`, `malformed-entry-point`, `invalid-adapter`,
  `built-in-conflict`, `duplicate-name` and `absent`.
- The command never formats `str(exc)`, `repr(exc)`, `type(exc).__name__`, a
  traceback, `ep.value`, a module `__file__`, an absolute path, a URL or an
  environment value. Classification uses only exception type or phase, never
  exception text.
- Adapter names, distribution names and versions are emitted only when they
  match narrow safe-label patterns and length caps (section 4.4). Safe-label
  filtering is applied only to emitted fields, never to loading or status
  classification: an unsafe or overlong entry point name is still loaded and
  classified as the registry would classify it, with its emitted JSON `name`
  null and its text name fixed as `<invalid-name>`. Actual entry point names
  are still used for built-in conflict and duplicate-name comparison.
  Distribution and version metadata access is guarded per record: a missing
  `ep.dist`, a missing attribute, a non-string value or an exception raised
  while reading metadata yields a null field without changing the load status
  and without propagating. Raw user input to `--adapter` is validated before
  being echoed; a path-like, overlong or otherwise unsafe requested name is
  refused with a fixed error and no echo.
- Output is bounded to at most 256 entry point records plus the built-in
  record, with fixed-length labels. The cap counts every entry point returned
  by the group enumeration before any `--adapter` filtering, so a scoped query
  in an over-cap environment also fails closed. Exceeding the record cap fails
  with exit 2 before any plugin import.
- JSON is serialized with ASCII escaping, fixed key order and no NaN or
  infinity values. Text output puts each record on one line and escapes any
  value through the same safe-label step.
- An enumeration failure in `importlib.metadata` is caught and reported as the
  fixed error code `entry-point-enumeration-failed` with exit 2, no exception
  text and no traceback. Every exit-2 fixed error code has an exact fixed text
  line and, when `--json` is present, uses the fixed JSON error envelope in
  sections 4.3 and 4.4.
- There is no `--verbose`, `--traceback` or raw detail mode in Q23. Any future
  detail mode would be a new design gate with its own redaction and canary
  contract; it must not simply print exceptions or paths.

### 3.4 Platform behaviour and intentionally unsupported adapters

`importlib.metadata` and `EntryPoint.load` are standard library APIs on the
supported Python 3.10+ range and require no new dependency. Diagnosis uses no
POSIX-only syscall, directory descriptor, `flock`, symlink walk or filesystem
path operation, so it is available on Linux and Windows and does not introduce
a new platform refusal. Its JSON/text shapes and exit codes are platform
independent.

Status is about entry point import only, not about whether an adapter can
succeed on the host. The built-in `generic` adapter is healthy on every
supported host. The Windows-refused adapters (`keras`, `lightning`, `sacred`
and `wandb`) can still have importable, healthy entry points on Windows; their
`init`/`extract` refusal for POSIX directory-descriptor reads remains
unchanged and is still reported by those commands. `--diagnose` does not probe
host capabilities and must not replace or bypass those refusals.
`docs/platform.md` remains the authority for the adapter matrix.

## 4. Proposed diagnostic surface

### 4.1 Command and compatibility contract

```text
flagmark experiment adapters --diagnose [--json] [--adapter NAME]
runevidence adapters --diagnose [--json] [--adapter NAME]
```

- `--diagnose` is opt-in. Without it, `adapters` and `adapters --json` follow
  the existing code path and remain byte-identical with unchanged exit and
  timing. `--adapter` without `--diagnose` returns fixed error
  `diagnose-required` with exit 2, using the fixed text line or, when `--json`
  is present, the fixed JSON error envelope described below. This check runs
  before requested-name validation, so an unsafe `--adapter` value without
  `--diagnose` reports `diagnose-required`, not `invalid-adapter-name`.
- Both command scopes are the same shared handler, so `flagmark experiment`
  and legacy `runevidence` produce identical output and exits for the same
  interpreter, installed distributions and options.
- `--diagnose` takes no path, does not load a manifest and does not affect
  `validate`, `validate-batch`, `init`, `rescan`, `adapter-tags`, authoring,
  schema, workspace commands or the default adapter registry.
- `--json` selects the stable JSON document described below; without it the
  text report is printed.
- `--adapter NAME` restricts the report to that adapter name and can report
  `absent`. Without it, all built-ins and all installed entry points in the
  group are reported. No hardcoded catalogue of optional adapter package names
  is added; absence of an optional package with no requested name is simply
  not an entry point.

Suggested implementation shape for Q23 (not part of this design-only change):
a small private helper module under `src/runevidence/adapters/` used only by
the `--diagnose` branch of `cmd_adapters`, so normal `available_adapters`,
`get_adapter`, validation and authoring paths do not import or call
diagnostic code. The normal `available_adapters` function itself is not
changed. No new dependency is added.

### 4.2 Enumerated records and status classification

Enumerate `entry_points(group="runevidence.adapters")` once. Count all entry
points returned by that group enumeration before any `--adapter` filtering: if
there are more than 256 entry point records, return exit 2 with the fixed error
`too-many-entry-points` before loading any plugin. The cap is independent of
`--adapter`, so a scoped query in an over-cap environment still returns
`too-many-entry-points`. Otherwise process entries in the order returned by
`importlib.metadata`, mirroring the normal registry's skip rules. Pre-load
skips are limited to cases where normal discovery would also end with no
active adapter from that entry point:

1. Built-in `generic`: include one record with `kind: "built-in"`,
   `status: "healthy"`, null distribution and null version.
2. Obtain the entry point's actual raw name. If the required name attribute is
   missing, is not a string or raises, include a record with null emitted name
   and status `malformed-entry-point` without calling `ep.load()`; this is
   defensive handling for a malformed metadata object, not a name-safety rule.
   For an entry point whose raw string name is a built-in name (`generic`),
   include a record with `kind: "entry-point"`, status `built-in-conflict`; do
   not call `ep.load()` and do not replace the built-in.
3. Entry point whose raw name was already successfully loaded earlier for the
   same name: include a record with status `duplicate-name`; do not call
   `ep.load()`. This matches normal registry order and state: only a prior
   successful load of a valid `Adapter` subclass reserves the raw name, and a
   failed or invalid earlier entry does not.
4. Otherwise check the entry point value shape with the standard library
   `EntryPoint.pattern.match(ep.value)` (or the exact same pattern from that
   standard class), guarding missing attributes, non-string values and pattern
   errors. It must accept everything `EntryPoint.pattern` accepts, including
   Unicode word characters in module and dotted attribute names, permitted
   whitespace and `[extras]`; do not substitute a stricter custom regex. A
   value that does not match, or a shape access that raises, is
   `malformed-entry-point`; do not call `ep.load()`. This matches normal
   discovery because `EntryPoint.load()` would raise before importing a module
   for the same value. Do not check name safety before loading: an unsafe or
   odd string name is loaded and classified exactly as the registry would
   classify it, whether healthy or broken; only its emitted name is redacted.
5. In diagnose mode only, call `ep.load()` while redirecting Python-level
   `sys.stdout` and `sys.stderr` to a bounded discard sink for the duration of
   that call, restoring both streams in a `finally` block even when load raises
   `Exception`, `SystemExit` or a propagated `BaseException` (section 3.2
   records the post-load, `BaseException` traceback, file-descriptor and
   `os._exit` residual limits). Classify inside `except ModuleNotFoundError`,
   `except SystemExit` and `except Exception`:
   `ModuleNotFoundError` is `missing-dependency` (best-effort guess, since the
   plugin's own module or submodule may be the missing module);
   `SystemExit` is `import-failed` with no code or message printed; any other
   `Exception` is `import-failed`. `KeyboardInterrupt` and other
   `BaseException` subclasses propagate; the `finally` block still restores
   the streams. Only after a successful load, guard
   `isinstance(cls, type) and issubclass(cls, Adapter)` in a `try`: a false
   result or an exception raised by the class check is `invalid-adapter`. A
   successful adapter class is `healthy` and reserves its raw name for later
   duplicate detection. A failed or invalid entry does not reserve the name,
   matching the normal registry, so a later entry with the same name can still
   be attempted.
6. Extract distribution and version metadata per record through a guarded
   helper: `ep.dist` may be None, and reading `.name` or `.version` may be
   missing, non-string or raise. Any such failure yields null distribution or
   version fields without changing the load status and without escaping as an
   uncaught exception. Apply the safe-label patterns only to emitted fields;
   the actual raw entry point name remains the key for built-in conflict and
   duplicate-name decisions even when the emitted name is null.

With `--adapter NAME`, validate the requested name as a safe adapter name
before enumeration; an unsafe, path-like or overlong name returns exit 2 with
fixed error `invalid-adapter-name` and no echo, using the fixed text line or,
when `--json` is present, the fixed JSON error envelope. Because the requested
name itself must match the safe adapter name pattern, an installed plugin whose
raw entry point name is unsafe cannot be selected with `--adapter`: passing
that raw name is refused as `invalid-adapter-name` before enumeration, while a
full diagnosis still loads that entry point and reports its record with the
emitted name null or `<invalid-name>`. After validation, restrict processing
to entries with that exact raw name (plus the built-in record if `NAME` is
`generic`) before any load, and process matching entries in metadata order with
the same skip rules; the 256-record cap has already been applied to all
enumerated entry points. Unrelated entries are not loaded; because those
imports are skipped, plugin import order and side effects may differ from a
full diagnosis or normal discovery in the same environment. If neither a
built-in nor an entry point matches, emit one record with `kind: "absent"`,
status `absent`, null distribution and null version. Do not load unrelated
entries. `--adapter NAME` is included in Q23, not deferred.

Closed status table:

| Status | Meaning | Recovery guidance (fixed text) |
| --- | --- | --- |
| `healthy` | Built-in present, or entry point imported and resolved to an `Adapter` subclass. An unsafe raw name can still have this status with emitted name null or `<invalid-name>`. | None needed. Not a claim of platform support or that any adapter method works. |
| `missing-dependency` | Entry point is installed, but `ep.load()` raised `ModuleNotFoundError`. Best-effort guess: the plugin's own module or a submodule may be missing. | Reinstall the exact-pinned adapter package and its dependencies in this Python environment; do not rely on `--no-deps`. |
| `import-failed` | Entry point is installed, but `ep.load()` raised another `Exception` or `SystemExit` during import. | Reinstall the exact-pinned adapter package in this Python environment and check its Python version compatibility; inspect the package only as trusted local code. |
| `malformed-entry-point` | Entry point value does not match `EntryPoint.pattern`, or required shape attributes are missing or raise. Name safety alone never causes this status. | Reinstall the adapter package from its wheel, or its author should correct the entry point declaration. |
| `invalid-adapter` | Entry point imported, but resolved to a non-class, a class not subclassing `runevidence.adapters.Adapter`, or the class check raised. | Install an adapter version compatible with this FlagMark; the package must point at an `Adapter` subclass. |
| `built-in-conflict` | Installed entry point uses a built-in name (`generic`) and is ignored. | Rename or remove the conflicting plugin entry point; built-in names always win. |
| `duplicate-name` | Another entry point with the same raw name loaded successfully earlier and is the active one. One row is kept for each entry point. | Uninstall one of the conflicting distributions so one provider remains. |
| `absent` | Only for `--adapter NAME`: no built-in or installed entry point has that name. | Check the spelling, install the exact-pinned adapter package in the same interpreter, or choose another installed adapter. |

Recovery text never causes installation or mutation; the diagnostic only
prints guidance. Users fix a state explicitly with their package manager in the
environment where they run FlagMark. A user who does not want the package can
uninstall it; FlagMark never uninstalls or disables anything.

### 4.3 JSON envelope

`flagmark experiment adapters --diagnose --json` and
`runevidence adapters --diagnose --json` print one JSON object:

```json
{
  "format": "runevidence-adapters-diagnosis-v1",
  "version": "0.1",
  "entry_point_group": "runevidence.adapters",
  "requested_adapter": null,
  "adapters": [
    {
      "name": "generic",
      "kind": "built-in",
      "status": "healthy",
      "distribution": null,
      "version": null
    },
    {
      "name": "brokenfixture",
      "kind": "entry-point",
      "status": "missing-dependency",
      "distribution": "flagmark-broken-fixture",
      "version": "0.0.1"
    }
  ],
  "summary": {
    "healthy": 1,
    "problems": 1,
    "absent": 0,
    "total": 2
  },
  "exit_code": 1
}
```

Field contract:

- `format` is always `"runevidence-adapters-diagnosis-v1"`; `version` is
  `"0.1"`; `entry_point_group` is always `"runevidence.adapters"`.
- `requested_adapter` is the validated requested name string when
  `--adapter` was supplied, otherwise null.
- Each `adapters` record has exactly the keys `name`, `kind`, `status`,
  `distribution` and `version`, in that order. `kind` is one of `built-in`,
  `entry-point` or `absent`. `name`, `distribution` and `version` are safe
  strings or null. An unsafe entry point name is emitted as null even when its
  load status is `healthy` or an import problem; distribution and version are
  null when `ep.dist` is None, when metadata access is missing or raises, or
  when the value fails its safe-label pattern. `status` is the closed
  vocabulary above.
- `summary` has exactly `healthy`, `problems`, `absent` and `total` counts.
  `problems` counts every status in the problem set
  (`missing-dependency`, `import-failed`, `malformed-entry-point`,
  `invalid-adapter`, `built-in-conflict`, `duplicate-name`); `absent` counts
  `absent` records; `total` equals `healthy + problems + absent`.
- One record is kept for every enumerated entry point, including every
  `duplicate-name` row; duplicate raw names are not collapsed into one record.
- Records are sorted deterministically: valid names ascending, then null names
  last; ties by `kind`, `status`, `distribution` and `version`.
- `exit_code` is `0`, `1` or `2` and matches the process exit.

Fixed JSON error envelope (exit 2, no records, no path or exception text):

```json
{
  "format": "runevidence-adapters-diagnosis-v1",
  "version": "0.1",
  "error": "entry-point-enumeration-failed",
  "exit_code": 2
}
```

Closed error codes: `diagnose-required`, `invalid-adapter-name`,
`entry-point-enumeration-failed`, `too-many-entry-points`. When `--json` is
present, every one of these fixed error codes uses exactly this envelope on
stdout with `error` set to that code and `exit_code` set to 2, and writes no
text error line to stderr. Unexpected usage errors that argparse rejects keep
the existing CLI usage-exit behavior; the handler-level fixed errors above
never include raw input.

### 4.4 Text envelope, safe labels and bounds

Text starts with `Adapter diagnosis (runevidence.adapters)`, then one column
header line, one line per record in the same sorted order, a `Summary:` line,
and, when any problem or absent record exists, a `Next steps:` section. Columns
are separated by exactly two spaces:

```text
Adapter diagnosis (runevidence.adapters)
NAME  STATUS  ORIGIN
brokenfixture  missing-dependency  package flagmark-broken-fixture 0.0.1
generic  healthy  built-in
healthyfixture  healthy  package flagmark-healthy-fixture 0.0.1
Summary: healthy=2 problems=1 absent=0 total=3
Next steps:
missing-dependency: Reinstall the exact-pinned adapter package and its dependencies in this Python environment; do not rely on --no-deps.
```

Each record line has three columns: the safe name (or `<invalid-name>` when
null), status, and origin. Origin is `built-in` for the built-in record, `not
installed` for an `absent` record, `package <distribution> <version>` when both
distribution and version metadata pass the safe-label patterns, and
`installed entry point` otherwise. Text keeps one row per entry point record,
including every `duplicate-name` row, matching the JSON record count.

The `Summary:` line uses the exact keys `healthy`, `problems`, `absent` and
`total` with `=` values. When a problem or absent record exists, `Next steps:`
is followed by one line per problem or absent record in the same sorted record
order, formatted as `<status>: <fixed recovery guidance>` using the closed table
above; no canary, path, exception text or raw metadata appears there.

Fixed exit-2 text errors are exact single lines on stderr, with nothing on
stdout, when `--json` is absent:

| Error code | Exact fixed text line |
| --- | --- |
| `diagnose-required` | `ERROR: --adapter requires --diagnose` |
| `invalid-adapter-name` | `ERROR: invalid adapter name` |
| `too-many-entry-points` | `ERROR: too many adapter entry points (limit 256)` |
| `entry-point-enumeration-failed` | `ERROR: could not enumerate adapter entry points` |

When `--json` is present, each of those codes instead uses the fixed JSON error
envelope on stdout in section 4.3, with no stderr text. These lines never echo
raw input, a path or exception text.

Safe labels are ASCII-escaped and bounded:

- adapter name: `[A-Za-z0-9][A-Za-z0-9._-]{0,79}`;
- distribution: `[A-Za-z0-9][A-Za-z0-9._-]{0,79}`;
- version: `[A-Za-z0-9][A-Za-z0-9._+!-]{0,39}`.

If distribution or version metadata is missing, does not match its pattern or
raises during access, only that field is null and the text origin falls back to
`installed entry point`; the load status still comes from the entry point. If
an entry point raw name does not match the safe adapter name pattern, the
emitted name is null and text prints `<invalid-name>`, but the entry point is
still loaded and classified as the normal registry would classify it, so its
status is not forced to `malformed-entry-point`. Actual raw names remain in use
for built-in conflict and duplicate-name judgments. Output is at most 257
records; JSON and text have no traceback and no path, exception or raw metadata
passthrough from the diagnostic's own fields (section 3.2 records plugin
output residual limits).

### 4.5 Exit codes

| Exit | Meaning | Filesystem writes |
| --- | --- | --- |
| `0` | Diagnosis completed and every reported record is `healthy`; also the full inventory with only the built-in adapter or only healthy optional entry points. | None. |
| `1` | Diagnosis completed and at least one reported record has a problem status, or `--adapter NAME` reported `absent`. This is an adapter-registry finding, not an evidence or validation verdict. | None. |
| `2` | Diagnosis could not run: `--adapter` without `--diagnose` (`diagnose-required`), unsafe requested name (`invalid-adapter-name`), entry point enumeration raised (`entry-point-enumeration-failed`), or the 256-record cap was exceeded (`too-many-entry-points`). No traceback. | None. |

The column records the diagnostic's own filesystem writes, and every exit code
performs none: diagnosis writes no manifest, writer lock, backup, SQLite cache,
experiment file or log file. Plugin import side effects remain governed by
section 3.2. Diagnostic output is described separately in sections 4.3 and
4.4: exits 0 and 1 print the text or JSON report on stdout, exit 2 prints the
fixed JSON error envelope on stdout when `--json` is present, and exit 2
without `--json` prints the exact fixed single-line error on stderr with
nothing on stdout.

A full `--diagnose` with no optional adapters installed reports only `generic`
healthy and exits 0; absent optional packages are not problems unless the
caller explicitly asks for one with `--adapter NAME`. A full diagnosis that
sees one broken installed entry point exits 1. `--diagnose --adapter generic`
when a conflicting plugin uses the `generic` name reports both the built-in
healthy record and the `built-in-conflict` record and exits 1 because a
problem row is present.

## 5. Throwaway prototype evidence

A standalone prototype script outside the repository (no tracked file and no
change to `available_adapters`) was run in the disposable reproduction
environment with additional temporary `.dist-info` fixtures for malformed
entry point values, a wrong-class target, a built-in conflict, a duplicate
name and an import-time exception carrying a private canary path and secret
string. It produced the proposed envelope shapes and the following observed
classifications:

| Fixture | Observed status | Canary/path in output |
| --- | --- | --- |
| Healthy adapter subclass | `healthy` | None |
| Missing dependency at import | `missing-dependency` | None |
| Runtime exception with `CANARY_SECRET_9f /tmp/private/secret-file.txt` | `import-failed` | None |
| Malformed entry point values (`badshape`, `emptyvalue`) | `malformed-entry-point` | None |
| Overlong/unsafe entry point name (prototype pre-amendment behavior) | Superseded by amendment 1: name safety is display-only, so Q23 loads the entry point and reports the registry outcome (`healthy` or import problem) with name null and text `<invalid-name>`, never `malformed-entry-point` for the name alone | None |
| `json:loads` target (not an `Adapter` subclass) | `invalid-adapter` | None |
| Entry point named `generic` | `built-in-conflict` alongside built-in `healthy` | None |
| Two entry points named `dup` | first `healthy`, later `duplicate-name` | None |
| `--adapter missingfixture` | one `absent` record, exit 1 | None |
| `--adapter /tmp/private/CANARY_9f --json` | fixed `invalid-adapter-name`, exit 2 | None |

Grepping the prototype output and error documents for the canary string, the
private path, the failing module name and the exception class found no match.
Full diagnosis exited 1 when problem rows were present; `--adapter
missingfixture` exited 1 with one `absent` row; an unsafe requested adapter
name exited 2 with the fixed error envelope. The prototype predates amendment
1 and did not exercise `SystemExit`, Python-level stream redirection, guarded
metadata access or unsafe entry point names under the amended rule. The
prototype is disposable and is not the Q23 implementation; Q23 must reproduce
these classifications and the amended rules with committed tests and the exact
design above.

## 6. Test plan for Q23 implementation

All tests must be offline, write only under temporary test directories and
never modify the real interpreter's installed distributions or the repository
tree. Prefer child processes with a fixture directory placed first on
`PYTHONPATH` (plus the repository `src` path or installed test package) so
`importlib.metadata` sees disposable fixture `.dist-info` or wheels without
touching the host environment. Build wheels/packages locally with no network
and no new adapter dependency.

### 6.1 Fixture matrix

Create disposable fixture packages for:

- healthy adapter subclass (`healthyfixture`);
- broken import with a real missing module (`brokenfixture`, status
  `missing-dependency`; also cover the guess limitation where the plugin's own
  module is missing);
- other import-time exception carrying a canary absolute path and secret
  string (`errorfixture`, status `import-failed`, output must contain none of
  the canary, path, module name or exception class);
- import-time `sys.exit()` that prints a canary to Python-level stdout/stderr
  and carries a secret `SystemExit` message, asserting `import-failed`, a
  complete JSON/text envelope, earlier records still reported, no canary or
  exit message in stdout or stderr, stream restoration after the guarded load,
  and that a later entry point is still attempted and reported in full
  diagnosis as section 3.2 describes; include a KeyboardInterrupt propagation
  check proving it is not classified or swallowed and a check that stdout and
  stderr are restored even when that `BaseException` propagates;
- malformed entry point value and empty value (status `malformed-entry-point`,
  no raw value in output), plus positive shape cases accepted by
  `EntryPoint.pattern` (Unicode identifier module and attribute names, dotted
  attribute path, `[extras]` suffix and permitted whitespace) that are loaded
  rather than rejected;
- wrong target class or non-class (`wrongtype`, status `invalid-adapter`);
- entry point named `generic` with a module that would create a marker file if
  loaded (status `built-in-conflict`, marker must not exist);
- duplicate-name pair from two distributions with distinct normalized
  distribution names that declare the same non-built-in adapter name, where
  the second module would create a marker file if loaded (first `healthy`,
  later `duplicate-name`, second marker absent, two rows kept); also a pair
  where the first same-name entry fails or is invalid and a later same-name
  entry is attempted and can be `healthy`, matching registry order/state;
- unsafe-name healthy adapter whose raw entry point name fails the safe-label
  pattern (for example spaces, path/control characters or overlong length) and
  whose module imports cleanly as an `Adapter` subclass: assert default
  `adapters` still lists it as active, diagnosis loads it as `healthy`, JSON
  `name` is null and text prints `<invalid-name>`, its raw name still reserves
  duplicate detection, and a `--adapter` request naming that unsafe raw name is
  refused with fixed `invalid-adapter-name`, exit 2 and no plugin load marker;
- unsafe-name broken adapter whose raw unsafe entry point name raises an
  import error or `SystemExit`: assert diagnosis attempts `ep.load()` (for
  example via a marker file) and reports the import problem with JSON name null
  and `<invalid-name>`, not `malformed-entry-point` merely for the name;
- distribution and version metadata containing canaries and control characters
  (safe null/redacted fields, no canary or path), plus metadata access cases
  where `ep.dist` is None and where reading distribution name or version
  raises: assert null fields, preserved load status, and no uncaught exception
  or traceback;
- import-cycle pair (status `import-failed`, no traceback);
- over-cap group with 257 entries (fixed `too-many-entry-points`, exit 2, no
  plugin markers created), including a scoped `--adapter` query matching one
  entry and one matching none, proving the cap counts all enumerated entry
  points before `--adapter` filtering;
- `--adapter` requests for healthy, broken, built-in, conflicting built-in,
  duplicate, missing fixture and a path-like/overlong name (exit 0/1/2 as in
  section 4.5; no user-input echo leak), including an unsafe `--adapter` value
  without `--diagnose` proving `diagnose-required` wins over
  `invalid-adapter-name`, plus scoped-query assertions that unrelated modules
  are not imported and that fixed text or JSON error envelopes cover every
  exit-2 code including `diagnose-required`.

### 6.2 Behaviour and compatibility assertions

- Default differential: capture `flagmark experiment adapters`,
  `runevidence adapters`, each with and without `--json`, in missing, healthy
  and healthy-plus-broken states on the base and candidate; assert exact
  stdout bytes, stderr bytes, exit code and byte hash equality for every
  default invocation. In particular assert healthy-only and healthy-plus-broken
  remain byte-identical and broken-only remains byte-identical to missing.
- Default path isolation: monkeypatch the diagnostic helper to raise and verify
  ordinary `adapters`, `init`, `validate` and `adapter-tags` still behave
  unchanged; assert ordinary `validate` without schema 0.1/0.2 summary-shaped
  results never calls the diagnostic helper and imports no extra plugin for it.
  Existing summary broken reason tests remain green. For speed, record the
  five-run median for default text and JSON on the base and candidate in the
  same environment and report it; CI should not use a brittle microbenchmark
  threshold, because the stronger guarantee is that the default code path is
  unchanged and never imports the diagnostic module.
- Zero/one/one side-effect boundary: spy adapter class with methods that raise
  if called; diagnose must only import and subclass-check it, never call
  `discover`, `extract`, `claims_summary`, `read_summary` or `_tag_inventory`.
  No writer lock, manifest, backup, SQLite file or experiment file is created
  by diagnose.
- Registry parity: for every fixture where normal discovery returns normally,
  assert the diagnosis `healthy` raw entry point names exactly match the active
  plugin names in default `available_adapters()` after removing the built-in
  `generic`, including unsafe raw names, duplicates, invalid classes and
  failed imports; exclude fixtures where normal discovery raises `SystemExit`
  or a subclass-check exception, because diagnosis classifies those as
  `import-failed` or `invalid-adapter` and may continue to later entries that
  normal discovery would not reach. Assert every pre-load skip corresponds to
  an entry point that normal discovery also does not activate.
- Text/JSON parity: every fixture asserts JSON keys, order, types, status,
  summary arithmetic, exit code and deterministic sorted order; text asserts
  the exact header, `NAME  STATUS  ORIGIN` column header, two-space columns,
  one row per entry point, `Summary: healthy=... problems=... absent=...
  total=...`, fixed `Next steps:` lines and absence of canaries. Both streams
  and exit codes match between JSON and text semantics.
- Legacy/flagmark parity: run both console entry forms (and, where existing
  tests use it, `python -m runevidence`) for all diagnose cases and compare
  stdout, stderr and exit byte-for-byte. `--adapter` without `--diagnose`
  returns the exact fixed `diagnose-required` text line or, with `--json`, the
  fixed JSON error envelope, exit 2 and no diagnostic listing.
- Redaction and bounds: every canary/path fixture asserts no raw exception
  text, `SystemExit` code or message, traceback marker, absolute temporary
  path, user input or control character in stdout or stderr. Tests assert
  suppression for plugin Python-level stdout/stderr writes during `ep.load()`
  only, never interleaved with the envelope, and assert both streams are
  restored after healthy, exception, `SystemExit` and propagated
  `BaseException` loads. The section 3.2 residual limits (outputs after load
  from `atexit` handlers, background threads or object finalizers, tracebacks
  from propagated `KeyboardInterrupt` or custom `BaseException`, direct
  file-descriptor writes and `os._exit()`) are documented limits and are not
  claimed as suppressed. Over-cap and enumeration-error tests assert each fixed
  error code's exact text line and JSON error envelope, exit 2 and no plugin
  import marker; metadata-access-raise fixtures assert null fields and no
  uncaught exception or traceback.
- Platform smoke: run the focused fixture matrix on Linux and Windows CI;
  ensure tests use no POSIX-only symlinks/locks and use path construction
  portable to Windows. On a Windows runner, importable fake adapters named like
  the four POSIX-only adapters remain `healthy` at diagnosis only; existing
  adapter refusal tests still show their documented exit-2 refusal, proving
  diagnosis does not bypass them. Built-in `generic` is healthy on both.
- Documentation contract: update `docs/cli-reference.md` adapters row to name
  `--diagnose` and `--adapter` and their exit/JSON semantics; update
  `docs/adapters.md` with a short "Diagnosing adapter discovery" section
  covering the status table, fixed remediation, trust boundary, no auto-fix,
  the `missing-dependency` best-effort guess, scoped-query import differences,
  the `SystemExit` continuation difference, the load-time-only Python-level
  stdout/stderr redirection and its residual limits (outputs after load,
  propagated `BaseException` tracebacks, direct file-descriptor writes and
  `os._exit()`) and the POSIX-only platform note; update
  `docs/limits-and-platform.md` if it lists read-only/diagnostic commands; add
  or extend docs-contract assertions that the new flags are documented. Q23
  must update the reviewed current `CLI_HASH` pin in
  `tests/test_experimental_cli_parser_contract.py` for its reviewed CLI bytes
  while preserving historical pins, and update any route snapshot only if its
  current expectation changes; no route is added and release workflow
  expectations stay unchanged. No schema, migration, workspace or persisted
  format docs change.

### 6.3 Out of scope

No auto-install, uninstall, dependency resolution, network request, package
index lookup, environment repair or automatic disabling; no subprocess
isolation or sandbox; no raw exception/traceback/verbose detail mode; no
reading experiment files, manifests, artifacts, workspaces or SQLite caches;
no adapter method execution or capability probe; no change to normal
`available_adapters`, `get_adapter`, `summary_claimants`, `init`, `rescan`,
`adapter-tags`, `validate`, `validate-batch`, authoring, schema or workspace;
no new adapter dependency; no new adapter package or entry point group; no
Windows parity claim for the four POSIX-only adapters; no change to default
`adapters` bytes, exit or speed; no route count change.

### 6.4 Failure discipline, gates and skip condition

- Record baseline SHA, exact commands, fixture versions, exits, stdout/stderr
  byte hashes and timing on the base before implementation. Q23 is a separate
  PR after unanimous design acceptance.
- Eligible panel for both the RFC and implementation remains Opus direct
  route, Sol and DeepSeek only, with no Neon, Gemini or hosted fallback
  (including a hosted Opus fallback route). A missing seat is recorded as
  unavailable, never as ACCEPT. At most two bounded redesign attempts follow a
  rejection; then record BLOCKED with evidence rather than looping.
- **SKIP/NOT JUSTIFIED condition:** if the existing public CLI already
  distinguishes a never-installed adapter from an installed-but-unimportable
  adapter without extra inspection, this RFC is NOT JUSTIFIED and Q23 is
  skipped. At the recorded base this condition is false: default text/JSON
  is byte-identical across missing and broken states (section 2.4), stderr is
  empty, exit is always 0, and `init --adapter` gives the same Unknown adapter
  shape for both names. If a future base change makes those messages
  explanatory before Q23, rerun the reproduction and mark SKIP/NOT JUSTIFIED
  with the new proof instead of implementing a redundant surface.

## 7. Open design questions for the panel

1. Is a flag on the existing `adapters` command with optional `--adapter NAME`
   preferred to a new `adapter-diagnosis` subcommand, given that the flag
   preserves the default command bytes and avoids a new route?
2. Should an installed broken entry point or selected absent adapter exit `1`
   or always exit `0` with availability information in the payload? This RFC
   proposes `1` for adapter-registry findings and reserves `2` for inability to
   diagnose.
3. Are the eight status names, the duplicate-name and built-in-conflict
   classifications, and the safe-label/bounds rules acceptable, given that
   duplicates keep one row per entry point?

Resolved in amendment 1:

- The optional `--adapter NAME` query is included in Q23; it is not deferred.
- Q23 has no raw detail mode. Any future detail mode would require its own
  design gate with its own redaction and canary contract.

Resolved in amendment 2:

- `diagnose-required` is checked before requested-name validation, so an
  unsafe `--adapter` value without `--diagnose` reports `diagnose-required`.
- The 256 entry point record cap counts all entry points returned by the group
  enumeration before `--adapter` filtering.
- The Python-level stdout/stderr redirection is restored in a `finally` block
  after each guarded `ep.load()` call.
- An installed plugin with an unsafe raw entry point name cannot be queried
  with `--adapter`: the raw name is refused as `invalid-adapter-name`, while a
  full diagnosis still loads it and reports it with a redacted name.
