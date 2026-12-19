# Discover and init member-manifest size cap RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at
`9056ba51b4927fa569f6390007e9c4a96eb39efc` (tree
`2ee713cc0773dc35ae4cec98dffc94cbe5c4160c`, FlagMark `0.2.0a2` plus the C0
single-manifest/legacy output units; post-merge main CI `50484681532`
success). It is the Direction B design proposal selected by the direction
review, grown from the verified rows B-E remeasurement and the two-site
feasibility prototype. Measured figures are one-host observations, not
bounds. Security classification: security-adjacent
(caller-controlled manifest path and read controls). No new constant, flag,
environment override, schema field, finding code, exit code, API, budget, P7
change or 300 MiB / 2.5x claim extension is proposed. This RFC closes only the
measured discover/init path; it does not claim a general memory ceiling.

## 1. Summary and scope

Every workspace route already reads member manifests through
`workspace.read_member_manifest`, which uses the protected descriptor-relative
reader and refuses a member manifest larger than
`locator_profiles.MAX_FILE_BYTES = 50 * 1024 * 1024` (52,428,800 bytes). The
discover and init member loop and the `discover --check` check pass instead
call `manifest.load_manifest`, which reads `path.read_bytes()` with no byte
bound. A caller-controlled workspace member manifest above 50 MiB is
therefore accepted by `discover` and written into `rungraph.json` by `init`,
even though every downstream workspace route refuses the same member.

This RFC makes those two discover/init readers agree with that existing
workspace limit by importing the existing `locator_profiles.MAX_FILE_BYTES`
and reapplying it at exactly two call sites:

1. `workspace.discover` per-member `load_manifest` at
   `src/runevidence/workspace.py:1286` (covers `discover`, `init` and the
   FlagMark workspace aliases).
2. `rungraph_cli.cmd_discover --check` `load_manifest` at
   `src/runevidence/rungraph_cli.py:117` (covers a file that grows after
   discovery or `--check` reads a member that discovery did not load; a
   failure there falls into the existing `except Exception: continue`).

No new limit number is invented: 52,428,800 bytes is the same inclusive
boundary every downstream workspace member reader already applies. It is a new
public refusal on discover/init because those routes were previously uncapped,
so this full design gate and a docs-first RFC PR are required. The other 13
direct `load_manifest` call sites, the directory-publication manifest readers,
`parse_manifest_source`, the protected `read_member_manifest` reader,
`load_workspace`, rescan, db-import and db-export remain byte-identical and
keep their existing behavior. In particular, direct single-file routes keep
accepting legal manifests above 50 MiB, including the documented fingerprint
`Kv` 67,108,863 B and `Kb` 93,368,951 B inputs and the delivered "parsing
stays honestly unbounded" contract. Direction A (a shared cap on all
`load_manifest` sites) is parked as a residual and needs its own future
direction memo, RFC and gates because it would change those contracts and the
64 MiB rescan prechecks.

The retained-error row E stays its own separate residual: its manifests are
175,070 and 25,070 bytes, far under the cap, and its peak is retained error
text plus serialization. It is not folded into this unit or its evidence.

## 2. Measured evidence

Rows B-E were re-measured fresh on `9056ba51` before this direction; the
current-main figures were not provisional because post-merge CI `50484681532`
was already green. Fresh current-main three-run medians (absolute `VmHWM` MiB;
both C and D exit 2 with the delivered nested-manifest error for P=1 on base
and prototype):

| Row/route | Median peak MiB | Range | vs recorded | Exit |
| --- | ---: | --- | ---: | ---: |
| C/json, 150,000,079-byte padded child, n=2, P=1 | 324.21 | 323.82-324.26 | +0.84% vs 321.50 | 2 |
| C/init | 324.17 | 324.11-324.19 | +0.85% vs 321.45 | 2 |
| D/json, 160 MiB spaces child (167,772,276 B) | 358.02 | 358.00-358.11 | +0.87% vs 354.92 | 2 |
| D/init | 358.07 | 358.02-358.12 | +0.89% inferred | 2 |
| E_invalid/json (220 invalid manifests) | 1445.90 | 1445.84-1446.46 | +1.48% | 2 |
| E_invalid/init | 1214.73 | 1212.72-1214.89 | +1.50% | 2 |
| E_null/json (220 null-artifact manifests) | 476.39 | 475.48-476.97 | +0.05% | 2 |
| E_null/init | 405.82 | 404.57-405.84 | +0.43% | 2 |

Scratch attribution on current main showed C/D: `load_manifest` 2 calls,
`read_member_manifest` 0 calls, `path.read_bytes` 150,000,191 or 167,772,388
bytes, maximum stage `after_parse_manifest_source` (source bytes plus decoded
padded manifest); C/json, C/init, D/json and D/init all satisfied the fixed
class (a) cap evidence rule. E peaks at `after_print_json` from serialization
of retained error text (486,935,900 / 149,112,700 characters); its reads are
only 38.5 MB / 5.5 MB and it is not cap evidence. Row B (old 319.81 MiB) was
retired as unresolved and is never reused. The read-only inventory found 15
direct `load_manifest` call sites on both bases; `load_manifest` reads
uncapped with `path.read_bytes()` at `manifest.py:400`.

Direction B scratch feasibility on a clean export of `9056ba51` (no tracked
edits) then confirmed:

- **Premise.** Unmodified base discovers and writes a no-nesting workspace
  holding one valid whitespace-padded member at exactly 52,428,800 B and one
  at 52,428,801 B (`discover --json` exit 0 stdout sha `8300d2c2...`, `init`
  exit 0 workspace sha `d2c8a0d3...`). `validate --json` on that workspace exits
  1 and loads 52,428,800 B while refusing 52,428,801 B with the protected
  `is too large` load error (stdout sha `71d44763...`). Direct
  `load_workspace` and the protected reader agree: 800 loads, 801 over-cap.
  The inclusive boundary matches exactly.
- **Two-site bounded read.** A throwaway archive-only patch added optional
  keyword-only `max_bytes` on `load_manifest` (default `None` unchanged) and
  passed `MAX_FILE_BYTES` at the two named sites only. C/D refused peaks
  (3 runs each, post-reset `VmHWM`, tracemalloc off, same harness): C/json
  90.07 MiB (90.06-90.12), C/init 89.97 (89.90-90.09), D/json 90.07
  (90.04-90.10), D/init 90.11 (90.04-90.18); all under 100 MiB (base
  324.21/324.17/358.02/358.07 MiB), exit 2, empty stderr, deterministic
  stdout. A counter child read exactly 52,428,801 bytes (cap + 1) of the child
  manifest in 51 reads (50 x 1,048,576 + 1 x 1), root 112 bytes.
- **Boundary and parity.** 52,428,800 B outputs were byte-identical to base on
  discover text/JSON, discover --check text/JSON, init text/JSON, init
  --dry-run and init --force. For 52,428,801 B, all non-force routes refused
  with existing `manifest_unreadable` framing, member `loads:false`,
  `schema_version:null`, error at member position and exit 2; `init --force`
  kept the delivered behavior and wrote the same workspace as base (over-cap
  member still listed). BOM and invalid UTF-8 bytes counted as raw bytes
  before decode; symlink, loop, not-found, non-regular and OSError parity
  matched base; growth seam read exactly cap+1 bytes and refused; both sites
  independently bounded; duplicate/nested error ordering and preflight
  earlier-error accounting verified; direct validate still accepts padded
  52,428,801 B (exit 0, identical sha); rescan 64 MiB SIZE/LOAD_FAILED split
  unchanged; all 49 fingerprint golden tests passed; redaction parity kept.
- **Suite delta.** Default suite on the patched archive copy failed only one
  allowed default seam test (`test_last_manifest_is_released_before_the_
  duplicate_pass`, monkeypatched one-argument `tracked` wrapper) plus 13
  environment failures that reproduce identically on unmodified base;
  targeted scale `test_discover_last_manifest_release[160]/[180]` failed the
  same seam and its >cap premise, which this design updates as section 6
  records.

## 3. Public behavior: boundary, refusal and exits

- **Boundary.** Count raw bytes on disk before UTF-8 decoding, JSON parsing,
  schema validation or model construction. Whitespace padding, BOM bytes and
  invalid UTF-8 bytes count. Exactly 52,428,800 bytes is accepted;
  52,428,801 bytes or more is refused. The inclusive comparison matches the
  protected reader's `total > limit` behavior.
- **Bounded read mechanism.** `load_manifest(target, *, max_bytes: int | None
  = None)` keeps the exact existing default path when `max_bytes is None`.
  When a limit is supplied, the resolved path follows the existing resolution,
  loop, `is_file`, not-found, non-regular and OSError mapping. The reader
  opens the resolved path in binary mode and reads fixed-size chunks (1 MiB)
  only until at most `max_bytes + 1` bytes have been observed. If retained at
  all, `os.fstat` on that same descriptor is only a non-deciding sizing hint
  clamped to `max_bytes + 1`: it never accepts or refuses a file, and no
  `S_ISREG` refusal is added. Acceptance and refusal follow the bytes
  actually read, so a file that grows or is swapped after a size check
  cannot bypass the cap. If more than `max_bytes` bytes are read, it discards
  the partial buffer and raises the refusal before decode or parse, without
  reading the rest of the file. An accepted read joins the chunks into the
  authoritative `source_bytes` snapshot and releases the chunk list or
  buffer before decoding and parsing, so only one full manifest copy is live
  during parse and the accepted-read peak matches today's `read_bytes`
  behavior. A small-cap seam (`max_bytes=100` in tests) covers fast boundary,
  growth and refusal tests, with at most one real 50 MiB boundary row in
  advisory/scale scope.
- **Refusal identity and text.** Raise the existing
  `Code.manifest_unreadable`, `Severity.error`, with `path=str(path)` and the
  fixed message:

  ```
  manifest 'runevidence.json' is too large
  ```

  The quoted filename is the Python `repr` of the resolved path filename
  (`path.name!r`). That is normally single-quoted, as above; a resolved name
  containing a quote uses Python repr's alternate quoting, and a symlink uses
  the resolved target filename (not the link name). It carries no byte count,
  OS error text or inode data. This matches the protected reader's Python
  `repr` form (`member {id!r}: manifest {manifest!r} is too large`); the
  protected reader keeps its `member <id>: ` prefix because only that layer
  knows the workspace member id, while `load_manifest` owns only the path
  filename. Both use the same `manifest <repr> is too large` suffix and the
  same 50 MiB boundary when the filename matches, and no new finding code is
  introduced.
- **Discover and init results.** A refused member keeps its `DiscoveredMember`
  entry with `loads: false`, `error` set to the refusal message, and
  `schema_version: null`; `result.errors` carries `f"{rel}: {exc}"` at that
  member's position in the folder loop; exit is 2. `discover --json` and text
  use the existing envelope/member/error presentation. `init` without
  `--force` refuses through the existing `discovery` error envelope and writes
  nothing. `init --force` keeps the delivered behavior for unreadable
  members: it writes the workspace with the member still listed when members
  exist, and the RFC pins that output against base. Existing
  `--redact-manifest-path` behavior is unchanged and tested.
- **Ordering with nested/duplicate findings.** A C/D-style nested tree with an
  over-cap child reports the member over-cap error at its member position,
  followed by the existing nested-manifest error (for example
  `["z-padded: manifest 'runevidence.json' is too large", "nested manifest:
  'z-padded' is inside '.'"]`), and the nesting preflight treats it as an
  earlier error. Duplicate/nested ordering tests pin the exact list.

## 4. Interactions and unchanged caps

- **Workspace document cap.** The 16 MiB `rungraph.json` cap and its first
  ordering are unchanged: an oversized workspace document still blocks
  discovery before member cap evaluation.
- **Protected member reads.** `read_member_manifest` and its 50 MiB
  `MAX_FILE_BYTES` descriptor walk, O_NOFOLLOW semantics, stream hash and
  refusal behavior are unchanged; discover does not route through that walk
  because that would change symlink handling.
- **Rescan and direct routes.** Rescan's existing 64 MiB `RESCAN_SIZE` and
  `RESCAN_STAGED_SIZE` prechecks and `SIZE` / `LOAD_FAILED` split stay
  unchanged. `validate`, `fingerprint`, batch, migrate, conditions, assess,
  compare/preflight and every other direct `load_manifest` caller keep
  accepting legal manifests above 50 MiB, including the fingerprint `Kv`/`Kb`
  golden inputs. No direct, directory, db-import, db-export or
  `parse_manifest_source` behavior changes.
- **Nesting and member caps.** The 200 MiB nesting budget, 137.33 MiB
  construction budget, `MAX_MEMBERS`, workspace depth and scan caps are
  unchanged. The preflight counts the new member error as one earlier error.
- **Write-side behavior.** Discover/init never write member manifests; init
  writes only the workspace document, still under its 16 MiB cap. This RFC
  adds no manifest write cap and does not change `save_manifest`,
  `save_workspace` or any writer. `init --force` behavior over an over-cap
  member is pinned unchanged. Any shared read/write manifest cap remains a
  future Direction A decision and is named as a residual, not silently
  changed.
- **Legal-shape compatibility.** Every schema-valid manifest at or below
  52,428,800 bytes remains loadable as before, including the exact boundary.
  A schema-valid member manifest above 52,428,800 bytes found by discover or
  init is now refused on purpose, with no exception for schema version,
  padding or locator style; every downstream workspace route already refused
  that member. The RFC states this scope-specific compatibility change
  plainly in public docs.

## 5. Why this is not a memory guarantee

The cap bounds raw manifest bytes read at the two discover/init sites. It does
not bound decoded model size or direct-route memory: a dense legal manifest
under the cap can still peak far above the cap (the full-set RFC records about
820 MiB arithmetic at the cap), and direct routes remain a measured residual
with no memory ceiling claim. Direction B closes the measured C/D padding
path (about 90 MiB absolute peaks in feasibility) and aligns discover/init
with the existing protected member reader. It does not extend the four-family
300 MiB or 2.5x claim, does not change `PEAK_BUDGET_MB = 300.0`, and adds no
bound assertion.

## 6. Tests and verification plan

- **Boundary and routes.** Real boundary pair at 52,428,800 / 52,428,801 B on
  discover text and JSON, discover --check text and JSON, init text and JSON,
  init --dry-run and init --force. Exactly 52,428,800 accepted byte-identically
  to base on every route; 52,428,801 refused on non-force routes with
  `manifest_unreadable`, fixed message, `loads:false`, schema null, member
  position, exit 2; init --force pinned to base written workspace/stdout.
  Small-cap seam covers fast unit boundary and invalid JSON just under the cap
  yielding the existing parse refusal, invalid bytes over the cap yielding
  size refusal before decode/parse.
- **Bounded read.** Growth-race seam proves at most `max_bytes + 1` bytes are
  read/kept, no stat-only acceptance, and the second `--check` site is
  independently bounded. A seam, tracemalloc probe or code-review pin confirms
  the accepted chunk buffer is released before parse so accepted reads do not
  keep two full manifest copies alive, and confirms the accepted-read peak,
  not only the refusal peak. BOM and invalid UTF-8 raw-byte counting;
  symlink (including an over-cap member reached through a symlink using the
  resolved target filename), resolution loop, not-found, non-regular and
  OSError parity; redaction parity; duplicate/nested error ordering with
  over-cap child and preflight earlier-error accounting.
- **Unchanged routes.** Direct `validate` still accepts a padded
  52,428,801 B manifest with identical output/exit; rescan `SIZE` and
  `LOAD_FAILED` split unchanged; fingerprint `Kv`/`Kb` golden inputs and
  unbounded direct parsing unchanged; workspace 16 MiB behavior and protected
  50 MiB member reader unchanged; legal-fixture audit confirms committed
  accepted fixtures remain at or below the cap.
- **Seams and existing probes.** Update monkeypatch seams
  `tests/test_discover_preflight.py:963-971` and
  `tests/scale_vectors.py:2797,2816` so `tracked` accepts and forwards
  keyword arguments. Move `test_discover_last_manifest_release` under the cap
  to a 40 MiB padded child with thresholds re-measured on the final
  implementation before they are frozen (one feasibility prototype probe gave
  control RSS 75,716 KiB, released 34,752 KiB, difference 40,964 KiB; the
  proposed assertions control > 61,440 KiB, released < 51,200 KiB, difference
  > 25,600 KiB and `last_load_alive false` must be confirmed or re-derived
  after the buffer-release change), and add a separate refusal vector at
  52,428,801 B asserting the refusal fields and counter-based bytes read at
  most 52,428,801 scoped to the over-cap child manifest (not the global total
  including the root manifest, and not a memory assertion). Any C/D-style 160 MiB row is
  record-only and counter-based; no new memory bound or claim.
- **CI scope.** Python 3.10 minimum deps, 3.12/3.14 and Windows/macOS native
  CI; focused discover/validate/rescan/fingerprint tests; docs contract;
  public text checker; counts refresh; full pinned-base suite.

## 7. Rejected alternatives and residuals

- **A shared cap on all `load_manifest` sites.** Parked as its own future
  direction/RFC: it would refuse documented legal fingerprint inputs above
  50 MiB, conflict with the delivered "parsing stays honestly unbounded"
  contract and change the 64 MiB rescan split, needs a measured direct-route
  row and its own write-side coherence decision; the complete inventory is
  preserved in the feasibility artifacts. Not authorized here.
- **Routing discover through `read_member_manifest`.** Rejected: its
  O_NOFOLLOW descriptor walk would change symlink handling for discover and
  init, a separate public behavior change.
- **A new 64 MiB or custom number.** Rejected: the existing 50 MiB protected
  member limit is the same limit every downstream workspace route already
  applies to the same file; adding a second number would create drift.
- **A stat-only check or read-all-then-check.** Rejected: stat alone races
  with growth; reading the whole over-cap file keeps the memory cost. The
  bounded descriptor read stops at cap + 1 and discards.
- **Folding row E or Direction A.** Rejected: E is a retained-error
  serialization residual at small manifest sizes; A is a separate broad
  policy with different contracts.

## 8. Documentation changes and delivery

The docs-first PR adds this RFC and amends the discover/nesting RFC queued
residual pointer and the workspace public limits/discover section to name the
discover/init member-manifest cap and its fixed refusal text. The
implementation PR changes `manifest.py` (optional keyword-only `max_bytes`
bounded branch and fixed refusal helper), `workspace.py` and
`rungraph_cli.py` at the two named sites only, updates the seams and tests
above, refreshes counts, and updates `docs/scale-measurement.md` to present
tense with the delivered feasibility figures and residuals without extending
any claim. No schema, flag, error code, exit code, authority, P7, budget or
other public behavior changes.
