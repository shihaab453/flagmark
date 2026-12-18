# Compact graph and claim-view state for single-pass `graph --detail` JSON (design RFC)

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, cache, export, writer, flag, release or authority. It is
written against merged `main` at
`f7c589156f57cc800a6859453e46701d31c75efd` (`f7c58915`, FlagMark `0.2.0a2`
plus the merged text-mode runs unit). Every measured figure is labelled and
none is a bound. The design gate closes before implementation starts.

## 1. Summary and scope

This RFC designs direction A for the delivered single-pass `graph --detail
--format json` route: compact internal graph and view retention with identical
output bytes and no new public behavior. The route still reads each member
once through the protected read, parses once, builds that member's graph block
and detail rows from the same model, emits the rows incrementally, and keeps
only what the later workspace claim pass can read.

Two internal representation changes are in scope:

1. `src/runevidence/workspace_graph.py::Node`, `Edge` and `Graph` gain
   `slots=True` on their existing dataclasses. Fields, field order, defaults,
   frozen flags and methods are unchanged. Instances no longer carry a
   `__dict__`.
2. `src/runevidence/workspace_consumers.py::_graph_detail_body` retains one
   compact slotted `_DetailClaimView` per member instead of the full retained
   `_MemberIndex` view. The compact view keeps the member's `readable` flag
   and keeps the member's `objects` tuple only when that member id is named by
   a document claim or relationship and the member is readable and not
   ambiguous. All other retained views carry an empty `objects` tuple.

The graph block, detail row emission, claim graph block, provenance conflict
pass, cycle pass, envelope writer, read/parse order and failure paths are
unchanged.

Non-goals and explicit scope limits:

- No public behavior, CLI bytes, exit code, error text, flag, cap, refusal,
  schema field, cache, export, database, adapter, writer or budget change.
- No direction B cap or refusal is admitted. Rich 10,000 stays a declared
  cannot-run row (`SessionBuildDeadline`, about 2.75 GiB arithmetic), not a
  failure and not an admission basis.
- `graph --format dot` with or without `--detail`, and `graph --format json`
  without `--detail`, stay on their delivered paths. `graph_data`,
  `build_graph`, `_build_graph_core`, `_build_member_block`,
  `_build_claim_block`, `_claim_ref_target`, `_claim_ref`,
  `_provenance_conflicts` and `_cycles` keep their signatures and behavior.
- `run_member_checks`, claim-state computation and the reads they perform are
  outside this route on the delivered base and remain outside it. No check
  pass, count pre-pass or second read is added.
- Matrix text and APIs, single-manifest `runs` text, report baseline and the
  remaining graph detail memory floor are residual work, not part of this
  unit. P7 and the existing 300 MiB or 2.5x claims are untouched.

## 2. Measured evidence

All figures below are one-host observations from fresh plain children with
`tracemalloc` off. Each child imported the route modules, reset `VmHWM`
through `/proc/self/clear_refs`, checked the post-reset gap (at most 512 KiB),
ran one operation and read the post-operation `VmHWM`. None is a bound.

### 2.1 Stage 0 component split

The pre-registered feasibility rule first split rich 1,000 into graph and view
retention against parse, model and lookup transients. The full-route baseline
is three runs; the component arms are one-run plain diagnostic sub-operations,
not delivered routes.

| Arm | Runs | Delta MiB | Output bytes | Reads / parses |
| --- | ---: | ---: | ---: | ---: |
| full route | 3 | 280.895 | 167,475,176 | 1000 / 1000 |
| core only | 1 | 2.109 | 0 | 0 / 0 |
| one model | 1 | 2.152 | 0 | 1 / 1 |
| one model and lookup | 1 | 2.141 | 0 | 1 / 1 |
| one member rows | 1 | 2.164 | 0 | 1 / 1 |
| views retained | 1 | 77.051 | 0 | 1000 / 1000 |
| views and graph | 1 | 266.246 | 0 | 1000 / 1000 |
| views, graph and claim pass | 1 | 280.582 | 0 | 1000 / 1000 |

Derived from that session (arithmetic on the measured arms):

- the fixed 25% material threshold is 70.224 MiB of the 280.895 MiB baseline;
- retained views are 74.941 MiB above core;
- the retained graph is 189.195 MiB above views;
- retained graph plus views is 264.137 MiB above core, about 3.76 times the
  threshold;
- post-loop claim, provenance and cycle peak increment is 14.336 MiB;
- one-member parse, model, lookup and row transients are 0.031 to 0.055 MiB
  above core; the full route minus the views-graph-claim arm is 0.312 MiB of
  row emission and tail variation.

The graph and views term is far above the fixed threshold, so the compact
state prototype was built.

### 2.2 Final base and prototype measurements

Three fresh plain children per side per cell in one session on the same host
and absolute fixture paths. Every cell produced matching raw bytes and SHA-256
on both sides.

| Cell | Base median (range) MiB | Prototype median (range) MiB | Cut MiB (%) | Wall base / prototype s | Output bytes | Reads / parses |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| rich 1,000 | 280.797 (280.773-280.828) | 193.801 (193.594-193.922) | 86.996 (30.98%) | 13.094 / 15.337 (1.171x) | 167,475,176 | 1000 / 1000 |
| heavy 100 | 6.258 (6.039-6.258) | 6.363 (6.363-6.375) | -0.105 (-1.69%) | 2.068 / 2.021 (0.977x) | 36,166,576 | 100 / 100 |
| heavy 250 | 7.066 (7.062-7.082) | 7.051 (7.023-7.051) | 0.016 (0.22%) | 5.098 / 5.105 (1.002x) | 90,416,176 | 250 / 250 |
| heavy 1,000 | 10.852 (10.719-10.969) | 9.809 (9.750-9.809) | 1.043 (9.61%) | 25.962 / 21.254 (0.819x) | 361,664,176 | 1000 / 1000 |
| near-cap | 1438.789 (1438.773-1439.012) | 1353.504 (1353.500-1353.504) | 85.285 (5.93%) | 37.877 / 32.961 (0.870x) | 507,914,167 | 2 / 2 |
| claims-rich | 0.191 (0.191-0.191) | 0.199 (0.199-0.199) | -0.008 (-4.08%) | 0.006 / 0.004 | 8,091 | 4 / 4 |
| failed-duplicate | 0.188 (0.188-0.191) | 0.199 (0.199-0.199) | -0.012 (-6.25%) | 0.005 / 0.006 | 4,250 | 5 / 5 |
| read-failure | 52.105 (52.016-52.176) | 52.184 (52.184-52.184) | -0.078 (-0.15%) | 0.062 / 0.055 | 1,931 | 2 / 1 |

Output SHA-256 values for the same cells:

- rich 1,000:
  `4a21425d3ef0ae352eeab4aa7de8c8d38326256dd3180ad49e683d1f5a35a539`
- heavy 100:
  `d89833f70d88e8de1b728fc10ef4cbc6250e07111cf4c173ffd93d98b3e9f1ba`
- heavy 250:
  `de2790c07fb3c0b55428b4c885a440a9f9122baac4f01b565e1dc0080ffcd632`
- heavy 1,000:
  `9f5b32b8f63fd7d327c9c886f834bd1e2da7cecaf9f14e7a3086df59952682ce`
- near-cap:
  `f2b3e83e6e2fbd3dc8ac901d4a815b2460c5dc9bb3599beed9db52e2e526c39a`
- claims-rich:
  `4a66abbe75088e63f61cdf2c9577708e4b7c4d66aefed29958c0b72f7b19658e`
- failed-duplicate:
  `ee79f09a8055a418a47f7c019aaa64d06987851593964d81dcc2ee9f8d3de979`
- read-failure:
  `45d5756376dbd0c01ea30d3ce5656f591c8007fe0560003a63252432914e6d78`

A separate one-run lead confirmation on the same fixture measured base 279.586
MiB at 13.337 s against prototype 193.754 MiB at 14.491 s, a 85.832 MiB cut
(30.70%) at 1.087x wall time, with the same 167,475,176 output bytes and
SHA-256 `4a21425d...`.

The fixed rule is met: the rich 1,000 cut is 30.98% (at least 25%); the
prototype median is 16.797 MiB below the 210.598 MiB limit; heavy 100/250/1,000
do not regress beyond the 2 MiB or 5% allowance; passing-shape wall ratios are
at most 1.171x (at most 1.25x). Near-cap is record-only because its one-member
parse, model and lookup transient dominates; its 5.93% reduction is not a
passing criterion. Rich 10,000 is declared cannot-run and was not attempted.

### 2.3 Parity evidence

A raw subprocess differential against archived base `f7c58915` passed all 18
detail and failure cells and all 9 dot and non-detail cells:

- detail cells: basic6, claims-rich, claims-rich with
  `--fail-on-unresolved`, failed-duplicate, read-failure, zero-byte refusal,
  heavy 100, heavy 250, heavy 1,000, rich 1,000, near-cap,
  basic6-digest-second-read-inert and basic6-mutated-after-first-read.
- failure cells: midstream runtime failure (partial 1,553 B, exit 1),
  midstream `WorkspaceError` (partial 82 B, exit 1), capped stdout write
  (partial 16,384 B, exit 120), capped stdout flush (partial 600 B, exit 120)
  and broken pipe (4,096 B captured, SIGPIPE `-13`, empty stderr).
- dot and non-detail cells: basic6 JSON, dot, dot with `--detail`, JSON with
  `--fail-on-unresolved`, claims-rich JSON, dot and dot with
  `--fail-on-unresolved`, failed-duplicate dot and heavy 100 dot.

Normal cells matched raw stdout and stderr bytes, exit codes, ordered
read/parse traces including the document read, per-path reads, first-read
digest and SHA-256, parser-source SHA-256, node and edge order, envelope key
order and fixture snapshots. Traces were identical and ordered: basic6 6
reads, 6 parses, 1 document; claims-rich 4/4/1; failed-duplicate 5/5/1;
read-failure 2 reads and 1 parse; heavy 100/250/1,000 and rich 1,000 at
100/250/1000/1000; near-cap 2/2. The inert second-read digest hook never
fired on either side. The first-read mutation hook changed the file after the
first read on both sides, both emitted the same 9,842 pre-mutation bytes with
one read per member, and both snapshots changed identically.

A Python audit hook recorded identical `open` event lists under the fixture
root on both sides (basic6 7 events, claims-rich 5, failed-duplicate 6,
read-failure 3), so the compact view adds no file open.

Raw stderr equality holds on all non-injected cells and broken pipe. The four
injected or capped exception cells match partial stdout raw bytes, exit code,
exception type and message, traceback presence and absence of an error
envelope. Their raw traceback strings differ only because the archived base and
prototype live at different source paths and the prototype added helper lines.

Focused scratch runs against the candidate source gave 31 passed and 17
skipped for `tests/test_workspace_graph.py` plus `tests/test_single_pass_detail.py`
(the skipped arm is the unset pinned base environment, covered by the direct
`f7c58915` differential), 30 passed and 69 skipped for
`tests/test_full_set_decomposition.py`, and 6 passed and 25 deselected in
70.04 s for the opt-in single-pass scale rows, including the declared rich
10,000 cannot-run row. In the candidate worktree, the new compact-state test
module plus the three existing focused modules gave 165 passed and 7
deselected in 118.00 s with both base environments set.

## 3. Mechanism

### 3.1 Slotted shared graph records

`workspace_graph.py:25-43` at `f7c58915` defines three dataclasses:

- `Node`, frozen, fields `id`, `kind`, `member`, `local`, `status`, `label`;
- `Edge`, frozen, fields `source`, `target`, `relation`, `origin`;
- `Graph`, mutable, fields `nodes`, `edges`, `context`, `cycles`,
  `unresolved`, `invalid_edges`, `ambiguous_members`, plus `outgoing()`.

The only change is `slots=True` on each decorator. Every field name, type,
order, default and frozen property is unchanged. `Graph` still assigns its
existing `cycles` field; no undeclared attribute is written anywhere on these
instances. Production code and the test suite do not rely on an instance
`__dict__` or on weak references to these records. The package `__init__` does
not export these names, and no public API shape changes.

The savings come from replacing one per-instance dictionary plus its key table
with fixed slots on every node, edge and the one graph object. This unit did
not measure a separate ablation splitting the combined 86.996 MiB rich 1,000
cut between the slotted graph records and the compact claim view. The stage 0
views term (74.941 MiB above core) is recorded separately in section 2.1, and
no share of the combined cut is claimed for either change.

### 3.2 Compact claim view

At `f7c58915`, `_graph_detail_body` (`workspace_consumers.py:122`) stores each
full `_MemberIndex` in `views[member_id] = view`. A `_MemberIndex`
(`_workspace_index.py:51`) carries the member's runs, artifacts, results,
evidence, relationships, objects, duplicates, digest, schema, path and
locators. After the member loop, the only consumer of `views` is
`_build_claim_block`, which reads them only through `_claim_ref_target`
(`workspace_graph.py:220`). That function reads `views[ref.member].readable`
and, after the readable and ambiguity checks pass, calls
`views[ref.member].objects` to resolve the local id.

The candidate adds two module-private helpers and one private record in
`workspace_consumers.py`:

- `_DetailClaimView` has exactly `__slots__ = ("readable", "objects")`.
- `_referenced_member_ids(document)` returns every `ref.member` named by a
  document claim's `supports` or `contradicts` entries and by a document
  relationship's `source` or `target`, ignoring claim references and `None`.
- `_claim_view(view, referenced)` returns
  `_DetailClaimView(view.readable, view.objects)` only when the member is
  readable (`view.readable is not None`), not ambiguous (`not view.duplicates`)
  and named in `referenced`; otherwise it returns the same readable flag with
  an empty tuple. The kept `view.objects` is the existing compact tuple of
  `(id, kind)` pairs, not the full view.

In the member loop, `_build_member_block(graph, member_id, view)` still runs
with the full view before retention, so node creation, labels, local lookups,
member relationships, duplicate detection and `graph.ambiguous_members` are
unchanged. The loop then stores `views[member_id] = _claim_view(view,
referenced)`. Row emission still uses the live manifest and its first-match
lookup; the loop still deletes `lookup`, `manifest`, `digest`, `view` and
`node_keys` before reading the next member.

After the loop, `_build_claim_block(graph, document, views)` is unchanged. It
resolves each claim reference through `_claim_ref_target`:

- a claim reference hits the claim branch before reading `views`;
- a member reference outside `views` becomes `unresolved:<member>#<id>`;
- a failed member has `readable is None` and becomes unresolved before its
  objects are read;
- a duplicate or ambiguous member is in `graph.ambiguous_members` and becomes
  unresolved before its objects are read;
- any other referenced member keeps its complete `objects` tuple, which is the
  only field `_resolve_local` needs.

An unreferenced member's `objects` tuple is never read by the claim pass
because `_referenced_member_ids` collects every member id that can reach
`_claim_ref_target`. Its `readable` flag is still retained, so the
`readable is None` check has the same result for every member. No model or
full `_MemberIndex` survives the member loop. `_provenance_conflicts` and
`_cycles` run after the claim block exactly as before and read only the graph.

### 3.3 Unchanged route and public surfaces

`_graph_detail_stream` (`workspace_consumers.py:162` at `f7c58915`, `:196`
with the candidate) still writes the same envelope prefix, calls
`_graph_detail_body`, writes `edges`, `context`, `cycles`, `unresolved` and
`exit_code` with the same `_write_array` helper, flushes at the end and
returns the same exit code. `cmd_graph` (`rungraph_cli.py:297`) and the dot and
non-detail branches are untouched. No public signature, private seam signature
or return shape changes. `_node_detail_from`, `_first_match_lookup`,
`_write_node_rows`, `_write_array` and `graph_data` are unchanged.

## 4. Behavior contract

Completing routes must preserve all of these:

- raw stdout bytes, raw stderr bytes and exit codes for detail JSON, dot, dot
  with `--detail`, non-detail JSON, `--fail-on-unresolved` and every fixture
  shape above;
- node insertion order, edge order, context entries, cycles, unresolved
  entries and envelope key order (`format`, `version`, `detail`, `nodes`,
  `edges`, `context`, `cycles`, `unresolved`, `exit_code`);
- declaration-order single protected read and single parse per member, the
  1000/1000/1 count on rich 1,000 and the failure-specific counts on
  read-failure, failed-duplicate and zero-byte refusal;
- duplicate-member status and ambiguity, failed-member `readable` behavior,
  claim resolution, unresolved nodes, claim at-risk state and snapshots;
- first-read mutation and inert second-read digest behavior, partial output on
  midstream failure, broken-pipe SIGPIPE and capped-stdout write and flush
  exits;
- no extra file open and no dot or non-detail JSON change.

The only changed observable property is internal object layout: `Node`, `Edge`
and `Graph` instances have no `__dict__` and are not weak-referenceable, and
the retained view objects are private slotted records. This does not alter
field access, dataclass equality, frozen assignment errors, JSON output or any
documented API. It is disclosed as an internal compatibility limit: external
code that reaches into private graph classes and stores dynamic attributes or
weak references to instances would need to change. No shipped module or test
does so.

## 5. Alternatives

- **A, chosen.** Slots on the shared graph records and one minimal slotted
  claim view per member. It targets the measured 264.137 MiB graph and views
  term, leaves read, parse, output, ordering and failure behavior untouched,
  and measured a 30.98% rich 1,000 cut at at most 1.171x wall time.
- **B, not admitted.** Add a cap, refusal or flag for large detail graphs. It
  changes public behavior, adds refusal text and turns rich 10,000 into a
  different outcome; the feasibility gate excluded B and no evidence admits it.
- **C, rejected.** Leave the full `_MemberIndex` views and dataclass instance
  dictionaries in place and record the residual. It preserves behavior but
  leaves the measured graph and views retention in both rich 1,000 and heavy
  shapes, despite the pre-registered material threshold being met.
- **D, rejected.** Drop all claim-pass views and rebuild resolution from
  scratch. It would re-read or duplicate claim resolution logic and risk
  unresolved or duplicate behavior. Keeping `readable` for every member and
  `objects` only for referenced, readable, non-duplicate members is the narrow
  sufficient state.
- **E, rejected.** Replace the graph dataclasses with parallel raw lists or
  tuples. It would touch every graph producer and consumer and widen the parity
  surface; slots on the existing records avoid call-site changes and keep the
  measured combined reduction without an ablation claim.

## 6. Test and verification plan

The candidate adds `tests/test_graph_detail_compact_state.py` with default
tests and an optional base-source differential:

- slot, field-order, field-default, frozen-assignment, `Graph` mutability,
  `Graph.outgoing()` and no-instance-`__dict__` checks for `Node`, `Edge` and
  `Graph`;
- `_DetailClaimView` slot check and `_claim_view` selection for referenced,
  unreferenced, duplicate and failed views, including identity of the kept
  `objects` tuple;
- `_referenced_member_ids` coverage for claim supports and contradicts,
  relationship source and target, claim references and the absence of an
  unreferenced member, with a claim-only readable member, a relationship
  source-only readable member, a relationship target-only readable member and
  an unreferenced member;
- an end-to-end `_graph_detail_body` capture showing only
  `_DetailClaimView` records reach `_build_claim_block`, unreferenced and
  failed duplicate members have empty objects, and referenced, failed and
  duplicate unresolved nodes still resolve as before;
- AST pins that the member loop stores `_claim_view(view, referenced)` in
  `views` and that the claim-pass readers of `views` (`_build_claim_block`,
  `_claim_ref`, `_claim_ref_target`) access only `readable` and `objects`;
- golden bytes and SHA-256 for basic6, claims-rich, claims-rich with
  `--fail-on-unresolved` and failed-duplicate, with Windows text-layer CRLF
  normalized and raw CR rejected on POSIX;
- an optional local-only `RUNEVIDENCE_GRAPH_COMPACT_DIFF_BASE` differential
  against `f7c58915` over detail, dot, dot with `--detail`, non-detail JSON,
  `--fail-on-unresolved`, claims-rich and failed-duplicate cells. CI does not
  materialize `f7c58915` or set this variable, so this arm is not wired into
  CI; delivery relies on the existing default `c699c12` differential and the
  golden values above.

The default suite continues to run the existing pinned `c699c12`
differential in `tests/test_single_pass_detail.py` (raw bytes, stderr, exit,
order, first-read snapshots, reads and parses, mutation, broken pipe, capped
stdout) and the full-set and workspace graph suites. That `c699c12`
differential runs only where `RUNEVIDENCE_DIFF_BASE_FULL_SET` is set; CI sets
it on Linux, Windows and macOS, while local runs skip the base arm when it is
unset. The new `RUNEVIDENCE_GRAPH_COMPACT_DIFF_BASE` (`f7c58915`) arm is local
only and not wired into CI. Delivery requires the full suite, a count refresh
if the test count changes, the public text checker on the RFC and new tests,
and native CI green on Linux, Windows and macOS. The RFC docs PR lands before
the feature PR.

## 7. Memory statement and residuals

The measured rich 1,000 delta moves from a 280.797 MiB median (three runs) to
a 193.801 MiB median (three runs); the single-run reference 281.852 MiB and
the 193.801 MiB result are observations, not bounds. The remaining 193.801 MiB
is still a measured residual; no bound is claimed for it and no component
split of the remainder is claimed. Near-cap moves 1438.789 to 1353.504 MiB and
remains dominated by parse, model and lookup transient, recorded without a
passing claim. Heavy 100 adds 0.105 MiB against base, heavy 250 is flat and
heavy 1,000 falls 1.043 MiB. Claims-rich and failed-duplicate small cells
differ by under 0.012 MiB and read-failure by 0.078 MiB, all record-only
noise.

Residuals outside this unit:

- rich 10,000 detail stays a declared cannot-run `SessionBuildDeadline` row at
  about 2.75 GiB arithmetic;
- near-cap stays a parse/model transient with no cap;
- matrix text and APIs, single-manifest `runs` text, report baseline target
  side and other graph routes keep their recorded residuals;
- no cap, refusal, flag, schema, API, budget or P7 change is introduced.

## 8. Anchors

Base anchors at `f7c58915`:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/workspace_graph.py` `Node` | 26 |
| `src/runevidence/workspace_graph.py` `Edge` | 36 |
| `src/runevidence/workspace_graph.py` `Graph` | 44 |
| `src/runevidence/workspace_graph.py` `_build_member_block` | 124 |
| `src/runevidence/workspace_graph.py` `_build_claim_block` | 187 |
| `src/runevidence/workspace_graph.py` `_claim_ref_target` | 220 |
| `src/runevidence/_workspace_index.py` `_MemberIndex` | 51 |
| `src/runevidence/_workspace_index.py` `_objects_and_duplicates` | 91 |
| `src/runevidence/_workspace_index.py` `_member_index` | 118 |
| `src/runevidence/_workspace_index.py` `_failed_index` | 171 |
| `src/runevidence/workspace_consumers.py` `_graph_detail_body` | 122 |
| `src/runevidence/workspace_consumers.py` `_graph_detail_stream` | 162 |
| `src/runevidence/rungraph_cli.py` `cmd_graph` | 297 |

Candidate anchors:

| Anchor | Line |
| --- | ---: |
| `src/runevidence/workspace_graph.py` `Node`, `Edge`, `Graph` | 26, 36, 44 |
| `src/runevidence/workspace_consumers.py` `_DetailClaimView` | 122 |
| `src/runevidence/workspace_consumers.py` `_referenced_member_ids` | 132 |
| `src/runevidence/workspace_consumers.py` `_claim_view` | 146 |
| `src/runevidence/workspace_consumers.py` `_graph_detail_body` | 155 |
| `src/runevidence/workspace_consumers.py` compact view store | 179 |
| `src/runevidence/workspace_consumers.py` `_graph_detail_stream` | 196 |
| `tests/test_graph_detail_compact_state.py` new module | 1-649 |

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| An unreferenced or failed member's objects are dropped while a claim still needs them | `_referenced_member_ids` collects every member named by claim supports/contradicts and relationship source/target; unit tests isolate claim-only, relationship source-only, relationship target-only, unreferenced, failed and duplicate members, and AST pins restrict claim-pass view reads to `readable` and `objects`. |
| A duplicate member's objects are dropped before ambiguity is recorded | `_build_member_block` runs with the full view and records `graph.ambiguous_members` before retention; `_claim_ref_target` checks ambiguity before reading objects. |
| Dataclass slots change equality, defaults or mutable assignment | Field lists, types, defaults, frozen flags and method bodies stay unchanged; default tests pin fields, field defaults, frozen assignment, `Graph` mutability, `Graph.outgoing()` and no instance `__dict__`; the full suite exercises all graph consumers. |
| An external caller reaches into `Node`/`Edge`/`Graph` via `__dict__` or weak references | Disclosed in section 4; no shipped module, test or documented API does so; the package does not export these classes. |
| Output, ordering or failure drift from the compact view | Existing default pinned-base differential runs in CI; the new module adds golden raw bytes and SHA-256 plus an optional `f7c58915` differential; the feasibility differential covered 27 cells, including mutation, broken pipe and capped stdout. |
| The memory saving is read as a bound or as authorization for a cap | Every figure is labelled measured or derived, the residual rich 1,000 delta is stated, rich 10,000 stays cannot-run, and the scope excludes direction B and every cap or refusal change. |

## 10. Acceptance criteria and delivery

The design gate closes on the reachable panel seats with no unresolved blocker.
Implementation is authorized only after the gate closes and includes only:

1. `slots=True` on `Node`, `Edge` and `Graph` with no other change to those
   classes;
2. `_DetailClaimView`, `_referenced_member_ids`, `_claim_view` and the one
   compact view store in `_graph_detail_body`, with no other route change;
3. `tests/test_graph_detail_compact_state.py` and any focused pin updates the
   changed structure requires, with no loosened existing pins;
4. full suite, counts refresh, public text checker and native CI green;
5. the RFC docs PR merged before the feature PR, with Shihaab Alam as the only
   author and committer and without tool names in commit or PR text.
