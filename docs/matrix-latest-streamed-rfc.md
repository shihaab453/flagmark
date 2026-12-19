# Workspace matrix `--latest` row grouping RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at
`53abd24890a1c391efc1513ff84cb70e70e3014d` (FlagMark `0.2.0a2` plus matrix
text-mode streaming). It is the scope B-latest step selected after scope A in
`progress/SINGLE-MATRIX-SCOPE-DIRECTION-2026-12-19.md`; its measured figures
are one-host observations, not bounds. No public limit, flag, error, exit,
schema, API, budget, P7 or 300 MiB / 2.5x claim extension is proposed.
Security classification: non-security memory and output path only; loaders,
read limits, permissions, path handling and member failure order are
untouched.

## 1. Summary and scope

In scope is the private workspace latest-row selection in
`src/runevidence/workspace_consumers.py::_latest_rows`, called from
`_finalize_rows` for workspace `matrix`, `compare`, `leaderboard` and `stats`
when `--latest` is set, for CLI JSON and text, for the FlagMark workspace
entry points and for public `matrix_data` / eager routes.

The current helper builds a global `grouped` dictionary of
`(member, run, base)` keys to lists of `(step, row)` pairs, a global `keep`
set of `(member, run, base, result)` keys, and a second list of copied row
dictionaries. Dense workspace `matrix --json --latest` peaks at about
69.7 MiB against about 34.3 MiB for plain JSON because the grouped lists,
keep set and copied dictionaries sit alongside the retained rows. The
prototype changes only the private selection helper:

1. Keep the `_latest_rows(rows)` signature and its single call site in
   `_finalize_rows`. Production row sources (`value_rows` over workspace
   members and `_stream_rows` over streamed member manifests) already produce
   rows grouped by member in declaration order.
2. Detect whether member ids occur in contiguous spans. For contiguous rows,
   process one member span at a time: one pass builds a small per-span state
   map keyed `(run, base)` with the stepped flag, highest step and chosen
   result ids; a second pass over that span selects the rows whose result id
   is chosen, mutates the fresh row dictionary in place (`name` becomes the
   base name, `result_name` keeps the original name, `step` is attached only
   when the row has a step), and compacts the list in place before dropping
   the old tail. The per-span maps are released before the next member, and no
   copied row dictionaries or global keep set are built.
3. If member ids are not contiguous, for example a private direct call with
   interleaved rows, fall back to the existing global selection algorithm so
   the helper keeps its exact behavior for any input order.
4. Keep every latest rule unchanged: the highest step wins per
   `(member, run, base name)`, ties at the highest step are all kept and
   reported as ambiguous cells, unstepped rows survive only when the group has
   no stepped row, step 0 is kept, and `step` appears only on latest single-row
   cells whose feed row has a step. Row order, cell order, metric order,
   counters, errors and exit codes are unchanged.

Out of scope and unchanged: public `matrix_data`, `_matrix_streamed`,
`_matrix_envelope`, `value_rows` and `_finalize_rows` signatures and return
shapes; CLI flags, text formatting, JSON layout, schema, caps, refusals,
legacy single-manifest `run_matrix.py`, single-manifest `runs`, adapter code,
database, writer, release and P7. Public eager API memory is measured below
only to decide whether it has a separate design step; no eager code is
proposed here.

## 2. Measured evidence

Pre-registration and result:
`progress/MATRIX-LATEST-FEASIBILITY-2026-12-19.md`. Scratch evidence:
`/tmp/opencode/matrix-latest-proto/evidence/session-summary.json` sha256
`1281aa714b6c29de4ba9e0cf538d4b5ca02421881b2464cab7f2d0ac88f6080e`.
Fresh plain children used post-reset `VmHWM`, `tracemalloc` off,
`RLIMIT_AS` 2,500,000 KiB, a 300 s cap and 3 runs per side per cell on the
survey sparse-1000x1000 and dense-250x250 fixtures (one host, not bounds).

| Cell | Baseline median | Prototype median | Change | Wall ratio |
| --- | ---: | ---: | ---: | ---: |
| dense JSON `matrix --json --latest` | 69.734 MiB | 35.184 MiB | -49.55% | 1.016x |
| dense text `matrix --text --latest` | 69.176 MiB | 35.059 MiB | -49.32% | 0.727x |
| dense JSON plain control | 34.305 MiB | 35.184 MiB | +2.56% | 1.061x |
| sparse JSON latest control | 2.273 MiB | 2.648 MiB | +0.375 MiB | 1.032x |

The dense latest-minus-plain overhead falls from 35.429 MiB to 0 MiB. Wall
ratios are computed from the raw run medians before display rounding. The
dense plain control passes on the relative +5% branch while the sparse latest
control passes on the absolute +0.5 MiB branch. Both measured fixtures carry
no stepped names, so the dense and sparse peak figures cover the
non-collapsing latest path; the stepped-selection branch peak is not measured
and its correctness is covered by tests. Raw stdout bytes and SHA-256 matched
baseline on every measured cell, including
dense JSON latest 8,437,130 B sha `e62d2292540a98de517cd87469daf785a94f5f8eeb92ca497ef8d7ca40a23052`,
dense text latest 1,998,000 B sha
`f99d5d69070b702b18d42d75415fb5af646f57d455bdf10c1205dfccf18e03c0`,
dense plain 8,437,131 B sha
`93fa00db425537a0287aa2003d323e088e39f41e1918847465192004cadf8723` and
sparse latest 117,039,075 B sha
`9afbadae8257f530db15453d6d028f060d615c8a7c381f3bcead56eaa6c61ca3`.
Exit 0 and empty stderr held on all runs. Focused prototype tests passed:
135 passed and 75 skipped on the latest, matrix, row-route, compare and stats
modules, plus 35 passed on the CLI and latest modules.

The public eager `matrix_data(load_workspace(root))` floor probe measured
sparse plain at 199.305 MiB, of which 183.704 MiB (92.17%) is the retained
returned-dict deep size (`load_workspace` alone 3.363 MiB). That is the public
return shape floor, so no eager code is proposed for sparse. Dense plain
measured 80.793 MiB with 12.972 MiB retained (16.06%) and a 67.821 MiB
transient term, so the dense eager route merits a separate design step after
this unit. The prototype also reduced eager dense latest from 108.461 to
81.703 MiB (24.67%) through the shared seam, with identical serialized SHA.

## 3. Design constraints and risks

- **Fresh-row ownership.** `value_rows` and `_stream_rows` create fresh row
  dictionaries for each call and never hand out manifest result objects. The
  in-place rewrite therefore cannot mutate a parsed manifest, a cached model
  or a dictionary retained by a caller. Routes that filter after
  `_finalize_rows` (`compare`, `matrix`, `leaderboard`, `stats`) still receive
  fresh lists, and repeated calls rebuild rows from the source.
- **Non-contiguous fallback.** Direct calls with interleaved members keep the
  existing global algorithm. The contiguous fast path is selected only after
  checking member spans, so behavior does not depend on an assumption about
  private callers.
- **Duplicate-result edge semantics.** Selection still keys by the chosen
  result id set per group, matching the existing `keep` membership rule,
  including tie and duplicate handling. The implementation will pin the
  existing latest semantics with direct and route tests rather than adding a
  new rule.
- **No second read or parse.** The helper runs after the one streamed read
  and parse pass, declaration-order read counts are unchanged, and the first
  output byte still follows all reads, finalization and metric collection.
- **Dense rows residual.** Prototype dense latest is about 35 MiB, close to
  the plain dense streamed row floor of about 34 MiB. Retained dense rows
  remain the residual; no dense memory bound or claim is extended.
- **Wall time.** The prototype is not slower than baseline on the measured
  cells (raw-median ratios 0.727x to 1.061x). The feature gate will recheck
  wall time and stop if a sustained regression above the pre-registered 1.25x
  appears.
- **No stepped-name peak cell.** The measured fixtures contain no step
  suffixes, so the peak evidence covers the path where latest keeps rows
  unchanged; stepped collapsing memory is unmeasured. Correctness of the
  stepped-selection path is covered by the tests, and the delivery
  confirmation measurement adds one stepped dense shape for information
  without setting a bound.

## 4. Rejected alternatives

- **Keep the global grouped map and only mutate copies in place.** It leaves
  the global per-group lists and global keep set allocated beside the rows,
  so the dense latest peak remains well above the measured target.
- **Filter the rows inside `_matrix_cells`.** That would duplicate latest
  semantics outside the one shared row seam and would not help `compare`,
  `leaderboard`, `stats` or eager callers.
- **Change public eager return shapes or add a streaming eager API.** That
  is public behavior and belongs to a separate B-eager design step, not this
  private latest-row grouping change.
- **Touch single-manifest `run_matrix.py`.** It is scope C and keeps its
  existing path.

## 5. Tests and verification plan

- Direct latest-selection tests: stepped highest wins, ties at highest step
  remain ambiguous and keep every tied row, unstepped fallback only when the
  group has no stepped row, step 0 kept, step key only when the row has a
  step, non-numeric values, empty rows, duplicate result ids and interleaved
  member fallback matching the existing global behavior.
- Ownership tests: a loaded workspace's manifest result names and steps are
  unchanged after `matrix_data(..., latest=True)` and `compare_data(...,
  latest=True)`, and repeated calls return identical output.
- Route parity tests: raw JSON and text bytes for workspace matrix latest
  (including the existing ties, mixed steps, non-numeric, empty, non-ASCII,
  failing member and CRLF simulation cases), FlagMark workspace entry points,
  public `matrix_data` serialization, and `compare`, `leaderboard` and `stats`
  latest outputs unchanged.
- Structural pins: `_latest_rows` keeps one call site in `_finalize_rows`;
  the row seam and streamed routes keep their existing single-read and
  pre-byte finalization contracts.
- Delivery verification: full suite with pinned bases, `refresh_counts.py
  --check` and any count refresh, docs contract, public text checker, native CI
  on Linux and Windows, and a fresh 3-run dense JSON/text latest plus controls
  measurement confirming the peak and wall results with raw output SHA
  equality. No memory bound is asserted.

## 6. Documentation changes

The docs-first PR adds this RFC and amends `docs/matrix-cell-output-rfc.md`
where it describes latest selection and the unmeasured latest peak, pointing
to this document as the scope B-latest follow-up. The implementation PR will
update `docs/rungraph-workspace.md` and `docs/scale-measurement.md` to present
tense and record the measured latest figures and the dense rows residual,
without extending any claim.
