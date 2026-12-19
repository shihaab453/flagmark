# Workspace matrix text-mode streaming RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at `2fbf7f87f56f89584986eb1ac19bb6484d0bfc80`
(FlagMark `0.2.0a2` plus report-baseline target compact state). This RFC
specifies the workspace matrix text-mode CLI streaming step selected as scope
A in `progress/SINGLE-MATRIX-SCOPE-DIRECTION-2026-12-19.md`; its measured
baseline and prototype figures are one-host observations, not bounds. No
public limit, flag, error, exit, schema, API, budget, P7 or 300 MiB / 2.5x
claim extension is proposed. Security classification: non-security memory and
output path only; loaders, read limits, permissions, path handling and member
failure order are untouched.

## 1. Summary and scope

In scope is the workspace `rungraph matrix` text branch, including
`flagmark workspace matrix` which delegates to it, through
`src/runevidence/rungraph_cli.py::cmd_matrix` when `--text` is set (alone or
with `--json`; `--text` keeps precedence).

The current text route calls `_matrix_streamed(root, members,
latest=args.latest)`, which retains rows, builds the full `cells` list through
`_matrix_envelope`, then `_format_matrix` builds a list of every line and joins
it into one string, and `print` writes that string. The prototype adds one
private streaming emitter `_matrix_text_stream(root, members, *, latest=False,
out=None)` in `rungraph_cli.py`:

1. It reads and parses all N members in declaration order through the existing
   `_stream_rows` seam and finalizes rows with the existing `_finalize_rows`
   (including the single `_latest_rows` call site), then computes the sorted
   metric universe with `_matrix_metrics` before writing any byte.
2. It resolves `stream = sys.stdout if out is None else out` at call time and
   writes the exact `Metrics: ...` header line, then consumes the shared
   `_matrix_cells` generator one cell at a time. Each cell is formatted by one
   shared `_matrix_cell_text` helper (also used by `_format_matrix`) into the
   exact delivered line, accumulated in a bounded batch of at least 4096
   characters, and written with one `stream.write` per batch. No full cells
   list, line list or joined output string is built.
3. After the generator is exhausted it writes the exact
   `Missing: ... Non-numeric: ... Ambiguous: ...` trailer from
   `_matrix_trailer` plus the final newline, calls `stream.flush()`, and
   returns zero.
4. The text branch wraps `_matrix_text_stream` in the same defensive
   `except WorkspaceError` guard as the JSON branch, converting a post-byte
   `WorkspaceError` into `RuntimeError("matrix stream failed after output
   began")` so `_main` cannot append an error envelope after partial output.

Out of scope and unchanged: workspace matrix JSON streaming (`--json` default
and explicit), public `matrix_data`, private `_matrix_streamed`,
`_matrix_envelope`, `_format_matrix` signature/return string, eager API
behavior, `--latest` row algorithm, legacy single-manifest
`runevidence matrix` / `run_matrix.py`, caps, refusals, flags, schema, adapter,
database, writer, release, P7 and the 300 MiB / 2.5x claim. Dense retained rows
remain a disclosed residual; B (`--latest`/eager API) and C (single-manifest
runs/legacy matrix) are separate later design steps.

## 2. Measured evidence

Baseline survey: `progress/SINGLE-MATRIX-PEAK-SURVEY-2026-12-19.md`
(14 cells, 3 fresh plain runs each on main `2fbf7f87`). The pre-registered
feasibility rule for this prototype is in
`progress/MATRIX-TEXT-FEASIBILITY-2026-12-19.md`: sparse text must fall at
least 50%, dense text at least 20%, wall median ratio at most 1.25x on each
shape, raw output bytes/SHA identical, fresh plain children, post-reset
`VmHWM`, `tracemalloc` off, `RLIMIT_AS` 2,500,000 KiB, 300 s cap, 3 runs per
side in one session.

Prototype `evidence/session-summary.json` under
`/tmp/opencode/matrix-text-proto/evidence/` (sha256
`10b510af94d61d2a0d47983f9f3d7565d6b5961862d72733779c9bf99ea4b6b6`):

| Shape | Side | Median delta MiB (range) | Median wall s | Output bytes | Output SHA-256 |
| --- | --- | --- | ---: | ---: | --- |
| sparse-1000x1000 text | base `2fbf7f87` | 314.012 (314.008-315.051) | 0.467 | 36,010,945 | `a6e798b10fad961dfa92012ada128667213a680386ef85311e9ae3c44f555d03` |
| sparse-1000x1000 text | prototype | 3.145 (3.141-3.145) | 0.395 | 36,010,945 | `a6e798b10fad961dfa92012ada128667213a680386ef85311e9ae3c44f555d03` |
| dense-250x250 text | base `2fbf7f87` | 45.734 (45.531-45.734) | 0.375 | 1,998,000 | `f99d5d69070b702b18d42d75415fb5af646f57d455bdf10c1205dfccf18e03c0` |
| dense-250x250 text | prototype | 34.137 (34.133-34.137) | 0.379 | 1,998,000 | `f99d5d69070b702b18d42d75415fb5af646f57d455bdf10c1205dfccf18e03c0` |

- Sparse cut: 310.867 MiB, 99.00%, meeting the at least 50% rule; wall ratio
  0.395 / 0.467 = 0.847x, under 1.25x; output bytes and SHA identical.
- Dense cut: 11.598 MiB, 25.36%, meeting the at least 20% rule; wall ratio
  0.379 / 0.375 = 1.011x, under 1.25x; output bytes and SHA identical.
- Dense residual: 34.137 MiB remains, with the retained dense rows term the
  dominant component (the surveyed streamed dense JSON baseline was 34.684 MiB
  and the prior rows term about 29.523 MiB). That residual is disclosed and not
  removed here; dense and sparse are reported separately and no inference is
  made from sparse to dense.
- All runs exited 0 with empty stderr and reset gap 0; evidence includes
  `session.log`, per-run reports and the fresh main archive under `evidence/`.
  Every figure is a one-host 3-run observation, not a bound.

## 3. Mechanism and behavior contract

- **Output bytes:** `_matrix_cell_text` produces the exact delivered line
  (`  <member>/<run> <metric>: <shown>`, with `_format_value` limits, step
  suffix only for `value` cells with a `step`, and `missing` / `ambiguous` /
  `non-numeric` state text). `_matrix_trailer` produces the exact counters
  line. Header is `Metrics: <comma-space metrics or none>`. Writes are
  `Metrics: ...\n`, cell lines each ending `\n`, trailer ending `\n`, matching
  `print(_format_matrix(data))` on every fixture including empty
  (`Metrics: none`), latest ties/mixed steps, non-numeric values, non-ASCII and
  failed members. CRLF translation happens in the text stdout layer exactly as
  before; no manual newline or `sys.stdout.buffer` write is used.
- **Reads, order and counts:** all N members are read and parsed in declaration
  order through `_stream_rows`/`_streamed_manifests` with the existing
  `(ManifestLoadError, OSError, ValueError)` swallow; `_finalize_rows` and
  `_matrix_metrics` complete before the first output byte. N reads and N parses
  stay one pass, no second pass and no pre-pass; member failure counts match.
  Cell order, metric order, latest semantics and counters come from the one
  shared `_matrix_cells` generator unchanged.
- **Call time and flush:** the stream resolves `sys.stdout` at call time unless
  the private `out` argument is supplied. The emitter calls `flush()` once
  after the trailer, so a flush failure surfaces inside the route. Bounded
  batches minimize write calls.
- **Mid-stream failures (disclosed timing change):** previously the text route
  built all rows, cells and lines first, so a failure while iterating cells or
  formatting produced no text output. The streaming route emits the header
  first and flushes cell batches as they fill; a runtime failure or injected
  `WorkspaceError` after output begins therefore leaves partial stdout, prints
  a stderr traceback, appends no error envelope and exits nonzero. A
  post-byte `WorkspaceError` becomes `RuntimeError("matrix stream failed after
  output began")` on the same path as JSON. Broken pipe write/flush, closed
  stdout and capped stdout failures propagate through the same text layer as
  before; `main` handles `BrokenPipeError` through `_broken_pipe`.
- **No public behavior/API change:** `matrix_data`, `_matrix_streamed`,
  `_matrix_envelope` and `_format_matrix` keep signatures, dict/string returns
  and behavior. `_matrix_streamed` has no remaining `src` caller after the text
  branch moves to `_matrix_text_stream`; it is retained as the reference
  implementation and tested private/eager route. JSON streaming, `--json`
  default, text precedence and public CLI inputs/outputs are unchanged. No new
  public limits, flags, refusals, errors, exits, schema, cache, adapter or
  database change is added.
- **Non-baseline routes and rows:** `compare`, `stats`, `leaderboard`, `runs`,
  `report`, `graph` and legacy `run_matrix.py` are untouched. Rows remain
  retained for the global metric universe and shared cell generator; dense
  rows remain the residual.

## 4. Alternatives

- **A, chosen.** Private streaming text emitter in the CLI reusing shared
  `_stream_rows`, `_finalize_rows`, `_matrix_metrics`, `_matrix_cells` and a
  shared cell-line/trailer helper, with bounded batches and explicit flush.
  Sparse text falls 99.0% to 3.145 MiB and dense 25.36% to 34.137 MiB with
  identical bytes and no wall regression.
- **B, rejected for this step.** Stream only the JSON serialization or keep the
  cells list and build text from it. It removes the joined string but not the
  cells list or line list and cannot reach the sparse 50% threshold.
- **C, rejected for this step.** Two-pass or row-release matrix reads to cut
  dense rows. It changes read counts, needs separate parity and is outside the
  one-pass text scope.
- **D, rejected.** Record the text residual with no code; the measured sparse
  peak 315.320 MiB and dense 46.273 MiB leave a clear byte-identical text
  streaming opportunity.
- **E, out of scope.** Public eager `matrix_data` return-shape floor, `--latest`
  row algorithm, and single-manifest runs/legacy matrix mechanisms are separate
  design steps B and C.

## 5. Tests and verification plan

The candidate extends `tests/test_matrix_cell_streamed.py` and updates pins in
`tests/test_row_route_streamed_load.py`:

- raw byte parity against an unchanged whole-document text reference
  (`_matrix_streamed` + `_format_matrix`) for plain, latest, ties,
  mixed-steps, mixed-values/non-numeric, empty, non-ASCII, reordered,
  failing-invalid/over-cap/missing and latest-non-numeric cases;
- FlagMark workspace matrix text entry point parity on representative cases;
- simulated CRLF text stdout parity (`sys.stdout.reconfigure(newline="\r\n")`)
  for workspace, latest and FlagMark entry points;
- call-time `sys.stdout` resolution, direct private emitter parity, closed
  stdout propagation;
- durable mid-stream failure tests (runtime failure after flushed batches,
  workspace error guard, CRLF prefix) asserting partial stdout, no trailer/no
  envelope, traceback and nonzero exit;
- broken-pipe write/flush tests for CLI and direct emitter;
- structural AST pins: `_matrix_text_stream` calls `_stream_rows`,
  `_finalize_rows`, `_matrix_metrics`, `_matrix_cells` and `flush` once, no
  `_matrix_envelope`/`_matrix_streamed`/`_format_matrix`/`matrix_data`/`dumps`/
  `print`/list comprehension/full list; `cmd_matrix` calls
  `_matrix_text_stream` and `_matrix_json_stream` once and no
  `_matrix_streamed`/`_format_matrix`; public API signatures remain unchanged;
- release pin: add `matrix-text` to the gc-disabled between-member release pin
  routes; existing positive control proves the pin can fail; existing JSON
  tests, public API shape tests, row-seam pins, declaration-order/N/N tests and
  optional base differential remain;
- focused combined run: `tests/test_matrix_cell_streamed.py` plus
  `tests/test_row_route_streamed_load.py` passed 103 tests with 61 skipped
  (optional base arms unset) after prototype changes; no existing assertion was
  weakened except intentional path pins (`cmd_matrix` text branch and
  matrix-text release pin).
- Delivery requires the full suite, count refresh, public text checker and
  native CI on Linux, Windows and macOS. The RFC docs PR lands before the
  feature PR.

## 6. Memory statement and residuals

Sparse-1000x1000 text moves from an in-session baseline median 314.012 MiB to
3.145 MiB (99.00% cut, wall 0.847x) with identical 36,010,945-byte output.
Dense-250x250 text moves from 45.734 MiB to 34.137 MiB (25.36% cut, wall
1.011x) with identical 1,998,000-byte output. These are one-host 3-run
observations, not bounds. The remaining 34.137 MiB dense delta is the disclosed
retained-rows residual; the 3.145 MiB sparse delta is the compact rows floor in
this run. No 300 MiB or 2.5x claim/admission is extended; the route remains
record-only/unclaimed.

## 7. Anchors

Base anchors at `2fbf7f87`:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/rungraph_cli.py` `_format_matrix` | 562 |
| `src/runevidence/rungraph_cli.py` `cmd_matrix` | 630 |
| `src/runevidence/workspace_consumers.py` `_finalize_rows` | 509 |
| `src/runevidence/workspace_consumers.py` `_stream_rows` | 542 |
| `src/runevidence/workspace_consumers.py` `_matrix_metrics` | 642 |
| `src/runevidence/workspace_consumers.py` `_matrix_cells` | 647 |
| `src/runevidence/workspace_consumers.py` `_matrix_envelope` | 721 |
| `src/runevidence/workspace_consumers.py` `_matrix_streamed` | 743 |

Candidate anchors:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/rungraph_cli.py` `_matrix_cell_text` | 565 |
| `src/runevidence/rungraph_cli.py` `_matrix_trailer` | 575 |
| `src/runevidence/rungraph_cli.py` `_format_matrix` | 582 |
| `src/runevidence/rungraph_cli.py` `_matrix_text_stream` | 593 |
| `src/runevidence/rungraph_cli.py` `cmd_matrix` | 682 |
| `tests/test_matrix_cell_streamed.py` | 1-1941 |
| `tests/test_row_route_streamed_load.py` | 1-1462 |

## 8. Public documentation amendments

The new RFC and the amendments below land in one docs-first PR:

| Document | Range | Amendment |
| --- | --- | --- |
| `docs/matrix-text-streamed-rfc.md` | new | This RFC. |
| `docs/matrix-cell-output-rfc.md` | status, 1, 4.2, 4.4, 5, 6, 7, 9 | Add superseding note listing the amended sections; amend the section 1 scope/non-goals, section 4.2 line-268 statement, section 4.4 text branch, section 5 `_matrix_streamed`/`_format_matrix` anchor rows, section 6 implementation file list, section 7 invariant and section 9 residual to point at this RFC while keeping public `matrix_data`/`_matrix_streamed`/`_matrix_envelope`, JSON rows, wall-time and legacy matrix residuals. |
| `docs/rungraph-workspace.md` | 381-385 | Note workspace matrix text output is specified to stream cell lines with dense retained rows still a measured residual; qualify that completed output/order/errors/exits/JSON are unchanged while a post-byte text mid-stream failure leaves a partial prefix with no envelope, as specified by this RFC; no claim extension. |
| `docs/scale-measurement.md` | 447 note | Add no new claim; matrix text prototype figures remain record-only and dense rows residual. |

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Text bytes or trailing newline drift | Shared `_matrix_cell_text`/`_matrix_trailer` helpers, raw byte/SHA reference tests across 14+ cases, CRLF simulation and FlagMark entry-point tests. |
| Mid-stream failure behavior changes silently | Disclosed timing change; same WorkspaceError guard as JSON, explicit flush, partial-output/no-envelope/traceback tests, broken-pipe write/flush and closed-stdout tests. |
| Public API or JSON route changes | Only `cmd_matrix` text branch and private helpers change; public signatures/returns and JSON tests unchanged and pinned. |
| Wall regression from per-cell writes | Bounded batch writes (4096-char flush), explicit flush; measured sparse 0.847x, dense 1.011x against 1.25x limit. |
| Dense rows residual hidden | Dense and sparse reported separately; 34.137 MiB residual and prior 29.523 MiB rows term disclosed; no dense inference from sparse. |
| Read order/count drift | Reuses `_stream_rows`/`_finalize_rows` unchanged; declaration-order and N/N tests, release pin and negative control remain. |
| Scope creep into eager API/latest/single-manifest | Explicit non-goals; B and C remain separate later design steps. |

## 10. Acceptance and delivery order

1. Docs-first PR lands this RFC and section 8 amendments, green on required CI.
2. Feature PR carries the private text emitter/helpers, `cmd_matrix` branch
   guard, focused text tests, updated row-route pins and tests, and count
   refresh; no other source behavior changes.
3. Delivery requires full default suite, `refresh_counts --record` with no diff,
   public text checker on RFC and changed/new test files, native CI green on
   Linux, Windows and macOS, and Shihaab Alam as sole author/committer with no
   tool/AI names or em dashes.
