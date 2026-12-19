# Report `--baseline` target-side compact state (design RFC)

Status: design proposal, documentation only. Nothing in `src` or `tests` is
implemented by this document. It is written against merged `main` at
`125949b2651f3cd697a85fb05f6f9ef807c0507e` (`125949b2`, after graph detail
compact-state PR #327 and docs RFC PR #326 merged, and after the delivered
streamed-baseline design in `docs/report-baseline-rfc.md`). It specifies the
next queued unit in the post-text fold: the target side of `report --baseline`.
Every figure is labelled as measured, derived, arithmetic or residual, and no
figure is a bound.

This RFC amends the statements in `docs/report-baseline-rfc.md` sections 2,
3, 6, 7, 8, 9, 11 and 12 that the target stays full-model on `_loaded`, that
there is no target streaming or shared index parse, and that only the baseline
side streams. The baseline-side streaming mechanism delivered by that RFC
remains in place. The security-adjacent classification remains: both roots are
caller supplied; Opus is dispatched through `claudeAgent_claude_proxy` only,
DeepSeek through `opencode_proxy`, Sol attempted and recorded unavailable when
its provider fails; Neon and the Antigravity fallback are excluded.

## 1. Summary and scope

In scope is the target side of `report <root> --baseline <dir>` only:

1. The target enters through the indexed single-pass route
   (`_indexed_loaded_baseline`, using the existing streamed index), and the
   target comparison state is collected from the same first target parse.
   Only compact per-object equality tokens, key order, schema version, manifest
   existence and any deferred serialization exception are kept. The full
   target `Manifest` is released before the baseline phase.
2. The baseline side keeps the delivered streamed baseline
   (`_streamed_manifests`, existence guard, `WorkspaceError` swallow and one
   model at a time).
3. The comparison body is rewritten once (`_baseline_diff_core`) over compact
   target state and live baseline projections. `report_data` and
   `baseline_diff` keep their signatures and use a full-model adapter
   (`_model_views`, `_model_target_states`), so existing direct callers and
   tests see one comparison body rather than a copied one.
4. `cmd_report` uses a new private `_report_baseline_phases` and
   `_report_baseline_data`; the non-baseline report, validate, impact and graph
   routes do not collect target tokens and keep their delivered traces.

No public behavior, flag, cap, refusal text, error code, exit, timeout, schema,
cache, adapter, database, budget, P7 hold or 300 MiB / 2.5x claim is extended
or changed. The route remains recorded as a measured residual without a new
admission claim. All output bytes and order on every completing cell are
unchanged.

## 2. Measured evidence

All figures below come from fresh plain children with `tracemalloc` off on one
Linux host, resetting `VmHWM` through `/proc/self/clear_refs` after imports and
using the same absolute fixture roots for both sides. None is a bound. The
pre-registered decision rule is in
`progress/REPORT-BASELINE-TARGET-FEASIBILITY-2026-12-19.md`.

### 2.1 Three-run medians

Each cell ran three fresh plain children per side sequentially in one session.
Every run exited 0, matched output bytes and SHA-256, and had reset gap 0.

| Cell | Side | Median delta MiB (range) | Median wall s | Output bytes | Output SHA-256 |
| --- | --- | --- | ---: | ---: | --- |
| heavy 250 | base `125949b2` | 353.754 (353.602-354.059) | 17.091 | 161,424 | `3416a56dc9a7f53e44efdcf39ee163fd81d428c1c69df4ae03b7dff590960343` |
| heavy 250 | prototype | 7.168 (7.156-7.199) | 18.439 | 161,424 | `3416a56dc9a7f53e44efdcf39ee163fd81d428c1c69df4ae03b7dff590960343` |
| heavy 1,000 | base `125949b2` | 1,401.320 (1,401.262-1,401.445) | 102.779 | 644,424 | `dfd38722be908748f0d7b90fc48987eb9675e16e21a0aeebc40a3cab3c5fc602` |
| heavy 1,000 | prototype | 13.930 (13.926-13.934) | 69.690 | 644,424 | `dfd38722be908748f0d7b90fc48987eb9675e16e21a0aeebc40a3cab3c5fc602` |

- Heavy 1,000 cut: 1,387.391 MiB, 99.01%. The pre-registered 25% threshold is
  350.330 MiB of the base median; the prototype median 13.930 MiB is 1,036.99
  MiB below the 1,050.990 MiB limit. Material threshold passed. Wall ratio
  69.690 / 102.779 = 0.678x, at most 1.25x and under the 300 s deadline.
- Heavy 250 cut: 346.586 MiB, 97.97%. Wall ratio 18.439 / 17.091 = 1.079x, at
  most 1.25x and under the 300 s deadline.
- An earlier fresh one-run base measurement on the same fixture gave 1,399.895
  MiB at 181.575 s, exit 0, same 644,424 bytes and SHA-256; a separate
  prototype smoke run gave 13.898 MiB at 63.475 s, same output. Wall times
  vary with host load; the medians above are the comparison, and all labelled
  figures are one-host observations.

### 2.2 Many-object 250 record

A supplemental many-object shape of 250 members with 240 valid objects each
(one project, one run and 238 results, no findings) ran three fresh plain
children per side sequentially. It completes well within the 300 s deadline:

| Cell | Side | Median delta MiB (range) | Median wall s | Output bytes | Output SHA-256 |
| --- | --- | --- | ---: | ---: | --- |
| many-object 250 | base `125949b2` | 95.688 (95.633-95.719) | 2.775 | 95,924 | `0f3a624d9776de00b9e6df01d9aacaef857b79cf9f075d7f9281eaed9d34b61b` |
| many-object 250 | prototype | 67.430 (67.430-67.430) | 3.167 | 95,924 | `0f3a624d9776de00b9e6df01d9aacaef857b79cf9f075d7f9281eaed9d34b61b` |

The cut is 28.258 MiB (29.53%) with identical output and exit 0 all runs;
wall ratio 1.141x, under the 300 s deadline. This is a supplemental many-object
observation, not the primary pre-registered heavy threshold cell and not a
bound; the remaining 67.430 MiB is a measured residual.

### 2.3 Rich 1,000 record

Rich 1,000 did not produce a completed measurement in this round:

- the delivered base run in the three-run session exceeded the 300 s deadline
  and was terminated (no completed report);
- a separate prototype run exceeded 900 s and was terminated; and
- a diagnostic on the 10-member rich shape showed the plain base `report`
  route without `--baseline` also stalls in the pre-existing
  `_report_data_core` impact closure (`claim_support_closure` through
  `_dependency_maps`), and both base and prototype exceed 120 s there.

The rich 1,000 deadline is therefore recorded as a pre-existing report-phase
residual of the rich fixture, not as a passing wall-time cell or a target-side
ratio. Per-member token building itself measured 241 tokens and 3.5 ms on one
rich member (one-run diagnostic), but no full rich 1,000 route measurement or
bound is claimed. The rich-10 diagnostic commands were `timeout 20
/tmp/opencode/p34-venv/bin/python` with `faulthandler.dump_traceback_later(5,
exit=True)` and `runevidence.rungraph_cli.main(['report', rich10_target,
'--json', '--baseline', rich10_baseline])`, and the same with `--baseline`
removed. Session commands used `/tmp/opencode/report-target-probe/measure_child.py`
with `--target .../fixtures/rich-1000/target --baseline .../fixtures/rich-1000/baseline`
and a 300 s base timeout or 900 s prototype timeout.

### 2.4 Option (b), exact target data

The pre-registered alternative retaining exact projection data instead of a
digest token was measured one run on each heavy cell:

| Cell | Delta MiB | Wall s | Cut vs base median | Output SHA-256 |
| --- | ---: | ---: | ---: | --- |
| heavy 250 exact data | 351.965 | 21.373 | 1.789 MiB, 0.51% | `3416a56dc9a7f53e44efdcf39ee163fd81d428c1c69df4ae03b7dff590960343` |
| heavy 1,000 exact data | 1,396.609 | 143.003 | 4.711 MiB, 0.34% | `dfd38722be908748f0d7b90fc48987eb9675e16e21a0aeebc40a3cab3c5fc602` |

Both are materially below the 25% threshold, matching the prediction that
full projection retention keeps almost the full target payload. The design
decision rests on the token proof, not on option (b).

### 2.5 Parity and focused checks

- New module `tests/test_report_baseline_target_compact.py` has 24 default
  tests and 27 optional local-only `125949b2` base differential cases; 51
  passed with the base env set, 24 passed and 27 skipped without it.
- Raw differential cells compare return code, raw stdout and raw stderr:
  basic identical, changed, re-keyed, re-pathed and baseline-missing; JSON,
  text, Markdown, strict and directory-artifacts on; edge added, removed,
  target-invalid, two-to-one, format-only, metadata-change, document-error,
  absent and four-object; duplicate ids; source-parsed legacy NaN; lone
  surrogate metadata on both sides and changed; deep-metadata added and
  absent. Matched, reversed and baseline-missing deep-metadata failure rows
  compare return code 1, empty stdout, same final `ValueError: Maximum
  serialization depth exceeded` line and no error envelope; traceback frames
  necessarily differ on failure rows and the detached exception drops any
  chained cause, while the observable type, message, empty stdout, exit and
  no-envelope contract match.
- Existing `tests/test_full_set_decomposition.py` passes 99 tests with the
  `c699c12` pinned base active after its re-derived projection pins are
  updated.
- The new module includes default golden bytes and SHA-256 for JSON, text,
  Markdown, strict, edge-added, four-object and duplicate cells, with Windows
  CRLF normalization and POSIX raw-CR rejection.
- Four-member counter check: 12 member reads, 12 member parses, 2 document
  reads, 0 `load_workspace` calls, 8 projections (4 target tokens plus 4
  baseline projections). Non-baseline report route: 0 projections.
- No new read helper or path resolution is added. Target reads are the
  existing protected read in the first index pass and the existing checks pass
  re-read with digest check; baseline reads remain `_streamed_manifests` under
  the existing existence guard and `WorkspaceError` swallow. No extra file
  open is performed.

## 3. Mechanism

### 3.1 Target index and side map, baseline route only

`_streamed_indexes` and `_index_members` gain optional keyword arguments
`target_states` and `state_factory`, defaulting to `None`. Existing callers in
`_indexed_loaded`, validate, report without baseline, impact and graph leave
them unset, so they collect no state and their behavior, memory and trace are
unchanged. The frozen `_MemberIndex` field set is unchanged; no field is added
to it.

`workspace.py::_indexed_loaded_baseline` is the one new private loader used
only by the baseline report route. It calls `_load_workspace_core`, then
`_index_members(root, members, target_states=target_states,
state_factory=_target_state)`. Inside `_streamed_indexes`, the success path
builds the index and then the target state from the same parsed `manifest`,
outside the read/parse `try` body that catches
`(ManifestLoadError, OSError, ValueError)`. A target read or parse failure
stores a failed target state (no manifest, empty token map, no exception) and
yields the failed index as before. The manifest and source are deleted at the
end of the iteration.

`cmd_report` on the `--baseline` branch calls `_report_baseline_phases`, which
mirrors the indexed phase order (`_indexed_loaded_baseline`, graph, checks,
claim states), then `_report_baseline_data`, which runs the single comparison
body and `_report_data_core` over the indexes. The non-baseline report branch
is unchanged (`_report_phases`).

### 3.2 One token per object and equality proof

`_projection(manifest)` and `_by_key` keep their existing definitions.
`_token_map(rows)` walks the projection rows in their sorted order and stores
a dict keyed by `(kind, id)` in first-key-position order with the last value
winning, exactly `_by_key`'s dict comprehension. Each value is replaced by
`_equality_token(row["data"])`, a SHA-256 digest of a canonical byte encoding.
The collision policy is explicit: equal SHA-256 digests are treated as equal.

`_canonical_token_bytes(value)` encodes dump output only, never source bytes:

- `None` is a distinct tag.
- `bool` is converted to `int`; integers encode as exact rational `n/1`.
- finite floats encode as exact reduced `as_integer_ratio()` rationals, so
  `True == 1 == 1.0`, `0.0 == -0.0`, and exact large integers
  (`2**53 + 1` versus `float(2**53)`) follow Python equality.
- the manifest parser maps every legacy `NaN` result value to the single
  shared `math.nan` object (`manifest.py` `_NONFINITE_FLOATS`);
  `model_dump(mode="json")` passes that same object through, and Python's
  dict/list equality identity shortcut treats two parsed NaN values as equal.
  The canonicalizer encodes a NaN that is the shared `math.nan` object as one
  fixed tag; any other NaN object receives a unique marker and never equals
  another value. A test pins that the dumped parsed value `is math.nan`, so a
  serializer change fails loudly; if a runtime emits `None` for NaN, the
  output is `None` and follows the `None` tag.
- infinities have distinct positive and negative markers; strings and bytes
  carry explicit lengths; strings encode with `surrogatepass` so lone
  surrogates from JSON escapes stay distinct without `UnicodeEncodeError`;
  lists and tuples carry distinct tags (`L` and `T`) and preserve order; dict
  keys are sorted by their canonical bytes, so nested key order is ignored
  while key equality follows the same numeric rules. Tuples are not emitted by
  model_dump(mode="json"); the separate tag only keeps the helper consistent
  with Python equality if called directly.

Per-member `_TargetState` is a slotted record with only `schema_version`,
`exists`, `tokens` and `error`. On a successful target token build the full
projection rows and model are released; only the compact key-to-digest map
remains. A failed read/parse target has `exists=False`, empty tokens and no
error, matching delivered empty-current behavior.

### 3.3 Deferred serialization failures

Token building runs outside the read/parse catch. `_target_state` catches an
exception from `_projection(manifest)`, detaches its traceback, context and
cause (`_detach_exception`) so no target frame, model or payload stays
reachable, and stores the same exception object in `state.error`.

The comparison body raises `state.error` at the two delivered projection
points:

1. inside the baseline stream loop, for a matched target, before
   `_projection(base_manifest)`;
2. in the baseline-missing pass, for a matched target whose baseline member
   never parsed.

An added target is never compared and never raises, even if its token build
failed. A missing baseline document never enters either point and never
raises. Tests cover added deep metadata, absent baseline deep metadata,
matched deep metadata and reversed-order shallow/deep failure, including that
stdout stays empty, exit is 1, final exception text matches and no error
envelope appears.

### 3.4 One comparison body and adapters

`_baseline_diff_core(document, views, target_states, baseline_root)` contains
the only comparison body. It keeps the delivered baseline document load
(`_load_workspace_core` under the existence guard and `WorkspaceError`
swallow), builds the id-then-path match plan in target order before any
baseline read, streams baseline members through `_streamed_manifests`, emits
status `added`, `unchanged`, `re-keyed`, `re-pathed` and `baseline-missing`,
compares key sets and token maps, computes `schema_changed` against
`state.schema_version`, and then computes removed members, claims and
relationships from the loaded documents exactly as before. Baseline
manifest, `.baseline` projection rows and comparison maps are deleted per
match.

`report_data` and `baseline_diff` keep their public/private signatures and
key order. Their full-model adapters construct `views` with `_model_views`
and target states with `_model_target_states`, which calls `_target_state` for
each retained `LoadedMember.manifest` (or the failed state for `None`). Thus
direct callers and tests exercise the same comparison body and deferred error
semantics as the indexed CLI route.

## 4. Contract and re-derived counters

- Completing bytes, raw stdout, raw stderr, exits and envelopes are identical
  for JSON, text, Markdown, `--strict` on/off and `--directory-artifacts`
  on/off, and for all added, removed, target-invalid, two-to-one, reordered,
  format-only, metadata-change, document-error, absent, baseline-missing,
  four-object, duplicate and deep-metadata cells.
- Target and baseline read order remains declaration order; target is still
  read twice (index pass plus existing checks pass) and baseline once, so the
  total read model remains 2N + N_b, with 2 document reads on a completed
  baseline. No third target read is added and no count pre-pass is added.
- Deep failure rows match return code 1, empty stdout, the same final
  exception type/message and no error envelope. Traceback frames and line
  numbers necessarily differ between routes, and the detached exception drops
  any chained cause; those stderr differences are disclosed and are not part
  of the byte-parity contract.
- Projection calls are a re-derived counter, not behavior:
  `ProjectionCalls = readable_target_members + matched_target_ids_whose_baseline_manifest_parsed`.
  For identical 4 members it is 8, baseline-missing 4 members 7, the 250
  identical and baseline-missing cells remain 500 and 499, and the 1,000
  identical cell remains 2,000. The edge added, removed, document-error and
  absent rows become 1 (previously 0) because the target token is built from
  the first target parse before matches are known; target-invalid remains 1;
  two-to-one and reordered remain 4; format-only, metadata-change and
  four-object remain 2; baseline-missing edge remains 1. The aligned deep
  failure row counts 2 target attempts (deep failure caught/deferred plus the
  other target token) and no baseline projection; the reversed row counts 3
  (two target tokens plus the good baseline projection reached first),
  against the delivered base's 1 in each row. Failures still produce identical
  empty stdout, exit 1, exception type/message and no envelope.
- The scale harness stage trace changes on the baseline route only: the
  delivered eight-mark list already had the second `core` mark for the baseline
  document read, and the target index pass now adds the existing `stream` mark
  between `core` and `graph`, making nine marks `core, stream, graph, check,
  state, core, projection, before_emit, after_emit`.
  `tests/test_scale_memory.py::_full_set_stages` and its stage count comment
  are updated to pin that trace; non-baseline routes keep their eight marks.
- No new public API, dataclass export, field on `_MemberIndex`, flag, cap,
  refusal, exit, error text, timeout, schema, cache, adapter, database, budget
  or P7 change is introduced. Non-baseline routes collect no target tokens.
- The 1,000 heavy completion remains under the existing 300 s deadline and
  2,441.4 MiB address-space ceiling; no 300 MiB, 2.5x or admission claim is
  extended.

## 5. Alternatives

- **A, chosen.** Target compact tokens from the first index parse, baseline
  unchanged streamed, one comparison body with full-model adapters. Measured
  99.01% heavy-1,000 cut and 97.97% heavy-250 cut with exact output bytes and
  lower wall time.
- **B, delivered full target model.** Keep `_loaded` for the target. This is
  the current measured residual; it keeps the full target payload and is
  rejected by the measured material threshold.
- **C, exact projection data.** Keep full `_by_key` data per target instead of
  digests. Measured only 0.51% and 0.34% cuts on heavy 250 and 1,000; rejected.
- **D, add fields to `_MemberIndex` or change shared index for all routes.**
  Rejected: it would charge token retention or serializer work to validate,
  plain report, impact and graph; the private baseline-route side map keeps
  those routes unchanged.
- **E, cap, refusal, or new public output for rich graphs.** Not admitted. The
  rich 1,000 deadline is recorded as a pre-existing report-phase residual; no
  refusal, flag, cap or exit change is introduced.
- **F, synthesize equality from compact index scalar tuples.** Rejected:
  metadata, values, nested lists and dicts and exact numeric equality would be
  lost; dump-output tokenization uses the actual projection contract.

## 6. Tests and verification plan

The candidate adds `tests/test_report_baseline_target_compact.py` with default
tests and an optional local-only `RUNEVIDENCE_REPORT_TARGET_DIFF_BASE`
differential against `125949b2`:

- token equality proof on bool/int/float, negative zero, exact large integers,
  dict key order, list order, nested numeric equality, tuple/list distinction,
  lone surrogate strings and NaN behavior read from actual Pydantic dump
  output, plus a property test over parsed manifests that `data_a == data_b`
  if and only if `token(data_a) == token(data_b)`, including the shared
  parser NaN object;
- `_token_map` duplicate key first-position/last-value ordering; duplicate-id
  CLI output and direct adapter match;
- target state fields/slots and exception traceback/context/cause detachment;
- added and absent deep-metadata targets do not raise; matched, reversed and
  baseline-missing member deep targets fail at the comparison point with the
  same final exception and no envelope; source-parsed legacy NaN is unchanged
  and pins the dumped value `is math.nan`; lone surrogate metadata on both
  sides and changed sides exits 0; the canonicalizer succeeds at the deepest
  depth the dump accepts for both dict and list nesting;
- counter check (12 reads, 12 parses, 2 documents, 0 full `load_workspace`
  calls, 8 projections for 4 identical members); non-baseline report has 0
  projections;
- direct `report_data`/`baseline_diff` adapters match the compact CLI data and
  keep their parameter lists;
- default golden bytes/SHA for JSON, text, Markdown, strict, added,
  four-object and duplicate fixtures with Windows CRLF normalization and POSIX
  no-CR rejection; optional raw differential across 27 cases (24 raw cells and
  3 failure-order rows).

The candidate updates `tests/test_full_set_decomposition.py` with a
`base_projections` scenario field so the four edge rows and the aligned
failure-order row pin the re-derived head counts while keeping base counts,
and adds the deep baseline-missing member error row to the new module. Existing
full-set, workspace and scale pins that stay valid are not weakened.
`tests/test_scale_memory.py` projection values 500, 499 and 2,000 stay
unchanged by the formula, while its `_full_set_stages` baseline list changes
from eight marks to the nine marks above with the `stream` target-index mark
between `core` and `graph`; the stage count comment and
`tests/scale_vectors.py` docstring record that report-baseline difference.
Delivery requires the full default suite, the public text checker, native CI
on Linux, Windows and macOS, and a count refresh after the new default tests.
The RFC docs PR lands before the feature PR.

## 7. Memory statement and residuals

Heavy 1,000 moves from a 1,401.320 MiB median to 13.930 MiB (99.01% cut) and
heavy 250 from 353.754 MiB to 7.168 MiB (97.97% cut) on this host with
identical output bytes. These are one-host median observations, not bounds.
The remaining 13.930 MiB and 7.168 MiB are measured residuals; no component
split or bound of the remainder is claimed. Option (b) exact data measured
1,396.609 MiB and 351.965 MiB one-run and fails the material threshold.

The supplemental many-object 250 shape (250 members with 240 valid objects
each, no findings) measured 95.688 MiB to 67.430 MiB (29.53% cut) at 2.775 s
to 3.167 s (1.141x) with identical output; it finishes under the 300 s
deadline and leaves a 67.430 MiB residual, no bound claimed.

Rich 1,000 remains a pre-existing report-phase deadline residual: both base
and prototype exceeded the 300 s deadline in the full route (prototype probe
900 s), and plain report without baseline shows the same `_report_data_core`
impact-closure stall on a 10-member rich diagnostic. That residual is
disclosed, not solved here and not claimed as passing.

No cap, refusal, flag, schema, API, timeout, cache, export, adapter, database,
budget or P7 change is made; no admission or 300 MiB / 2.5x claim is extended;
the route remains recorded as a measured residual. P7 and the existing claim
scope are untouched.

## 8. Anchors

Base anchors at `125949b2`:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/_workspace_index.py` `_streamed_indexes` | 194 |
| `src/runevidence/_workspace_index.py` `_index_members` | 213 |
| `src/runevidence/workspace.py` `_indexed_loaded` | 509 |
| `src/runevidence/workspace_consumers.py` `report_data` | 372 |
| `src/runevidence/workspace_consumers.py` `_projection` | 835 |
| `src/runevidence/workspace_consumers.py` `_by_key` | 847 |
| `src/runevidence/workspace_consumers.py` `baseline_diff` | 851 |
| `src/runevidence/rungraph_cli.py` `_report_phases` | 256 |
| `src/runevidence/rungraph_cli.py` `cmd_report` | 414 |

Candidate anchors:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/_workspace_index.py` `_streamed_indexes` | 194 |
| `src/runevidence/_workspace_index.py` `_index_members` | 228 |
| `src/runevidence/workspace.py` `_indexed_loaded_baseline` | 521 |
| `src/runevidence/workspace_consumers.py` `report_data` | 374 |
| `src/runevidence/workspace_consumers.py` `_report_baseline_data` | 400 |
| `src/runevidence/workspace_consumers.py` `_canonical_token_bytes` | 885 |
| `src/runevidence/workspace_consumers.py` `_equality_token` | 950 |
| `src/runevidence/workspace_consumers.py` `_token_map` | 954 |
| `src/runevidence/workspace_consumers.py` `_TargetState` | 961 |
| `src/runevidence/workspace_consumers.py` `_target_state` | 981 |
| `src/runevidence/workspace_consumers.py` `_model_target_states` | 993 |
| `src/runevidence/workspace_consumers.py` `_baseline_diff_core` | 1001 |
| `src/runevidence/workspace_consumers.py` `baseline_diff` | 1112 |
| `src/runevidence/rungraph_cli.py` `_report_baseline_phases` | 262 |
| `src/runevidence/rungraph_cli.py` `cmd_report` | 429 |
| `tests/test_report_baseline_target_compact.py` new module | 1-797 |

## 9. Public documentation amendments

This RFC and the amendments below land in one docs-first PR. The old baseline
RFC keeps its delivered baseline-side design but its target-side statements
are superseded by this RFC; the feature PR follows only after the docs PR
merges.

| Document | Range | Amendment |
| --- | --- | --- |
| `docs/report-baseline-target-compact-rfc.md` | new | This RFC. |
| `docs/report-baseline-rfc.md` | status, 2, 3, 6, 7, 8, 9, 11, 12 | Add a superseding note and amend the target-stays-on-`_loaded`, no-target-streaming, no-shared-index-parse and projection-count statements to point at this RFC; keep baseline streaming and its delivered read/parse guarantees. |
| `docs/full-set-decomposition-rfc.md` | 3.6 and 12.4 | Rewrite the target-stays-live and route-keeps-full-model residual tense to the specified compact target state, keeping the 2N + N_b read count and the residual label without a claim extension. |
| `docs/rungraph-workspace.md` | 364-365 | Replace the full-model residual sentence with the specified target-side compact state, the measured residual label and no new claim. |
| `docs/scale-measurement.md` | 470-473 | State that the target side is specified to use compact equality tokens, keep the route as measured residual without extending the claim. |

## 10. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Deferred target serialization exception changes failure timing or leaks a model | Store the exception outside the read/parse catch, detach traceback/context/cause, re-raise only at matched-target and baseline-missing projection points; added/absent tests and traceback detachment test. |
| Token canonicalization disagrees with Python dump equality | Exact rational numeric encoding, key-order normalization, list-order preservation, shared parser NaN fixed tag, `surrogatepass` for lone surrogates, separate tuple tag, property test over parsed manifests and deepest-dump-depth tests. |
| Duplicate object ids change added/removed/changed order | Reuse `_by_key` first-key-position/last-value semantics in `_token_map`; duplicate-id unit and CLI/direct tests. |
| Shared index routes pay token cost or change trace | Optional side map default `None`; no `_MemberIndex` field; baseline-route-only loader; non-baseline projection-zero test. |
| Projection counters or phase trace silently drift | Re-derive formula, explicit base/head scenario fields, updated `_full_set_stages` baseline list with the `stream` mark, stage count comment and documented failure-order counter changes; full-set baseline rows and no output bytes changed. |
| Rich fixtures fail the 300 s deadline | Record the pre-existing rich report-phase timeout honestly; do not claim rich as passing or add a cap/flag. |
| Memory saving read as admission or bound | Label every figure measured one-host, keep residual label and no-claim scope; option (b) and rich timeout disclosed. |

## 11. Delivery order and acceptance

1. The docs-first PR lands this RFC and the section 9 amendments and is green
   on all required CI checks.
2. The feature PR carries the target indexed load, side map, canonical token
   map, deferred exception handling, one comparison body with full-model
   adapters, updated full-set projection pins and the new test module.
3. Delivery requires the full default suite, counts refresh, public text
   checker on the RFC and new tests, and native CI green on Linux, Windows and
   macOS. Shihaab Alam is the only author and committer, and no tool/AI name
   appears in commits, PR titles or PR bodies.
4. No cap, refusal, flag, schema, API, exit, timeout, budget or P7 change; no
   admission or 300 MiB / 2.5x claim extension; the route remains a measured
   residual.
