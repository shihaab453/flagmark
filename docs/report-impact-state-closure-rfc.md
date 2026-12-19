# Report impact state-closure reuse RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at
`8542518fbad0f880a841002b5e0cf0f79817c6c0` (tree
`da2b02789279deed332c71e41471eba07700d3d4`, FlagMark `0.2.0a2` plus the
discover member-manifest cap and docs precision follow-ups). Measured figures
are one-host observations, not bounds. Security classification: non-security
while scope stays in-memory graph traversal and report composition only;
reclassify and re-gate security-adjacent if loaders, read paths, read order,
member-failure handling or exit mapping are touched. No public API, schema,
flag, cap, refusal, persisted or cross-run cache, export, writer, timing
claim, budget, P7, 300 MiB or 2.5x claim extension is proposed.

## 1. Summary and scope

In scope is the impact section of `_report_data_core` in
`src/runevidence/workspace_consumers.py`. For each error finding with a
subject that resolves to a graph node, the loop currently walks every claim
state and calls `_claim_closure_core(document, graph, state)` for each state,
which calls `claim_support_closure(graph, start, relations)`. That function
rebuilds all six dependency maps over every edge and rescans every edge for
seeds on every call. In rich fixtures, error findings, states and edges all
grow with member count, and the repeated rebuild grows roughly with findings x
states x edges.

This RFC selects the smallest fix found in feasibility: compute each state's
closure at most once while building the impact list in `_report_data_core`,
and reuse that read-only closure set for membership tests across findings.
The closure holder is loop-local, lazily allocated only on the first
qualifying error finding, and released when `_report_data_core` returns.
`claim_support_closure` keeps its signature and per-call result unchanged.
`Graph` and `ClaimState` gain no field and there is no module-level,
persisted, cross-report or cross-run cache. The returned data stays
byte-identical, including findings, labels, claim order, impact contents and
order, and exit codes stay unchanged.

`_report_data_core` is shared by more than the plain report route, so scope
and parity include every consumer of its `impact` output: `report` JSON and
text and `report --baseline`; `validate` JSON, text and `--strict` (its
`--json` output includes `impact`); `report --markdown` (which reads
`data["impact"]`); and the public `report_data` and `_report_baseline_data`
signatures and results. `rungraph impact` (`impact_data`, which goes through
`claim_closure`) is unchanged and out of scope.

Out of scope and unchanged: `claim_support_closure`,
`_claim_closure_core`, `_dependency_maps`, label callers
(`workspace_graph.py` support/contradicts closure calls for labels),
loaders, read paths, read order, member-failure handling,
`_node_belongs_to_failed_member`, check/report state generation, public APIs,
schema, flags, caps, refusal texts, exports, writers and SQLite behavior. The
repeat map rebuild in the labels callers is recorded as a separate future
stage-0 question, not part of this fix.

## 2. Measured evidence

A recalibrated stage-0 profile on a clean archive of the prior merged base
(`ef081d7a`, report source hashes unchanged through `8542518f`) measured
unprofiled fresh-child wall time for plain `report <root> --json` and
`report <root> --json --baseline <root>/baseline` on rich 1, 2, 3, 5 and
heavy 250/1,000 controls, with rich 5 as the top cell (every rich 5 run
completed under the 180 s cap, so no descent was needed). Three-run medians:

| Cell | Plain median s | Baseline median s |
| --- | ---: | ---: |
| rich 1 | 0.3975 | 0.3894 |
| rich 2 | 5.8855 | 5.3850 |
| rich 3 | 13.6715 | 14.8381 |
| rich 5 | 48.8176 | 41.8173 |
| heavy 250 (control) | 4.0216 | 7.6395 |
| heavy 1,000 (control) | 20.6389 | 35.5849 |

Rich 5 scratch-instrumented attribution measured all five buckets. Closure
term (dependency maps + edge seeds scan + traversal) was 46.3609 s plain and
41.0841 s baseline: 94.12% and 93.63% of instrumented wall and 94.24%/93.83%
of `_report_data_core`. Finding/failed-member scans were 0.001249 s and
0.000851 s. `_dependency_maps` alone was 42.7169 s / 37.5947 s; the
`graph.edges` seeds scan 2.8216 / 2.7453 s; closure traversal 0.8225 / 0.7440 s;
rest of the report core 2.8975 / 2.7954 s. Closure calls were 80,200 on each
route. Per-cell counts (error findings / impact findings / states / edges /
closure calls) were 80/80/40/581/3,240 at rich 1, 160/160/80/1,162/12,880 at
rich 2, 240/240/120/1,743/28,920 at rich 3, 400/400/200/2,905/80,200 at rich
5, and zero closure calls on heavy 250 and 1,000 controls. Unprofiled log-log
wall exponents across rich 2, 3, 5 were 2.3167 plain and 2.2281 baseline, and
absolute closure effects were 45.9449 s and 39.1525 s. All confirmation checks
passed for both routes, establishing the per-call `_dependency_maps` rebuild
as the hotspot.

A scratch feasibility prototype then tested candidate (b), the per-state
reuse specified here, against two fixed targets on a clean archive:

- Rich 10 median of 3 fresh unprofiled children: plain 1.7166 s (range
  1.5480-1.7537), baseline 1.6174 s (1.3173-1.7469), far below the 30 s
  target on both routes.
- Byte and exit parity against the measured base on rich 1, 2, 3, 5 and heavy
  250/1,000, both routes; report/workspace corpus of 16 files: 317 passed, 38
  skipped; candidate and base identical. Rich 10 base parity timed out at the
  300 s cap and is a required design-gate verification item with a fixed
  longer cap.
- Heavy 1,000 `VmHWM` rise was within the fixed 5% target on both routes
  (plain 1.0008x, baseline 0.9949x). Cached closure sets at rich 10 measured
  separately from peak: 284,840 B tracemalloc retained delta and 284,216 B
  deep structural; heavy 1,000 has zero states so retains only an empty
  holder (56 B structural).

Formal heavy-wall targets (no more than 10% regression on heavy 250 and 1,000
controls versus a single earlier base block) failed for both feasibility
candidates on heavy 250 plain and for the alternative candidate on heavy
1,000 plain. Heavy cells have zero error findings and zero states, so
candidate code runs zero closure calls there; the same code showed both apparent
regressions and a 38% apparent speedup on other heavy runs, and a paired
near-in-time diagnostic on heavy 250 plain showed base 4.2884 s versus 4.0888
s and 4.0868 s medians. The formal failure is recorded unchanged and was ruled
non-blocking in review as a measurement-instrument/host-order effect on
unreachable code, with no threshold retune. Implementation verification must
re-measure heavy controls with an exact alternating base/candidate sequence
(recorded before running, at least 3 pairs) using the pre-named statistic
"median of per-pair candidate/base ratios at most 1.10" and the same fixed 5%
`VmHWM` threshold, and must confirm rich 10 at or below 30 s on both routes.

The feasibility prototype patch measured here allocated its holder eagerly
(`[None] * len(states)` before the findings loop); the 56 B heavy-1,000
structural figure describes that eager prototype. Lazy holder allocation on
the first qualifying finding is a design refinement of this RFC, so the code
gate measures and reviews the lazy version. Memory retained by the lazy
version is at most S closure sets held at once, each at worst O(N) node ids.
Because heavy cells have zero states and never exercise the cache, the code
gate also records rich 10 `VmHWM` for base and candidate as record-only data
(base from the longer-cap parity run); no memory bound or claim is made.

## 3. Design and purity argument

Change only `_report_data_core` in `workspace_consumers.py`:

1. Before iterating findings for the impact list, keep a lazily allocated
   holder, for example `closures: list[set[str] | None] | None = None`.
   Nothing is allocated for a workspace with no qualifying error finding or no
   resolved subject node, so the zero-work no-finding path keeps its current
   allocation behavior.
2. On the first finding that reaches closure evaluation, allocate the holder
   with one `None` slot per state. For each state in the existing `states`
   order, if its slot is `None`, compute
   `_claim_closure_core(document, graph, state)` once and store the returned
   set. Test `node in closure` for the current finding and append `state.id`
   to `affected` in the same state order as before.
3. The holder and its closure sets live only inside the impact construction
   in `_report_data_core`, are released when the function returns, and are
   never attached to `Graph`, `ClaimState`, the returned report dictionary or
   any module state. Sets are read for membership only and never mutated or
   exposed. No reference to a closure set escapes into the returned data:
   `claims` contains state strings and `impact` contains `state.id` strings.

Purity argument for reuse:

- `claim_support_closure` only reads `graph` and its nodes/edges; it does not
  mutate graph, document or states, and `_claim_closure_core` derives only
  from `document.id`, the state and the graph.
- The impact loop does not modify graph, document or states; it only builds
  local lists and returns the report dictionary.
- A state's closure does not depend on the finding node or on the order in
  which findings are visited. Membership tests are pure.
- Lazy fill on the first qualifying finding computes states in the same
  `states` order as the delivered code, so any exception from closure
  computation surfaces at the same state and finding as before.
- Reused sets are tested for membership only and never modified, so later
  findings see the same closure content they would have recomputed.

Remaining cost is disclosed honestly: with the cache, each report still
rebuilds dependency maps once per state, so the map work is O(states x edges)
and fixture growth remains roughly quadratic; the fix removes the extra
per-finding multiplier (findings x states x edges) in the impact loop. No
public timing guarantee or bound is claimed.

## 4. Invariants and alternatives

Invariants:

- Report JSON and text are byte-identical to base: member findings and their
  order, claim labels/order, impact entries and order, and all other keys.
  Cache by state position without collapsing or reordering states.
- Exit codes are unchanged. `claim_support_closure` keeps its signature and
  per-call result. No field is added to `Graph` or `ClaimState`; exact schema
  tests such as `Graph.__slots__` stay passed.
- No public API, schema, flag, cap, refusal, persisted or cross-run cache,
  export or writer change. No cache lookup across reports or processes.
- No public timing claim, budget, P7, 300 MiB or 2.5x claim extension. Loaders,
  read paths, read order, member-failure handling and
  `_node_belongs_to_failed_member` stay untouched.

Rejected alternatives:

- **Module-level cache in `workspace_graph.py` (feasibility candidate a).**
  Rejected: strong graph references keyed by graph identity retain every graph
  for process lifetime with no cleanup, reuse across calls edges toward a
  cross-run cache, and only edge-count invalidation can serve stale maps on a
  mutable graph. A scoped private-helper variant could be reconsidered only
  through a separate feasibility round if a measured need remains after this
  fix.
- **Cache field on `Graph` or `ClaimState`.** Rejected: changes schema/slots
  and lifetime ownership, fails exact slot tests, and risks public/API drift.
- **Persistent or cross-report cache.** Rejected: violates no-cache and
  freshness invariants.
- **Changing `claim_support_closure` to cache internally.** Rejected:
  changes per-call behavior/lifetime and affects labels callers not scoped or
  profiled here.
- **Folding the labels callers.** Out of scope; recorded as a separate future
  stage-0 profile if needed.

## 5. Tests and verification plan

- Rich 10 base byte and exit parity on both plain and baseline routes, using
  a fixed longer child cap written down before the run (1200 s suggested);
  bytes and exit only, not timing. Candidate-to-reference agreement alone is
  supporting evidence, not a substitute. If parity cannot be established at
  that cap or by a deterministic oracle, stop and return to the panel; the
  implementation does not ship.
- Full byte/exit parity on text routes as well as `--json`, plain and
  baseline, rich 1, 2, 3, 5, 10 and heavy 250/1,000, checking findings,
  labels, claim order, impact entries/order and exit codes.
- Report/workspace test corpus green including exact `Graph.__slots__` and
  API/schema tests; focused tests for loop-local cache lifetime/release,
  repeated findings for the same state, no-finding/zero-work workspaces,
  output ordering, and an optional private counter on `_claim_closure_core`
  (not `claim_support_closure`) inside the report path showing at most one
  computation per state per report. The zero-work path's testable property is
  zero `_claim_closure_core` calls plus identical output; absence of the
  holder allocation is confirmed by code review. Closure-call counts in section
  2 are (F+1) x S because the separate labels callers make S extra calls, and
  those callers are out of scope. Parity includes JSON and text report,
  baseline, `validate` JSON/text/`--strict`, `report --markdown`, and the
  public `report_data` and `_report_baseline_data` signatures/results.
- Final code verification: fresh unprofiled rich 10 median of 3 at or below
  30 s both routes; heavy 250/1,000 with the pre-recorded alternating
  base/candidate sequence (at least 3 pairs) and statistic "median of per-pair
  candidate/base ratios at most 1.10"; heavy 1,000 `VmHWM` rise no more than
  5%; rich 10 base/candidate `VmHWM` recorded; full pinned-base suite, docs
  contract, public text checker, counts refresh and native Linux/Windows/macOS
  CI (Python 3.10 minimum deps, 3.12, 3.14). If rich 10 base byte and exit
  parity cannot be established at the fixed longer cap or by a deterministic
  oracle, the implementation does not ship and returns to the panel. No new
  public behavior or claim.

## 6. Documentation and delivery

The docs-first PR adds this RFC and amends the relevant report/scale
documentation pointer to reference it without adding any public timing claim.
After the docs PR merges, the implementation PR changes only
`workspace_consumers.py` impact loop, adds focused tests, refreshes counts,
and records verification evidence and residuals (per-state remaining cost,
labels callers separate profile candidate, rich10 base parity result) in the
implementation record; no public API/schema/flag/cap/refusal/cache/export/
writer, budget, P7 or claim change.
