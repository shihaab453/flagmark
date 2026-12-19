# Workspace `matrix --json` cell streaming RFC

Status: design proposal, documentation only. Superseding note (2026-12-19):
workspace matrix text-mode streaming is specified by
[`docs/matrix-text-streamed-rfc.md`](matrix-text-streamed-rfc.md); the
text-mode remains-eager statements in sections 1, 4.2, 4.4, 5, 6, 7 and 9 are
amended by that RFC. Workspace latest-row grouping is specified by
[`docs/matrix-latest-streamed-rfc.md`](matrix-latest-streamed-rfc.md); the
private latest-selection implementation and latest peak statements in
sections 4.2, 7 and 8.3 are amended by that RFC while the latest rules and
public cell contract remain as described. Single-manifest legacy matrix JSON streaming is specified by
[`docs/run-matrix-json-streamed-rfc.md`](run-matrix-json-streamed-rfc.md);
the legacy residual pointer in section 9 is amended by that RFC. Public `matrix_data`,
`_matrix_streamed`, `_matrix_envelope`, the JSON route, dense retained rows,
latest/eager residuals and legacy single-manifest matrix below remain as
described. Nothing in this document
changes source, test, schema, adapter, database, release or authority. It is
written against `main` at `05a94b3c5f3cd9eb432e41884adac1c0903cadd6` (`05a94b3c`,
FlagMark `0.2.0a2` plus the merged runs JSON streaming unit and its shared
private writer that this design reuses and generalizes). The streamed
implementation was measured on one Linux host to check byte identity,
ordering, failure behavior and memory terms; every measured figure is labelled
and none is a bound. No public text, schema, schema version, adapter, database,
release or authority change is proposed.

None of the figures in this document is a bound. P7 and the existing budgets,
caps, refusals and the four-family 300 MiB or 2.5x claim are untouched.

## 1. Scope and non-goals

In scope is the workspace `matrix` JSON emitter only:

- `rungraph matrix` through `src/runevidence/rungraph_cli.py::cmd_matrix`,
  including its default JSON output and explicit `--json`;
- `flagmark workspace matrix`, which delegates to the same workspace command
  with its arguments unchanged;
- the optional `--latest` selection and the workspace member declarations.

The design keeps the exact existing output contract while changing how the
JSON document is produced:

1. All N member reads, N parses, the shared `_finalize_rows` pass (including
   the one `_latest_rows` call site) and the sorted metric universe complete
   before the first output byte. Rows stay retained under direction A.
2. The `rungraph-matrix` envelope is written incrementally: header fields
   including the list-valued `metrics` field, then one cell at a time in sorted
   `(member, run)` group order and lexicographic metric order, then the
   `missing`, `non_numeric`, `ambiguous` and `exit_code` trailer fields, and
   exactly one trailing newline. No full `cells` list and no whole-output
   string are built by the CLI route.
3. One private cell generator is shared by `_matrix_envelope` (used by public
   `matrix_data`, private `_matrix_streamed` and text mode) and the new private
   JSON stream. Cell order, key order, state rules, latest step rules and
   counters therefore exist once.
4. The private runs JSON writer in `src/runevidence/run_inventory.py` is
   generalized in place rather than copied. It supports a list-valued header
   field written item by item, a configurable array key, and trailing fields
   after the streamed array, while keeping runs behavior and byte identity
   unchanged.
5. Public `matrix_data`, `_matrix_streamed` and public APIs keep their
   signatures, dictionary returns and behavior. `--text` takes precedence over
   `--json`, including when both flags are passed. Workspace matrix text-mode
   streaming is amended by `docs/matrix-text-streamed-rfc.md`.

Non-goals and explicit scope limits:

- Workspace matrix text mode is amended by `docs/matrix-text-streamed-rfc.md`:
  the CLI text branch streams cell lines from the shared generator without a
  full cells list, line list or joined string. `_matrix_streamed`,
  `_matrix_envelope` and `_format_matrix` keep their dictionary/string
  behavior as the reference and public eager direct-API cost remains a named
  residual.
- Public `matrix_data` and private `_matrix_streamed` still return eager
  dictionaries with a full `cells` list. Direct callers keep the old memory
  behavior and are a named residual.
- The legacy single-manifest matrix in `src/runevidence/run_matrix.py`
  (`metric_matrix`, used by `runevidence matrix` and `flagmark experiment
  matrix`) is a separate residual and out of scope of this workspace route.
- Rows stay retained for the global metric universe and group emission. This
  is record-only for the rows term: the measured implementation shows rows
  dominate the dense value-heavy `--json` route, and no two-pass read, second
  parse, cap, refusal, flag, schema field, adapter, database behavior, public
  type, public API or budget is added to remove them. N reads and N parses stay
  at one pass each.
- Declaration-order read and parse traces stay unchanged for this route:
  unlike the workspace runs JSON stream, members are read and parsed in
  declaration order. Output groups are still emitted in sorted `(member, run)`
  order and metrics in sorted lexicographic order.
- No new cap, refusal, flag, schema field, adapter, database behavior, count
  pre-pass or public output change is added.
- Byte identity applies to completing runs and pre-byte refusals. It does not
  cover failures after emission starts, including a write or flush failure or
  a serializer failure encountered after the first byte.

## 2. Measured problem and labelled evidence

Current behavior at `d36e8979`:

- `src/runevidence/rungraph_cli.py:622` `cmd_matrix` loads the workspace core,
  calls `src/runevidence/workspace_consumers.py:623` `_matrix_streamed`, then
  prints either `_format_matrix(data)` or `_print_json(data)`.
- `_matrix_streamed` calls `src/runevidence/workspace_consumers.py:477`
  `_stream_rows` and `src/runevidence/workspace_consumers.py:444`
  `_finalize_rows`, then `src/runevidence/workspace_consumers.py:577`
  `_matrix_envelope`.
- `_stream_rows` reads and parses one member at a time through
  `src/runevidence/workspace_consumers.py:460` `_streamed_manifests` in
  declaration order, swallowing the same
  `(ManifestLoadError, OSError, ValueError)` tuple, and accumulates every
  row.
- `_matrix_envelope` computes `metrics = sorted({row["name"] for row in rows})`,
  builds a global `grouped[(member, run)][metric]` dictionary, builds the full
  `cells` list with one dictionary for every group and every metric including
  absent combinations, and tallies `missing`, `non_numeric` and `ambiguous`.
- `cmd_matrix` then calls `src/runevidence/rungraph_cli.py:79` `_print_json`,
  which builds one whole-document `json.dumps(data, indent=2,
  sort_keys=False)` string and prints it. The cell list and the whole output
  string are the leading terms when the metric universe is wide; rows are
  retained too.

Historical evidence, with labels:

| Figure | Shape and label | Status |
| --- | --- | --- |
| 1,059.8 MiB at 1,000 distinct metric names | Historical matrix cell-term probe | Record-only historical probe; instrumentation unrecorded; not a bound |
| 596.03 MiB after JSON emission at 750 members | Historical matrix cell-term probe | Record-only historical probe; instrumentation unrecorded; not a bound |
| About 1.05 KiB per value cell and 193 B per missing cell | Historical cell-term estimate from the matrix probes | Record-only estimate; not a constant or a bound |
| 30,440 bytes at heavy-250 | Earlier row-route measurement report, matrix output | One-host recorded output; not a bound |
| 1,290,351 bytes at matrix10-1000 | Earlier row-route measurement report, matrix output | One-host recorded output; not a bound |
| 12,901,881 bytes at matrix100-1000 | Earlier row-route measurement report, matrix output | One-host recorded output; not a bound |

The historical figures are prioritization evidence only. Their instrumentation
and exact fixture construction were not recorded with the figures, so this
document does not treat them as a baseline or reproduce them as bounds. The
fresh measurements in section 8 use post-reset `VmHWM` deltas (peak `VmHWM`
minus the baseline after `/proc/self/clear_refs`) on explicitly constructed
shapes with `latest=False`, and are labelled separately. The sparse fresh
shape lands in the same order of magnitude as the historical 1,059.8 MiB probe,
while the dense fresh shape shows the retained rows term dominating the
streamed route; neither fresh figure is a bound or a claim about the historical
fixture.

## 3. Alternatives

- **A, chosen.** Byte-identical incremental JSON emission for the workspace
  matrix route, with a shared private cell generator and the generalized runs
  JSON writer. The header (including `metrics`), cells, counters and exit code
  are streamed; the full `cells` list and whole output string are removed for
  the JSON CLI route. Rows stay retained, all N reads and N parses finish before
  the first byte, declaration order and public/text APIs are preserved, and
  cells/counters share one implementation. The streamed implementation closes
  byte identity and removes the cell-list and output-string terms; the
  remaining rows term is a named residual.
- **B.** Stream only the JSON serialization of the existing `cells` list. It
  removes the whole output string but keeps the full `cells` list and the
  global grouping dictionary. It is smaller in code touch but leaves the cell
  list term open, and the measured cells stage shows that term is large on the
  wide metric shape (about 192 MiB on the sparse fresh shape). Rejected as the
  chosen direction.
- **C.** Two-pass read per member: one pass for the metric universe and one for
  cells, avoiding row retention. It changes read and parse counts from N/N to
  2N/2N, needs explicit revision of every row counter, trace and failure-count
  pin, and is not needed to close cell/output byte identity. Rejected.
- **D.** Keep the route record-only and document the residual, with no code.
  It preserves all behavior but leaves the cell list and whole output string
  unbounded and unstreamed. Rejected because direction A closes both while
  keeping byte identity and N/N counts.

The matrix cell term remains separate from the queued residuals named in
section 9, including the legacy `run_matrix.py` matrix, `graph --detail
--format json`, per-manifest byte caps, `report --baseline`, rows B to E and
discover coverage gaps. None is folded into this unit.

## 4. Chosen design

### 4.1 Shared private writer generalization

`src/runevidence/run_inventory.py:109` `_write_runs_json_document` is
generalized in place. Its existing callers keep working with defaults:

- `array_key="runs"` remains the default array key; the matrix route passes
  `array_key="cells"`.
- `list_fields=()` is a container of header keys whose value is a list. A
  field named there is written as `[]` when empty, otherwise as item by item
  at four spaces with commas between items and a two-space closing bracket,
  matching nested `json.dumps(..., indent=2)` output for scalar list items.
  The matrix route passes `list_fields=("metrics",)` and writes each metric
  name through the scalar encoder, so escaping and non-ASCII spelling match
  the workspace encoder flags and no whole metrics string is built by the
  writer.
- `trailing=()` is a sequence of `(key, value)` pairs written after the
  streamed array and before `exit_code`, or a zero-argument callable evaluated
  after the array has been consumed. The callable form lets the matrix writer
  read `missing`, `non_numeric` and `ambiguous` after the cell generator has
  updated the counters. Existing runs callers use the default `()` and write
  `exit_code` directly after `runs`.

The writer keeps the existing chunk contract: header scalar fields use the
caller's scalar `encode`, each cell or row is consumed from the caller's
incremental chunk iterator `encode_chunks(item)`, a chunk with no newline is
written as-is, and only chunks containing a newline receive the four-space
continuation indent. Each chunk, chunk iterator and item reference is deleted
before the next item is requested; the writer ends with `,\n  "exit_code":
<value>\n}\n` and calls `stream.flush()` explicitly. The existing runs
behavior and byte identity are unchanged, including empty `"runs": []` and
the one trailing newline.

Matrix encoders are separate workspace functions with the existing
`_print_json` flags:

- `src/runevidence/workspace_consumers.py:683` `_WORKSPACE_MATRIX_ENCODER` is
  `json.JSONEncoder(ensure_ascii=True, allow_nan=True, indent=2,
  sort_keys=False)`;
- `:688` `_encode_workspace_matrix_json(value)` returns `.encode(value)` for
  header and trailer scalars;
- `:693` `_encode_workspace_matrix_json_chunks(value)` returns
  `.iterencode(value)` for one cell.

The runs encoders stay separate (`_WORKSPACE_RUNS_ENCODER` and the
single-manifest encoders are unchanged). A focused test proves the workspace
matrix encoder emits `NaN` and `Infinity` and escapes non-ASCII strings, and a
writer test exercises a list-valued header field, empty and non-empty, plus a
trailing callable against one `json.dumps(..., indent=2)` reference. The
accepted size limits disclosed for the runs writer carry over: a single large
scalar token is still one encoder chunk, and a list-contained large scalar
takes CPython's newline-replace copy; matrix cell values may be structured
values, so the cell chunk path uses the same newline replacement and one-cell
temporary chunk limit. Neither is a bound or a cap.

### 4.2 Shared metric universe and cell generator

Two private helpers exist once in `workspace_consumers.py`:

- `:577` `_matrix_metrics(rows)` returns `sorted({row["name"] for row in
  rows})`, the sorted distinct metric universe across finalized rows.
- `:582` `_matrix_cells(rows, metrics, latest, counts)` is a generator that
  yields one cell dictionary per `(group, metric)` in sorted group order and
  metric order, including a missing cell for every absent combination. It
  sorts the retained row list by `(member, run)` stably, collects only the
  current group's metric lists while emitting that group, deletes the group map
  before the next group and deletes its ordered row references at the end.
  Rows remain retained by the caller; only the per-group map and the ordered
  reference list are transient.

Cell state and counter rules:

- Absent metric in the current group: increment `counts["missing"]` and yield
  `{"member", "run", "metric", "state": "missing"}` with no `value` and no
  `step`.
- More than one row for the same metric in the current group: increment
  `counts["ambiguous"]` and yield `{"member", "run", "metric", "state":
  "ambiguous"}` with no `value` and no `step`.
- Exactly one row: take `value = row["value"]`. The numeric predicate is
  `isinstance(value, (int, float)) and not isinstance(value, bool) and
  math.isfinite(value)`. If not numeric, increment
  `counts["non_numeric"]`. Yield keys in order `member`, `run`, `metric`,
  `state`, `value`, where `state` is `"value"` for numeric and `"non-numeric"`
  otherwise. If `latest` is true and `row.get("step") is not None`, append
  `"step": row["step"]` after `value`; step `0` is included and an unstepped
  row has no `step` key.
- `null`, booleans, strings, structured values (for example a dumped
  histogram or tensor model object), and non-finite floats `NaN`, `Infinity`
  and `-Infinity` are all `non-numeric` cells with a `value` key and a
  `non_numeric` increment. They are not missing or ambiguous.
- `counts` is mutated exactly as cells are yielded. For empty rows, `metrics`
  is `[]`, the generator yields nothing, `cells` is `[]`, and all three
  counters are `0` with exit code `0`.
- Only groups represented by result rows exist. A run with no results creates
  no group and no cells.

`_matrix_envelope` (`:656`) computes `metrics = _matrix_metrics(rows)`,
initializes `counts`, consumes `list(_matrix_cells(rows, metrics, latest,
counts))` and returns the dictionary envelope with the same key order and
counters. Public `matrix_data` (`:673`) and `_matrix_streamed` (`:678`) keep
their existing signatures and return that dictionary. Public direct API
behavior and its eager cell list cost remain; workspace text CLI streaming is
specified by `docs/matrix-text-streamed-rfc.md`.

Latest selection rules are unchanged. `_latest_rows` (`:395`) is called only
from `_finalize_rows` (`:444`), which is applied once to the full row list
before metric collection and grouping. `_latest_rows` groups by `(member,
run, base name)` where `split_step_name` reads `<name> @ <step>`; the highest
step wins, ties at the highest step keep every tied row so the matrix reports
`ambiguous`, unstepped rows fall back only when the group has no stepped row,
step `0` is kept, and the `step` key is attached to latest rows only when the
row had a step. `_matrix_cells` has no `_latest_rows` call. The private
in-place latest-row grouping implementation is specified by
[`docs/matrix-latest-streamed-rfc.md`](matrix-latest-streamed-rfc.md).

### 4.3 Prepared reads, declaration order and no second pass

`src/runevidence/workspace_consumers.py:698` `_matrix_json_stream(root,
members, *, latest=False, out=None) -> int` is used only by `cmd_matrix` for
the JSON branch:

1. Resolve `stream = sys.stdout if out is None else out` at call time.
2. Read and parse all N members through `_finalize_rows(_stream_rows(root,
   members), latest)`, preserving declaration-order reads through
   `_streamed_manifests` and the same swallow tuple and failure-specific read
   and parse counts. The shared `_finalize_rows` seam calls `_latest_rows` at
   most once when requested.
3. Compute `metrics = _matrix_metrics(rows)` from the finalized rows and
   initialize the counter dictionary before the writer is called.
4. Call `_write_runs_json_document` with header `format`, `version`, `metrics`,
   `latest`; `rows=_matrix_cells(rows, metrics, latest, counts)` as the
   streamed cells; `array_key="cells"`; `list_fields=("metrics",)`;
   `trailing` returning `missing`, `non_numeric`, `ambiguous` from `counts`;
   `exit_code=0`; and the workspace matrix scalar and chunk encoders.
5. The writer emits the header and cells one cell at a time, writes the
   trailer and exit code, and flushes explicitly. The route returns `0`.

Because steps 2 and 3 complete before `_write_runs_json_document` is called,
all N reads and parses, `_finalize_rows` and the sorted metric universe are
finished before the first output byte. There is no second read pass and no
second parse. The first output write happens only after those terms are
complete. The cell generator's sorted row reference list and current group map
start after the header write because generator iteration is lazy; a group map
or sorted reference allocation failure in that phase is a post-first-byte
resource failure, not a pre-byte refusal, and is outside the byte-identity
scope.

Snapshot behavior: all member reads happen before any output byte is written,
so the stdout reader's speed does not delay or interleave the reads. Reads are
still at read time and this design adds no cross-member snapshot guarantee. A
file changed before its read can still be observed at that read, which is the
existing local-racer behavior.

### 4.4 CLI route and text precedence

`src/runevidence/rungraph_cli.py:624` `cmd_matrix` keeps the workspace load
and error envelope for pre-output workspace errors:

- `root, path, document, members = _load_workspace_core(Path(args.root))` in
  the existing `try/except WorkspaceError`, returning `_error("matrix",
  "workspace", str(exc))` with exit code 2 on failure.
- If `args.text` is set, the branch specified by
  `docs/matrix-text-streamed-rfc.md` calls private `_matrix_text_stream(root,
  members, latest=args.latest)` with the same defensive post-byte
  `WorkspaceError` guard, streams the exact text lines from the shared
  `_matrix_cells` generator and returns `EXIT_OK`; `--text` still wins even
  when `--json` is also passed.
- Otherwise call `_matrix_json_stream(root, members, latest=args.latest)`
  inside `try/except WorkspaceError` and re-raise as `RuntimeError("matrix
  stream failed after output began")` from the error. `WorkspaceError`
  subclasses `ValueError`; member read and parse failures are swallowed inside
  `_streamed_manifests` before or within the stream, and the workspace load is
  outside `_matrix_json_stream` in `cmd_matrix`, so no `WorkspaceError` is
  expected to escape after the first byte today. The guard is defensive for
  post-byte errors and future pre-byte error sources: it ensures such an
  exception cannot reach `_main`'s `except WorkspaceError` handler at
  `src/runevidence/rungraph_cli.py:1108` and cause an appended
  `rungraph-error` envelope after partial output. The route returns the
  stream's `0` exit code.
- `_print_json` and `matrix_data` are not called by `cmd_matrix` on the JSON
  branch. `flagmark workspace matrix` remains a thin dispatcher and needs no
  change.

The public `matrix_data`, private `_matrix_streamed`, `_matrix_envelope` and
`_format_matrix` keep their signatures and behavior; `matrix_data`,
`_matrix_streamed` and `_matrix_envelope` keep dictionary returns and
`_format_matrix` returns its text. The JSON branch uses the new private stream
for both default output and explicit `--json`.

### 4.5 Envelope and byte contract

The workspace matrix envelope key order is fixed as:

`format`, `version`, `metrics`, `latest`, `cells`, `missing`, `non_numeric`,
`ambiguous`, `exit_code`.

Values are `"rungraph-matrix"`, `"0.1"`, the sorted metric-name list, the
`latest` boolean, the cell array, three integer counters, and `0`. The cell key
order is fixed as:

`member`, `run`, `metric`, `state`, then `value` for a single-row cell (both
`"value"` and `"non-numeric"` states), then `step` only when `latest` is true
and the feed row's step is not `None`. Missing and ambiguous cells omit
`value` and `step`.

Output formatting matches one whole-document `json.dumps(matrix_data(...),
indent=2, sort_keys=False)` plus the print newline:

- two-space indentation, `","` item separators with a newline and the required
  indentation, and the `": "` key separator as emitted by the encoder with
  `indent=2` (not `", "` after array items), and a single trailing newline;
- empty `metrics` spells `"metrics": []`; non-empty metrics spell a
  multiline array with each metric on a four-space indented line, comma
  separated, closing bracket at two spaces;
- empty `cells` spells `"cells": []`; non-empty cells spell a multiline array
  of cell objects written through the chunk iterator with the four-space
  continuation indent;
- `ensure_ascii=True` escapes non-ASCII characters and control characters,
  `allow_nan=True` spells `NaN`, `Infinity` and `-Infinity`, and numeric
  spelling, booleans and `null` come from the same encoder defaults as
  `_print_json`;
- exactly one trailing newline ends the document.

All writes are text `str` writes to the text stdout layer resolved at call
time. No code writes to `sys.stdout.buffer`, calls `os.write`, inserts manual
CRLF or uses `os.linesep`. The Windows CI job and the simulated
`sys.stdout.reconfigure(newline="\r\n")` tests exercise the platform text
layer; tests derive expected CRLF bytes from the platform newline rather than
assuming LF bytes.

Serialization timing: the header up through `latest` is written before the
first cell is encoded, and cells are encoded one at a time. A non-serializable
value in a cell is therefore a post-first-byte failure under section 4.6,
while pre-byte workspace and document failures keep their existing error
envelope. The `metrics` list itself is retained in memory and written item by
item; one cell chunk is the writer's accepted temporary limit and is not a
bound. No whole-document `json.dumps` string and no full `cells` list are built
by the CLI stream.

### 4.6 Failure, flush and broken-pipe contract

- The shared writer calls `stream.flush()` explicitly before returning, so a
  write or buffered flush failure is surfaced inside the route.
- After the first byte, an unhandled failure leaves partial JSON on stdout,
  writes the traceback to stderr, appends no `rungraph-error` envelope and
  exits nonzero. No universal exit code is assumed across platforms or
  versions.
- `cmd_matrix` converts a post-byte `WorkspaceError` to `RuntimeError` so the
  `_main` `except WorkspaceError` handler at
  `src/runevidence/rungraph_cli.py:1108` (`_main` at `:1103`) cannot append an
  error envelope. As section 4.4 states, no `WorkspaceError` is expected to
  escape after the first byte today; this is a defensive guard for post-byte
  errors and future sources. Pre-byte workspace load errors keep the existing
  `_error` envelope and exit code 2.
- `BrokenPipeError` propagates from the private writer through
  `_matrix_json_stream` to `cmd_matrix` and `main`; the existing
  `_broken_pipe()` handler at `rungraph_cli.py:1077` runs for the CLI entry
  point and returns its handled exit while closing stdout. Direct callers of
  `_matrix_json_stream` see `BrokenPipeError` for write and flush failures.
- POSIX capped-stdout write failures and buffered final-flush failures keep
  partial stdout, print a traceback with `OSError`/`File too large`, append no
  envelope and exit nonzero. Unlike the injected uncaught-error tests, the
  capped tests assert only a nonzero exit; CPython 3.12 POSIX may observe exit
  `120` because of the interpreter shutdown retry, and older CPython or other
  platforms are not promised a single code.
- Real closed-pipe SIGPIPE behavior on POSIX and Windows broken-pipe/exit-code
  parity remain named residuals; injected `BrokenPipeError` unit tests cover
  the private writer and route contract.

### 4.7 Structural pins, release and read-count tests

Existing pins in `tests/test_row_route_streamed_load.py` are updated on
purpose rather than loosened:

- `test_one_latest_rows_call_site_is_the_row_seam` includes the new matrix
  helpers and streams; `_latest_rows` has one call site in `_finalize_rows`
  and none in `_matrix_metrics`, `_matrix_cells`, `_matrix_envelope`,
  `_matrix_json_stream`, `_matrix_streamed` or the public routes.
- `test_every_streamed_route_shares_the_row_builder_and_seam` pins
  `_stream_rows` and `_finalize_rows` exactly once in `_compare_streamed`,
  `_matrix_streamed`, `_matrix_json_stream`, `_stats_streamed` and
  `_leaderboard_streamed`.
- `test_matrix_cell_emission_has_one_generator_and_no_full_document_writer`
  pins one `_matrix_cells` and one `_matrix_metrics` call in both
  `_matrix_envelope` and `_matrix_json_stream`, one `_stream_rows`, one
  `_finalize_rows` and one `_write_runs_json_document` call in
  `_matrix_json_stream`, and no `_matrix_envelope`, `matrix_data`, `dumps`,
  `_print_json`, list comprehension, `list(...)` cells construction, `cells`
  assignment or yield in the JSON stream.
- `test_runs_json_writer_releases_chunks_rows_and_flushes` keeps the chunk,
  chunks and row deletion and explicit flush pins, and adds no `dumps` call
  and no list comprehension in the generalized writer.
- `test_cmd_matrix_calls_both_private_matrix_paths` pins one
  `_load_workspace_core` call, one `_matrix_streamed` call, one
  `_matrix_json_stream` call, one `_format_matrix` call, and no `matrix_data`,
  `_print_json`, direct `load_workspace`, `read_member_manifest`,
  `parse_manifest_source` or `_streamed_manifests` in `cmd_matrix`.
- `test_streamed_routes_release_before_the_next_parse` still covers the
  matrix default route now through `_matrix_json_stream` and proves no
  earlier `Manifest` model is live at the next parse entry with GC disabled.
  `test_runs_json_releases_member_payloads_before_the_next_parse` and its
  negative control remain unchanged for the runs route.
- The new `tests/test_matrix_cell_streamed.py` trace tests pin declaration
  order, N reads and N parses before the first write, failure-specific counts
  for invalid, over-cap and missing members, and no second pass. The route
  scenarios in `test_row_route_streamed_load.py` keep matrix-json,
  matrix-latest, matrix-text and matrix-latest-text with the same N/N read and
  parse counts.

`tests/test_scale_memory.py:1333` `test_row_route_matrix_record_only` remains
record-only and is still collected under the row-route scale marker; no memory
threshold is asserted there. No public budget, count page or qualification
count is changed by this proposal.

## 5. Current anchors

Anchors on the pre-PR-#321 base `main` at `d36e8979` (the comparison base):

| Anchor | Current line at `d36e8979` |
| --- | --- |
| `src/runevidence/workspace_consumers.py:395` `_latest_rows` | latest-step selection helper |
| `src/runevidence/workspace_consumers.py:444` `_finalize_rows` | one `_latest_rows` call site |
| `src/runevidence/workspace_consumers.py:460` `_streamed_manifests` | declaration-order read and parse loop |
| `src/runevidence/workspace_consumers.py:477` `_stream_rows` | retained row collection |
| `src/runevidence/workspace_consumers.py:577` `_matrix_envelope` | eager metric universe, grouped map and cells list |
| `src/runevidence/workspace_consumers.py:618` `matrix_data` | public eager route |
| `src/runevidence/workspace_consumers.py:623` `_matrix_streamed` | test reference and direct eager route; workspace text CLI streams via `docs/matrix-text-streamed-rfc.md` |
| `src/runevidence/rungraph_cli.py:79` `_print_json` | whole-document encoder for other routes |
| `src/runevidence/rungraph_cli.py:554` `_format_matrix` | reference text formatter (note: in `rungraph_cli.py`); workspace text CLI uses the streaming text RFC with shared line helpers |
| `src/runevidence/rungraph_cli.py:622` `cmd_matrix` | workspace matrix route |
| `src/runevidence/rungraph_cli.py:1049` `_broken_pipe` | broken-pipe handler |
| `src/runevidence/rungraph_cli.py:1075` `_main` | catches `WorkspaceError` and appends an envelope |
| `src/runevidence/run_matrix.py:37` `metric_matrix` | legacy single-manifest matrix, out of scope |
| `tests/test_row_route_streamed_load.py:619` | matrix scenario rows |
| `tests/test_row_route_streamed_load.py:1042` | row seam pin start (`_matrix_streamed` at `:1051`) |
| `tests/test_row_route_streamed_load.py:1137` | `cmd_matrix` private stream pin |
| `tests/test_scale_memory.py:1333` | record-only matrix row |

Anchors on merged `main` at `05a94b3c` with this implementation applied (the
line numbers below are the implementation tree on that base):

- `src/runevidence/run_inventory.py:109` `_write_runs_json_document` with
  `array_key`, `list_fields`, `trailing`;
- `src/runevidence/workspace_consumers.py:395` `_latest_rows`;
- `src/runevidence/workspace_consumers.py:444` `_finalize_rows`;
- `src/runevidence/workspace_consumers.py:460` `_streamed_manifests`;
- `src/runevidence/workspace_consumers.py:477` `_stream_rows`;
- `src/runevidence/workspace_consumers.py:577` `_matrix_metrics`;
- `src/runevidence/workspace_consumers.py:582` `_matrix_cells`;
- `src/runevidence/workspace_consumers.py:656` `_matrix_envelope`;
- `src/runevidence/workspace_consumers.py:673` `matrix_data`;
- `src/runevidence/workspace_consumers.py:678` `_matrix_streamed`;
- `src/runevidence/workspace_consumers.py:683`
  `_WORKSPACE_MATRIX_ENCODER`;
- `src/runevidence/workspace_consumers.py:688`
  `_encode_workspace_matrix_json`;
- `src/runevidence/workspace_consumers.py:693`
  `_encode_workspace_matrix_json_chunks`;
- `src/runevidence/workspace_consumers.py:698` `_matrix_json_stream`;
- `src/runevidence/rungraph_cli.py:81` `_print_json`;
- `src/runevidence/rungraph_cli.py:556` `_format_matrix`;
- `src/runevidence/rungraph_cli.py:624` `cmd_matrix`;
- `src/runevidence/rungraph_cli.py:1077` `_broken_pipe`;
- `src/runevidence/rungraph_cli.py:1103` `_main` with the
  `except WorkspaceError` handler at `:1108`;
- `tests/test_row_route_streamed_load.py:656` matrix scenario rows;
- `tests/test_row_route_streamed_load.py:1117` row seam pin start
  (`_matrix_streamed` in the tuple at `:1126`);
- `tests/test_row_route_streamed_load.py:1166` shared cell generator and
  no-full-document pin;
- `tests/test_row_route_streamed_load.py:1371` `cmd_matrix` two private
  matrix paths pin;
- `tests/test_row_route_streamed_load.py` writer chunk release and flush pin
  (`_write_runs_json_document` checks in `test_runs_json_writer_releases_chunks_rows_and_flushes`);
- `tests/test_scale_memory.py:1333` record-only matrix row;
- `tests/test_runs_metadata_streamed.py` existing runs stream tests,
  unchanged;
- `tests/test_matrix_cell_streamed.py` new focused module.

## 6. Implementation files and tests

Changed or added by this implementation:

- `src/runevidence/run_inventory.py`: generalized private
  `_write_runs_json_document` with `array_key`, `list_fields` and `trailing`;
  existing public functions and runs defaults unchanged.
- `src/runevidence/workspace_consumers.py`: private `_matrix_metrics`,
  `_matrix_cells`, workspace matrix encoders and `_matrix_json_stream`;
  `_matrix_envelope` refactored to consume the shared generator; existing
  `matrix_data` and `_matrix_streamed` signatures and dictionary returns
  unchanged; `_matrix_cells` docstring states the single-row non-numeric
  value classes accurately.
- `src/runevidence/rungraph_cli.py`: imports and calls `_matrix_json_stream`
  in the non-text branch of `cmd_matrix` with the defensive post-byte
  `WorkspaceError` guard; the text branch is now specified by
  `docs/matrix-text-streamed-rfc.md`.
- `tests/test_row_route_streamed_load.py`: updated row-seam, route, shared
  generator/writer and command pins as described in section 4.7.
- `tests/test_matrix_cell_streamed.py`: new focused module covering raw byte
  parity, text precedence, empty/counter/cell semantics, latest ties, mixed
  steps and latest non-numeric stepped cells, Windows CRLF simulation,
  encoder/writer list and trailer behavior, public API shape, declaration-order
  and literal cell-order traces, pre-write finalization and metric collection,
  failure-specific trace counts, mid-cell and workspace-error failure, durable
  cell encoder failure during encoding, capped stdout write and flush failures,
  broken pipe and an optional base-source differential arm selected by
  `RUNEVIDENCE_MATRIX_DIFF_BASE`.
- `docs/matrix-cell-output-rfc.md`: this design document.

## 7. Required tests and invariants

1. Raw subprocess stdout bytes, stderr bytes and exit codes equal `d36e8979`
   and the whole-document public `matrix_data` reference for all raw cases:
   plain default and `--json`, `--latest` default and `--json`, highest-step
   tie ambiguity, mixed step/step-zero/unstepped latest and plain, null,
   boolean, non-finite `NaN`/`Infinity`/`-Infinity`, string and structured
   values, empty workspace, non-ASCII and escaped names, invalid, over-cap and
   missing members, reordered member declarations, FlagMark workspace matrix
   default and `--json`, and text/`--text` precedence including both flags.
   The simulated CRLF stdout test covers the text stdout layer on Linux, and
   native Windows CI covers the same contract on Windows.
2. All N reads and parses occur through `_stream_rows` and `_finalize_rows`
   exactly once before the first output byte, in declaration order, with the
   same swallow tuple and failure-specific counts: N reads with N parses for
   invalid members (the parse attempt is counted before failure), N reads with
   N-1 parses for over-cap members, zero reads and a workspace error envelope
   for a missing manifest, and no second pass. `_finalize_rows` and
   `_matrix_metrics` finish before the first write, and the metric universe is
   computed from the finalized rows before output begins. Cell groups emit in
   sorted `(member, run)` order with sorted metrics and stable literal order
   independent of the shared generator, including interleaved runs within one
   member and non-adjacent duplicate rows.
3. Envelope key order is `format`, `version`, `metrics`, `latest`, `cells`,
   `missing`, `non_numeric`, `ambiguous`, `exit_code`; cell key order is
   `member`, `run`, `metric`, `state`, then `value` and optional `step`.
   Indentation, separators, escaping, numeric spelling, `null`, booleans,
   `NaN`, `Infinity`, `-Infinity`, empty `[]` arrays and one trailing newline
   match the whole-document reference. Workspace matrix flags are
   `ensure_ascii=True`, `allow_nan=True`, `indent=2`, `sort_keys=False`.
4. `--latest` keeps the existing `_latest_rows` semantics: highest step wins
   per `(member, run, base name)`, highest-step ties are all kept and reported
   as ambiguous cells with no value or step, unstepped rows survive only when
   the group has no stepped row, step `0` is emitted, and `step` appears only
   for latest single-row cells whose feed row has a step, including non-numeric
   values where `value` precedes `step`. Single-row null,
   bool, string, structured and non-finite values are `non-numeric` cells with
   a `value` key and exact `non_numeric` increments; absent metrics increment
   `missing`; multiple entries in a group increment `ambiguous`; counters are
   exact; only groups represented by result rows acquire cells; empty input
   has `metrics: []`, `cells: []`, zero counters and exit code 0.
5. Public `matrix_data`, private `_matrix_streamed` and `_matrix_envelope`
   keep their signatures, behavior and dictionary returns; `_format_matrix`
   keeps its signature, text behavior and `str` return.
   `--text` precedence and public API behavior are unchanged; text streaming
   is specified by `docs/matrix-text-streamed-rfc.md`; direct API and legacy
   `run_matrix.py` cell costs remain stated residuals. The default JSON and
   explicit `--json` routes call the private stream.
6. After the first byte, write, flush, mid-cell or cell-encoder failures keep
   partial JSON stdout, print a stderr traceback, append no error envelope and
   exit nonzero; a post-byte `WorkspaceError` becomes `RuntimeError` so `_main`
   cannot append an envelope (a defensive guard, since no `WorkspaceError`
   escapes before output today); the writer flushes explicitly and propagates
   `BrokenPipeError`; no universal exit code is assumed across platforms or
   versions. Real closed-pipe SIGPIPE and Windows broken-pipe exit-code parity
   remain named residuals.
7. Structural pins are updated intentionally: both `cmd_matrix` branches,
   `_stream_rows` and `_finalize_rows` exactly once, one `_latest_rows` call
   site, one shared cell generator, no full cells list or whole-document
   writer in the JSON stream, writer chunk deletion and flush, declaration
   order read trace, literal cell order, pre-write finalization and metrics,
   N/N counts and model release checks.
8. Fresh-child post-reset `VmHWM` delta probes measure rows, grouping, cells,
   output string and CLI terms on sparse missing-heavy and dense value-heavy
   shapes with `latest=False`. Rows stay retained and are reported honestly,
   including that rows dominate the dense streamed route. No test or probe
   asserts a memory bound; latest-specific peak memory was measured on a
   prototype and is recorded in `docs/matrix-latest-streamed-rfc.md`, and wall
   time is a one-run residual.
9. The shared writer keeps runs behavior byte-identical, including the empty
   `"runs": []` form and encoder flags; the list-field and trailing additions
   have focused tests and do not alter runs callers.
10. Qualification counts and public count pages are not changed by this
    proposal.

## 8. Implementation measurements and evidence

### 8.1 Tests run for the implementation

- New module `tests/test_matrix_cell_streamed.py`: 43 passed and 15 skipped
  when `RUNEVIDENCE_MATRIX_DIFF_BASE` was unset; 58 passed with the base tree
  `d36e8979` supplied through that variable. The 15 base cases compare
  implementation bytes against base bytes for every raw case.
- `tests/test_row_route_streamed_load.py`: 27 passed and 46 skipped when the
  row-route base variable was unset; 73 passed with a `194ebf4` base checkout
  (`194ebf470ef9d3a1489338d6f57b1f3581746661`) supplying
  `RUNEVIDENCE_DIFF_BASE_DB`, proving existing row routes and the new matrix
  JSON route match the pinned base with ordered traces and N/N counts.
- Focused combined run on `tests/test_rungraph_cli.py`,
  `tests/test_workspace_latest.py`, `tests/test_runs_metadata_streamed.py`,
  `tests/test_row_route_streamed_load.py` and
  `tests/test_matrix_cell_streamed.py`: 140 passed and 61 skipped with base
  variables unset. The runs metadata module's 44 existing tests are unchanged
  and pass; the focused test run is not the full suite.
- `tests/test_scale_memory.py` under `-m scale --collect-only -k "matrix or
  row_route"` collected 19 row-route nodes including
  `test_row_route_matrix_record_only`. Running that node with
  `RUNEVIDENCE_SCALE_ROW_ROUTE=1` passed in 2.07 s on the implementation.
- Raw differential proof: 23 cases compared the implementation, base
  `d36e8979` and the public whole-document reference; all 23 matched raw stdout
  bytes, stderr and exit codes, and the implementation and base children
  imported `runevidence` from their distinct requested source trees. The public
  text checker passed with no findings on the RFC and changed source/test
  files.
- The full suite and native Windows CI are not part of these recorded
  figures.

### 8.2 Raw byte identity against base `d36e8979` and reference

Every case ran fresh subprocesses for the implementation, base and reference
at the same absolute fixture path and compared raw stdout bytes, stderr bytes
and exit codes. Source roots were recorded and verified for the implementation
and base children; the implementation child imported from the implementation
`src` tree and the base child from the `d36e8979` `src` tree. Output bytes are
identical in all cases:

| Case | Output bytes | Exit |
| --- | ---: | ---: |
| plain default | 712 | 0 |
| plain `--json` | 712 | 0 |
| latest default | 711 | 0 |
| latest `--json` | 711 | 0 |
| latest ties | 413 | 0 |
| mixed steps plain | 2,275 | 0 |
| mixed steps latest | 1,255 | 0 |
| mixed values | 3,434 | 0 |
| empty default | 177 | 0 |
| empty latest | 176 | 0 |
| non-ASCII names | 665 | 0 |
| reordered declarations | 953 | 0 |
| failing invalid member | 449 | 0 |
| failing over-cap member | 449 | 0 |
| failing missing manifest | 214 | 2 |
| FlagMark workspace default | 712 | 0 |
| FlagMark workspace `--json` | 712 | 0 |
| FlagMark workspace latest | 711 | 0 |
| FlagMark workspace mixed values | 3,434 | 0 |
| FlagMark workspace reordered | 953 | 0 |
| text | 602 | 0 |
| text and `--json` | 602 | 0 |
| text latest | 319 | 0 |

The contract is byte identity, not the specific byte counts, which are the
recorded outputs of these fixtures. The missing-manifest case is the existing
pre-output `rungraph-error` workspace envelope with exit 2; the invalid and
over-cap members are swallowed and the valid members still emit cells.

### 8.3 Fresh-child post-reset `VmHWM` delta probe against base `d36e8979`

Apparatus: one fresh child per row, parent builds both fixtures before any
child, one operation per child, Linux `VmHWM` read after resetting the peak
through `/proc/self/clear_refs`, no `RLIMIT_AS` address-space limit and no
memory threshold. The baseline is the `VmHWM` read immediately after the reset,
and every memory figure is a post-reset `VmHWM` delta in MiB
(`(peak VmHWM - baseline) / 1024`), not an absolute RSS reading. All recorded
probes use `latest=False`; latest-specific peak memory was measured on a
prototype and recorded in `docs/matrix-latest-streamed-rfc.md`. The
child records the imported package file and verifies it is under the requested
source root; the base child imports the `d36e8979` tree and the implementation
child imports the implementation tree. Every fixture uses one read and one parse
per member with zero `load_manifest` calls; all rows exited 0. Each number is
one record-only run on one Linux host (CPython 3.12.3) and is not a bound.

Shapes:

- `sparse-1000x1000`: 1,000 members, each with one run and one result with a
  distinct metric name (`metric-0000` to `metric-0999`). Groups = 1,000,
  metrics = 1,000, cells = 1,000,000 with 999,000 missing, 1,000 value cells.
- `dense-250x250`: 250 members, each with one run and 250 results carrying all
  250 metric names. Groups = 250, metrics = 250, rows = 62,500 and cells =
  62,500 value cells.

Stage modes: `rows` reads and finalizes rows and builds the sorted metric
universe; `grouped` additionally builds the global `(member, run)` grouping
map; `cells` calls `_matrix_streamed` and keeps its returned envelope with the
full cells list; `output` calls `_matrix_streamed` and also builds the
whole-document `json.dumps(envelope, indent=2)` string (the old emitter
component for both sources); `cli` runs the actual `matrix --json` route.

| Shape | Source | `rows` delta MiB | `grouped` delta MiB | `cells` delta MiB | `output` delta MiB | `cli` delta MiB | Output bytes | CLI seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sparse-1000x1000 | base `d36e8979` | 3.125 | 3.125 | 195.910 | 1,056.961 | 1,056.973 | 117,039,076 | 5.57 |
| sparse-1000x1000 | implementation | 3.141 | 3.137 | 195.531 | 1,056.551 | 3.770 | 117,039,076 | 6.47 |
| dense-250x250 | base `d36e8979` | 29.566 | 36.465 | 48.445 | 78.262 | 78.387 | 8,437,131 | 0.51 |
| dense-250x250 | implementation | 29.523 | 36.492 | 41.688 | 77.277 | 34.000 | 8,437,131 | 0.97 |

Output SHA-256 values were identical between base and implementation for each
shape: sparse `ff4c1fbf5c644f36777652ff60ec11f66dd7885079df5c4a940aa3c093a25087`
and dense `93fa00db425537a0287aa2003d323e088e39f41e1918847465192004cadf8723`.
CLI read/parse counts were 1,000/1,000 on sparse and 250/250 on dense for both
sources, with `load_manifest` 0 and exit code 0.

Stage differences as record-only estimates:

- Sparse: the retained rows plus metric universe term is about 3.1 MiB; the
  grouping map is negligible at one result per group; the eager cells list
  adds about 192.4 MiB on the implementation stage and the whole output string
  stage adds about 861.0 MiB on top of the cells stage (output bytes are
  117,039,076, so the whole-document serialize path is several times its
  output bytes). The base CLI is 1,056.973 MiB; the implementation CLI is 3.770
  MiB, leaving a 0.629 MiB streaming transient over its 3.141 MiB rows term.
  The implementation still runs every one of the 1,000,000 cells but writes
  them one at a time; its CLI wall time is 6.47 s against the base 5.57 s.
- Dense: the retained rows term is about 29.5 MiB; the global grouping map
  adds about 7.0 MiB (`grouped` minus `rows`); the eager cells list adds about
  12.2 MiB on the implementation cells stage (`cells` minus `rows`); the
  whole-output string stage adds about 35.6 MiB (`output` minus `cells`); and
  the base CLI is 78.387 MiB against the implementation 34.000 MiB, a 44.4 MiB
  reduction. Rows are already 29.523 MiB of the implementation's 34.000 MiB
  CLI delta (about 87%), so the retained rows term dominates this shape. The
  implementation CLI wall time is 0.97 s against the base 0.51 s.
- The fresh sparse base CLI (1,056.973 MiB) is near the historical 1,059.8 MiB
  probe at 1,000 metric names, but it is a freshly constructed 1,000 by 1,000
  shape with recorded post-reset `VmHWM` delta instrumentation, not a
  reproduction of the historical fixture. The historical 596.03 MiB at 750
  members and the 1.05 KiB / 193 B cell figures remain labelled record-only
  historical probes with unrecorded instrumentation.

No figure above is a bound, median, guarantee or claim about other shapes.
The dense implementation result confirms rows dominate and that direction A
does not remove rows; this RFC reports that residual and does not widen into a
two-pass read or row-release design.

## 9. Queued residuals

- Workspace matrix text mode is amended by `docs/matrix-text-streamed-rfc.md`
  to stream cell lines without a full cells list, line list or joined string;
  its dense retained rows residual remains. Public direct APIs (`matrix_data`,
  `_matrix_streamed`) remain eager and retain the full `cells` list;
  `_matrix_envelope` consumes `_matrix_cells`, which sorts retained rows into
  a row reference list and builds one current-group map at a time rather than a
  global grouping map. Left unchanged and recorded as residual.
- Retained rows and metric universe in the workspace matrix JSON route: all N
  rows stay in memory for the global metric universe and one-pass reads. The
  dense fresh shape shows rows as about 87% of the implementation CLI delta
  (29.523 of 34.000 MiB post-reset `VmHWM` delta). A row-release or two-pass
  design is not included here.
- Streamed emission wall time: on the one-run `latest=False` probes the
  streamed CLI route is slower than base on both shapes (sparse 5.57 -> 6.47 s
  and dense 0.51 -> 0.97 s) while writing identical bytes. These are one-run
  records on one host with no bound.
- Legacy single-manifest `runevidence matrix` and `flagmark experiment matrix`
  through `src/runevidence/run_matrix.py::metric_matrix`: out of scope and a
  separate residual with its own envelope and cell contract. Its JSON route
  is specified by [`docs/run-matrix-json-streamed-rfc.md`](run-matrix-json-streamed-rfc.md);
  legacy text remains unchanged.
- Output bytes and cell count are unbounded by this unit; no output cap or
  refusal is added. A single large scalar token and the writer's list-contained
  newline-replace chunk copy remain accepted size limits.
- Real closed-pipe SIGPIPE behavior on POSIX for this route and Windows
  broken-pipe/exit-code parity remain named residuals; only injected
  `BrokenPipeError` unit coverage is present.
- Other queued residuals remain separate: `graph --detail --format json`
  output/object cap and object-dense regime, per-manifest byte cap before
  parse, `report --baseline`, rows B to E, discover coverage gaps, and the
  existing row-route residuals.
- Public qualification counts and docs count pages are not changed by this
  proposal.

## 10. No bound and budget statement

No figure in this RFC is a bound. The historical 1,059.8 MiB and 596.03 MiB
matrix probes, the 1.05 KiB value cell and 193 B missing cell estimates, the
30,440 / 1,290,351 / 12,901,881 byte matrix outputs, and the fresh post-reset
`VmHWM` delta probe numbers and one-run wall times for sparse and dense shapes
are historical records, probes or one-run measurements on one host and one
shape. The delivered 300 MiB and
2.5x four-family claim in `docs/scale-measurement.md`, P7 budgets, caps and
refusal texts are unchanged and are not extended to this route. No memory
bound, cap or performance guarantee is added.
