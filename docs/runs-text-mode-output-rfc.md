# Workspace `runs` text-mode output RFC

Status: design proposal, documentation only. Superseding note (2026-12-19):
single-manifest legacy matrix JSON streaming is specified by
[`docs/run-matrix-json-streamed-rfc.md`](run-matrix-json-streamed-rfc.md);
the legacy matrix residual in section 9 is amended by that RFC.
Single-manifest `runevidence runs` text large-scalar serialization and
`format_runs` are specified by
[`docs/runs-text-bounded-prefix-rfc.md`](runs-text-bounded-prefix-rfc.md);
the single-manifest text non-goal and residual statements below are amended
by that RFC. Nothing in
this document changes
source, test, schema, adapter, database, release or authority. It is written
against merged `main` at `35c64ffd0ebfd3763472978eeb0bb7df1edf18f6`
(`35c64ffd`, FlagMark `0.2.0a2` plus the merged runs JSON streaming and matrix
cell streaming units). Implementation candidate measurements were taken on one
Linux host to check byte identity, ordering, read traces and memory terms;
every measured figure is labelled and none is a bound. No public flag, cap,
refusal, schema field, public API or budget change is proposed.

P7 and the existing budgets, caps, refusals and the four-family 300 MiB or 2.5x
claim are untouched.

## 1. Scope and non-goals

In scope is the workspace `runs` text output route only:

- `rungraph runs` without `--json` through
  `src/runevidence/rungraph_cli.py::cmd_runs`;
- `flagmark workspace runs` without `--json`, which delegates to the same
  workspace command with its arguments unchanged;
- the `--metadata`, `--summaries` and `--member` options on that text route.

The delivered text route first calls
`src/runevidence/workspace_consumers.py::_runs_streamed`, which returns an
envelope with every matching run row retained in one list. `cmd_runs` then
prints the `Runs (N):` header and loops over the rows, calling `_report_text`
for each displayed field. On metadata-heavy workspaces the retained rows alias
every member's full `run.metadata` dictionary, and the retained rows also keep
`run.params` aliases, `run.conditions` copies and whitelisted `run.summaries`
copies. The printed field lines are truncated to 240 or 80 characters plus
`...`, so almost all of the retained payload is never printed.

The chosen design keeps the text output byte-identical and changes only how
the workspace text route holds and emits its rows:

1. One private streaming path,
   `src/runevidence/workspace_consumers.py::_runs_text_stream`, reads and
   parses members in declaration order through the existing
   `_streamed_manifests` seam. It swallows the same
   `(ManifestLoadError, OSError, ValueError)` failures, filters a known
   `--member` after parse, reads all N members and parses all N members once.
2. During each member's pass it builds that member's rows with
   `inventory_rows`, renders each row to its exact delivered text lines with
   the shared `_run_text_lines` helper and the existing `_report_text` limits
   and formatting rules, and releases the row and payload references before
   moving to the next member.
3. It retains only the stable `(member, run)` key and rendered lines for each
   row, sorts those entries stably by `(member, run)`, and writes the
   `Runs (N):` header and sorted lines only after all members have been read,
   parsed and rendered.
4. Unknown `--member` on the text route still drains all N members with no
   output through the existing `_runs_streamed` call and then prints the
   existing `rungraph-error` envelope with exit code 2.
5. `_report_text` is defined once in `workspace_consumers` and imported into
   `rungraph_cli` under the same private name, so report text and runs text
   share one implementation and the row line formatting is not copied.

Non-goals and explicit scope limits:

- Single-manifest `runevidence runs` text output and `format_runs` are
  unchanged by this workspace text RFC; their large-scalar serialization is
  specified by
  [`docs/runs-text-bounded-prefix-rfc.md`](runs-text-bounded-prefix-rfc.md).
  That route still keeps its loaded `Manifest`, loaded source and row list,
  which remains a named residual.
- Workspace `runs --json`, `runs_data`, `_runs_streamed`, `_runs_envelope`,
  `_runs_json_rows`, `_runs_json_stream`, `inventory_rows` and the layout
  helper `_write_runs_json_document` keep their signatures, returns and
  behavior. Matrix JSON, matrix text and public direct APIs remain unchanged.
- No new public behavior, flag, cap, refusal, exit code, schema field, adapter,
  database change, count pre-pass or output change is added.
- Declaration-order reads stay declaration-order. The text route does not
  adopt the sorted member read order used by the workspace JSON stream.
- No bound is asserted by the probe or tests, and no memory, wall-time,
  output-size or per-member cap is added.

## 2. Measured evidence

### 2.1 Initial text-route base measurement

A fresh-child measurement on merged `main` `35c64ffd` used the original
runmeta fixtures (250 and 1,000 members, 59,000-byte member manifests, 7,200
`{"i": 0}` dictionaries in the `runs[0].metadata["rows"]` list). Each child
ran one CLI operation with tracemalloc off, Linux `VmHWM` reset through
`/proc/self/clear_refs` after preparation, a post-reset baseline read, and a
`RLIMIT_AS` ceiling of 2,500,000 KiB. No case hit the ceiling. Each figure is
one post-reset `VmHWM` delta on one host and is not a bound.

- `runmeta-250` text `--metadata`: baseline 37,032 KiB, peak 393,780 KiB, delta
  348.3867 MiB, 2.673 s, output 74,762 B,
  sha256 `44cb81b599f62ffa5eb63b0b42a082ecfa2579973575e24a51a3ad2f58d7ca26`,
  250 reads, 250 parses, 0 loads, exit 0.
- `runmeta-1000` text `--metadata`: baseline 37,244 KiB, peak 1,458,828 KiB,
  delta 1,388.2656 MiB, 19.229 s, output 299,013 B,
  sha256 `acd3dbe9bbc1a36cde0804f0507e87db066dbc8f1e10e4d564a4594a819a2130`,
  1,000 reads, 1,000 parses, 0 loads, exit 0.
- `runmeta-250` text plain: delta 4.1719 MiB, 1.476 s, output 10,262 B,
  sha256 `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df`.
- `runmeta-1000` text plain: delta 5.3984 MiB, 6.285 s, output 41,013 B,
  sha256 `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625`.
- `runmeta-250` text `--summaries`: delta 4.2070 MiB, 1.350 s, output 10,262 B,
  sha256 `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df`.
- `runmeta-1000` text `--summaries`: delta 5.3984 MiB, 6.301 s, output 41,013
  B, sha256
  `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625`.

All metadata lines are truncated to 257 bytes total:
`    metadata: ` plus the first 240 characters of
`json.dumps(run.metadata, ensure_ascii=True)` plus `...`. No full metadata
payload is printed, yet the base delta is about 83 times the plain text delta
at 250 members and about 256 times the plain text delta at 1,000 members.

These base figures supersede the earlier queue note that text-mode alias
retention had no measured figure. They also confirm that the retained rows in
`_runs_streamed` dominate: the Python row list aliases every member's
`run.metadata` and keeps params, conditions copies and summaries copies alive
across all later members.

### 2.2 Fresh base and implementation candidate measurements

A second fresh-child probe compared merged `main` `35c64ffd` (base) with the
implementation candidate on the same host, with the same reset steps,
tracemalloc off, the same 2,500,000 KiB address-space ceiling and source-root
verification for each child. Every base and implementation candidate pair wrote
identical output bytes and the same sha256. Every reset gap was 0 KiB. Every
row had `N` reads, `N` parses, 0 `load_manifest` calls, exit 0. The runmeta
payload hashes match the initial base measurement above. All numbers are
one-run figures on one host and not bounds.

Shapes:

- `runmeta-250`, `runmeta-1000`: the original 59,000-byte run metadata shape
  with 7,200 `{"i": 0}` dictionaries in `runs[0].metadata["rows"]`; commands
  were plain, `--metadata` and `--summaries`.
- `canonical-params-250`, `canonical-params-1000`: canonical payload fixtures
  from `tests/scale_vectors.py::build_row_route_payload` with one 131,072-byte
  string payload in `params`; command was plain text.
- `canonical-conditions-250`, `canonical-conditions-1000`: the same builder
  with the 131,072-byte payload in `conditions`; command was plain text.
- `canonical-summaries-250`, `canonical-summaries-1000`: the same builder with
  the 131,072-byte payload in the whitelisted `metadata.mlflow` summary;
  command was `--summaries`.

| Shape | Route | Source | Baseline KiB | Peak KiB | Delta MiB | Seconds | Output bytes | SHA-256 | Reads/Parses/Loads | Exit |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| runmeta-250 | `--metadata` | base `35c64ffd` | 37,220 | 393,940 | 348.359 | 3.30 | 74,762 | `44cb81b599f62ffa5eb63b0b42a082ecfa2579973575e24a51a3ad2f58d7ca26` | 250/250/0 | 0 |
| runmeta-250 | `--metadata` | prototype | 37,256 | 41,644 | 4.285 | 1.57 | 74,762 | `44cb81b599f62ffa5eb63b0b42a082ecfa2579973575e24a51a3ad2f58d7ca26` | 250/250/0 | 0 |
| runmeta-250 | plain | base `35c64ffd` | 37,140 | 41,472 | 4.230 | 1.63 | 10,262 | `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df` | 250/250/0 | 0 |
| runmeta-250 | plain | prototype | 37,144 | 41,640 | 4.391 | 1.41 | 10,262 | `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df` | 250/250/0 | 0 |
| runmeta-250 | `--summaries` | base `35c64ffd` | 37,240 | 41,572 | 4.230 | 1.56 | 10,262 | `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df` | 250/250/0 | 0 |
| runmeta-250 | `--summaries` | prototype | 37,116 | 41,532 | 4.312 | 1.45 | 10,262 | `4d8637cb84ca1fc166f2e400bd36bb1454a97e34097ab2b63796cccfd5eaa6df` | 250/250/0 | 0 |
| runmeta-1000 | `--metadata` | base `35c64ffd` | 37,196 | 1,458,752 | 1,388.238 | 30.90 | 299,013 | `acd3dbe9bbc1a36cde0804f0507e87db066dbc8f1e10e4d564a4594a819a2130` | 1000/1000/0 | 0 |
| runmeta-1000 | `--metadata` | prototype | 36,976 | 42,684 | 5.574 | 14.60 | 299,013 | `acd3dbe9bbc1a36cde0804f0507e87db066dbc8f1e10e4d564a4594a819a2130` | 1000/1000/0 | 0 |
| runmeta-1000 | plain | base `35c64ffd` | 37,136 | 42,700 | 5.434 | 12.14 | 41,013 | `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625` | 1000/1000/0 | 0 |
| runmeta-1000 | plain | prototype | 37,216 | 42,684 | 5.340 | 9.43 | 41,013 | `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625` | 1000/1000/0 | 0 |
| runmeta-1000 | `--summaries` | base `35c64ffd` | 37,196 | 42,760 | 5.434 | 10.64 | 41,013 | `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625` | 1000/1000/0 | 0 |
| runmeta-1000 | `--summaries` | prototype | 37,128 | 42,596 | 5.340 | 10.88 | 41,013 | `dbe715e5c64a3a315de17d141191905a573785cde5c3a5d8fadbe9265b1ef625` | 1000/1000/0 | 0 |
| canonical-params-250 | plain | base `35c64ffd` | 37,212 | 70,496 | 32.504 | 0.54 | 74,262 | `317b1056c5c6d81aa346804d5581c5904f531c0d77968aa00043a54dd0880d12` | 250/250/0 | 0 |
| canonical-params-250 | plain | prototype | 36,952 | 38,524 | 1.535 | 0.10 | 74,262 | `317b1056c5c6d81aa346804d5581c5904f531c0d77968aa00043a54dd0880d12` | 250/250/0 | 0 |
| canonical-params-1000 | plain | base `35c64ffd` | 37,272 | 168,596 | 128.246 | 1.02 | 297,013 | `54d57c6c668315bf4ceba0c9b03dd1652a584243736d8c1970127849668758b5` | 1000/1000/0 | 0 |
| canonical-params-1000 | plain | prototype | 37,168 | 40,812 | 3.559 | 0.49 | 297,013 | `54d57c6c668315bf4ceba0c9b03dd1652a584243736d8c1970127849668758b5` | 1000/1000/0 | 0 |
| canonical-conditions-250 | plain | base `35c64ffd` | 37,136 | 70,284 | 32.371 | 0.29 | 75,262 | `fc0814fc068e497f628e902ad3c7898427a30877101d77313820c4befa01f841` | 250/250/0 | 0 |
| canonical-conditions-250 | plain | prototype | 37,152 | 38,740 | 1.551 | 0.13 | 75,262 | `fc0814fc068e497f628e902ad3c7898427a30877101d77313820c4befa01f841` | 250/250/0 | 0 |
| canonical-conditions-1000 | plain | base `35c64ffd` | 37,136 | 168,588 | 128.371 | 1.01 | 301,013 | `d074cdaa6e236a079b5961c5913e9611d4c08c373cf37d2076df00a3cf63f705` | 1000/1000/0 | 0 |
| canonical-conditions-1000 | plain | prototype | 37,128 | 40,772 | 3.559 | 0.49 | 301,013 | `d074cdaa6e236a079b5961c5913e9611d4c08c373cf37d2076df00a3cf63f705` | 1000/1000/0 | 0 |
| canonical-summaries-250 | `--summaries` | base `35c64ffd` | 37,008 | 70,396 | 32.605 | 0.30 | 75,012 | `b4f5607a33f894eab69e9a4d2b1deffeb3dcc86cc24d5538f2c01bb4d9356310` | 250/250/0 | 0 |
| canonical-summaries-250 | `--summaries` | prototype | 37,168 | 38,768 | 1.562 | 0.12 | 75,012 | `b4f5607a33f894eab69e9a4d2b1deffeb3dcc86cc24d5538f2c01bb4d9356310` | 250/250/0 | 0 |
| canonical-summaries-1000 | `--summaries` | base `35c64ffd` | 37,128 | 168,572 | 128.363 | 0.88 | 300,013 | `e93b07f2c4a27d034c8dcdd383b4e0b8d4373e8824c6d2e5d515b0ead28094bc` | 1000/1000/0 | 0 |
| canonical-summaries-1000 | `--summaries` | prototype | 37,136 | 40,780 | 3.559 | 0.46 | 300,013 | `e93b07f2c4a27d034c8dcdd383b4e0b8d4373e8824c6d2e5d515b0ead28094bc` | 1000/1000/0 | 0 |

Implementation candidate `--metadata` deltas now sit near their plain and
summaries counterparts: 4.285 MiB at 250 and 5.574 MiB at 1,000 for `runmeta`,
against 4.391 and 5.340 MiB for plain. The payload arms show no per-member
growth:
about 3.559 MiB at 1,000 members for each 131,072-byte payload shape, against
about 128 MiB base. Wall times are one-run observations only; no wall-time
bound or performance claim is made.

### 2.3 Per-row full encode peak in `_report_text`

`_report_text` still builds the full JSON string for a dict or list value (or
the escapable string form for a scalar) before truncating it to 240 or 80
characters plus `...`. That full-encode temporary is per row and independent of
member count, but it is disclosed here rather than hidden:

- A focused tracemalloc probe of one row's `_report_text(..., 240)` call on the
  canonical 131,072-byte `params` payload encoded 131,084 characters and
  observed a 295,521-byte peak (about 0.282 MiB); the whole `_run_text_lines`
  row peak was 295,655 bytes.
- The canonical 131,072-byte `conditions` payload encoded 131,101 characters
  and observed a 295,573-byte peak (about 0.282 MiB); whole-row peak 295,731
  bytes.
- The canonical 131,072-byte `summaries` payload encoded 131,152 characters
  and observed a 295,610-byte peak (about 0.282 MiB).
- The runmeta row metadata encoded 72,010 characters and observed an
  87,743-byte peak (about 0.084 MiB); whole-row peak 87,901 bytes.

These are one-run tracemalloc observations on one host, not bounds. A
truncating JSON encoder that stops near the limit is a separate design and is
out of scope for this unit.

## 3. Alternatives

- **A, chosen.** Byte-identical rendered-line retention for workspace text
  `runs`. Each row is rendered to its delivered lines inside its member pass;
  only count text, `(member, run)` sort keys and rendered lines are retained;
  header and lines are written after all members finish. This preserves
  declaration-order reads, N reads and N parses, one pass, no count pre-pass,
  existing formatting and exit behavior, and removes the cross-member
  params/metadata/conditions/summaries retention and the accumulated row list.
- **B.** Reuse `_runs_json_rows`, which reads and parses members in sorted
  member-ID order. It would change the text route's declaration-order read and
  parse trace and duplicate or alter the ordering contract; rejected because
  direction A preserves the existing text trace and stable global sort without
  a second pass.
- **C.** Leave the route unchanged and record the residual. It preserves all
  behavior but leaves the measured 348/1,388 MiB text `--metadata` deltas and
  linear per-member growth in place. Rejected because the byte-identical
  rendered-line shape removes the alias term without new public behavior.

## 4. Chosen design

### 4.1 Shared formatting and private text writer

`src/runevidence/workspace_consumers.py::_report_text` holds the existing
`_report_text` implementation unchanged, with the same default limit 200 and
the same `json.dumps(..., ensure_ascii=True)` behavior for dict/list values,
stripped JSON string escapes for scalar values, and `...` suffix when the
escaped text is longer than the limit. `src/runevidence/rungraph_cli.py`
imports it under the same private name so every report and runs text call uses
one definition.

`src/runevidence/workspace_consumers.py::_run_text_lines` is the one place for
one run row's text format. It returns the exact delivered lines in order:

1. `  <member> / <run>` plus ` (<name>)` only when `name` is truthy, followed
   by `: <artifacts> artifacts, <results> results`.
2. `    params: <_report_text(params, 240)>` only when `params` is truthy.
3. `    conditions: <_report_text(conditions, 240)>` only when `conditions is
   not None`; an empty dict prints as `{}`.
4. `    started: <_report_text(started_at, 80)>` only when `started_at` is
   truthy.
5. `    metadata: <_report_text(metadata, 240)>` only when `include_metadata`
   is true, including an empty dict `{}`.
6. `    summaries: <_report_text(summaries, 240)>` only when
   `include_summaries` is true and `row.get("summaries")` is truthy.

`src/runevidence/workspace_consumers.py::_runs_text_stream` is the private
writer used by the non-JSON `cmd_runs` branch:

1. Resolve `stream = sys.stdout if out is None else out` at call time, so the
   text stdout layer is looked up when the helper runs. The optional `out`
   parameter is a private test seam, matching `_runs_json_stream`.
2. Iterate `_streamed_manifests(root, members)` in declaration order. This
   keeps the existing `read_member_manifest` and `parse_manifest_source` seams,
   the `(ManifestLoadError, OSError, ValueError)` swallow tuple, and the
   existing failure-specific read/parse counts. On a failed member, skip it
   with no output and continue.
3. If `member` is set and does not match `item.member.id`, delete the parsed
   model and item and continue. All N members are still read and parsed;
   filtering happens after parse.
4. Bound member pass: build that member's rows with `inventory_rows` using
   the requested `include_metadata` and `include_summaries`; delete the model
   and member item; for each row call `_run_text_lines`, append only
   `((row["member"], row["run"]), lines)` to `entries`, and delete the row;
   then delete the row list before moving to the next member. Each entry holds
   only two strings and the rendered line strings, never a row dictionary,
   params, metadata, conditions, summaries, model or source bytes.
5. After the loop, sort `entries` with the stable key
   `(member, run)` (`entries.sort(key=lambda entry: entry[0])`). Because
   insertion order is member declaration order and each member's rows are in
   manifest declaration order, duplicate `(member, run)` keys keep the same
   relative order as the previous stable sort of the accumulated rows.
6. Write `Runs (<len(entries)>):\n` and each line followed by `\n` to the text
   stream. All writes are `str` writes to the text stdout layer; no code uses
   `sys.stdout.buffer`, `os.write`, manual CRLF or `os.linesep`, so the
   platform text newline translation, including Windows CRLF, is preserved.
   The helper returns `0`.

`src/runevidence/rungraph_cli.py::cmd_runs` keeps the JSON branch unchanged.
It checks an unknown member first for the JSON route, drains all N members
through `_runs_streamed` with no output, and returns the existing error
envelope. The text branch likewise checks an unknown member first, drains all
N members through `_runs_streamed` with no output, and returns the existing
`rungraph-error` envelope with exit code 2, including when `--json` is absent.
For a known member or no member filter, the text branch returns
`_runs_text_stream(...)` directly and does not call `_runs_streamed`.

### 4.2 Output, order, failure and read contracts

Completing runs:

- Output bytes equal the previous text route exactly for every fixture:
  header `Runs (N):`, then run lines in global sorted `(member, run)` order;
  duplicate keys keep declaration stream order; field lines in the order and
  with the truthiness and truncation rules in 4.1; one trailing newline.
- `--metadata` adds metadata lines only; `--summaries` adds whitelisted summary
  lines only; both add metadata then summaries; plain text adds neither.
- Values escape with `ensure_ascii=True`, matching `_report_text`; the run name
  itself is printed by the delivered f-string without additional escaping.
- Empty workspace or no matching runs prints `Runs (0):` with the trailing
  newline; a known member whose manifest fails to parse prints `Runs (0):`
  with exit 0.

Order and counts:

- Members are read and parsed in declaration order (not sorted member-ID
  order). Non-lexicographic declarations therefore show declaration-order read
  and parse traces, while output rows sort globally by `(member, run)`.
- Known `--member` reads and parses all N members and renders only the
  matching member's rows; N reads and N parses stay one pass each.
- Invalid members are swallowed after their parse attempt (N reads, N parse
  attempts). Over-cap members are swallowed before parse (N reads, N-1 parses).
  Missing member manifests fail in the workspace core before reading member
  manifests (0 reads, 0 parses), print the workspace error envelope and exit 2.
- Unknown `--member` drains all N members in declaration order with no output
  bytes, then prints the existing `rungraph-error` envelope, exit 2.
- No count pre-pass and no second read or parse pass is added.

Timing and exception disclosure:

- The previous text route called `_runs_streamed` first (all reads, parses and
  row retention complete), then printed the `Runs (N):` header and printed
  each row's run line before calling `_report_text` for that row's fields. A
  `_report_text` exception on any row therefore left partial output on stdout:
  the header and that row's run line, and possibly earlier fields or rows.
- The new text route reads, parses, renders and sorts every entry before
  writing the first byte. With no different public error text, an exception
  from `_report_text` (or any other unhandled failure before the write step)
  now leaves stdout empty instead of partial, and propagates as before. This
  is a deliberate timing change chosen for the single-output-at-end contract
  and is pinned by tests. Member read/parse failures remain swallowed by the
  existing tuple. Normal completing output is byte-identical.
- The text route keeps the existing CLI broken-pipe handling and does not add
  an explicit flush; no new exit code is introduced. A write failure after
  output begins is outside the byte-identity contract, as for the other
  streamed routes.

### 4.3 Public APIs and structural pins

Unchanged public and private contracts:

- `runs_data(loaded, member=None, *, include_metadata=False,
  include_summaries=False)`, `_runs_streamed(root, members, member=None, *,
  include_metadata=False, include_summaries=False)`, `_runs_envelope(rows,
  member, include_metadata, include_summaries)`, `inventory_rows(manifest, *,
  member="", include_metadata=False, include_summaries=False)`,
  `_runs_json_rows(...)` and `_runs_json_stream(..., out=None)` keep their
  signatures and behavior.
- `_runs_envelope`, `runs_data` and `_runs_streamed` still return eager
  dictionaries with full rows. Direct callers and tests that use `_runs_streamed`
  still see the retaining behavior, and the negative-control release pin
  continues to observe all four payload kinds live across members.
- Workspace JSON and matrix JSON/matrix text routes, public matrix APIs, CLI
  bytes and existing pins are unchanged.

Structural pins in `tests/test_runs_text_streamed.py` and
`tests/test_row_route_streamed_load.py`:

- The new text stream uses `_streamed_manifests`, `inventory_rows` and
  `_run_text_lines` each once; stores no `manifest` in any container; deletes
  `manifest`, `item`, `row` and `rows`; stores only a `(member, run)` tuple of
  row strings and rendered `lines` in each entry; has one stable `sort` call
  whose key reads the entry key; has no `_runs_streamed`, `runs_data`,
  `_runs_envelope`, `dumps` or `print` call; and resolves `sys.stdout` inside
  the function at call time.
- `_run_text_lines` has exactly five `_report_text` calls with limits
  `240, 240, 80, 240, 240`, no `json.dumps` copy, and `rungraph_cli._report_text`
  is the same function object as `workspace_consumers._report_text`.
- `cmd_runs` calls `_load_workspace_core` once, `_runs_streamed` twice (the
  JSON and text unknown-member drains), `_runs_json_stream` once and
  `_runs_text_stream` once; it contains no direct loop formatting,
  `_report_text`, `_run_text_lines`, `print`, `_print_json`,
  `load_workspace`, `read_member_manifest`, `parse_manifest_source` or
  `_streamed_manifests` call.
- `test_runs_text_releases_member_payloads_before_the_next_parse` tracks the
  actual `row["conditions"]` copy and wrapped params, metadata and summaries
  with GC disabled and observes zero live earlier objects at every parse entry
  and an empty live map after the route. The negative control
  `test_runs_streamed_negative_control_detects_retention` runs `_runs_streamed`
  with the same tracking and observes all four kinds retained up to the last
  parse, proving the instrumentation detects retention.
- Read trace tests pin declaration order for default, known member and unknown
  member text routes, N/N counts and failure-specific invalid/over-cap/missing
  counts. Raw byte tests compare the CLI against an in-tree reference using the
  unchanged `_runs_streamed` formatting loop and, when
  `RUNEVIDENCE_RUNS_TEXT_DIFF_BASE` supplies a materialized source tree,
  against base `35c64ffd`; simulated CRLF stdout is checked with platform
  EOL-aware assertions. This optional base variable is not wired in CI.
- Probe golden hashes `44cb81b5...` (250 metadata), `acd3dbe9...` (1,000
  metadata), `4d8637cb...` (plain/summaries 250) and `dbe715e5...` (plain/
  summaries 1,000) are recorded with their full values in section 2. No large
  scale fixture is added to the default test suite for these pins.

## 5. Anchors

Base anchors at `35c64ffd` before this change:

| Anchor | Base line at `35c64ffd` |
| --- | --- |
| `src/runevidence/rungraph_cli.py` `_report_text` | 329 |
| `src/runevidence/rungraph_cli.py` `cmd_runs` | 713 |
| `src/runevidence/workspace_consumers.py` `_streamed_manifests` | 460 |
| `src/runevidence/workspace_consumers.py` `_runs_envelope` | 967 |
| `src/runevidence/workspace_consumers.py` `runs_data` | 984 |
| `src/runevidence/workspace_consumers.py` `_runs_streamed` | 1017 |
| `src/runevidence/workspace_consumers.py` `_runs_json_rows` | 1058 |
| `src/runevidence/workspace_consumers.py` `_runs_json_stream` | 1103 |
| `src/runevidence/run_inventory.py` `inventory_rows` | 44 |
| `src/runevidence/run_inventory.py` `_write_runs_json_document` | 109 |

Implementation candidate anchors in the proposed change:

- `src/runevidence/workspace_consumers.py:1143` `_report_text` (same body,
  moved here and imported by `rungraph_cli`);
- `src/runevidence/workspace_consumers.py:1153` `_run_text_lines`;
- `src/runevidence/workspace_consumers.py:1178` `_runs_text_stream`;
- `src/runevidence/rungraph_cli.py:704` `cmd_runs`;
- `tests/test_runs_text_streamed.py` new module (including the base differential
  entry at :494);
- `tests/test_row_route_streamed_load.py:916` text release pin and :943
  `_runs_streamed` negative control; existing JSON/matrix pins remain.

## 6. Tests and implementation candidate evidence

- New `tests/test_runs_text_streamed.py` covers raw subprocess byte identity
  against the in-tree `_runs_streamed` reference for default, metadata,
  summaries, both, known members, empty workspace, invalid, over-cap, missing
  member workspace error, duplicate sort order, and unknown member; the
  FlagMark `workspace runs` entry point raw bytes; optional base differential
  against `35c64ffd` through `RUNEVIDENCE_RUNS_TEXT_DIFF_BASE` (19 base cases,
  all passed against a materialized `35c64ffd` source tree verified
  byte-identical to `git archive 35c64ffd`); read and parse traces with
  declaration order, N/N counts, known filter reading all N and unknown drain
  then error envelope; failure-specific counts; stable
  duplicate sort order; metadata/summaries/truthiness/truncation/escaping line
  contracts; `_run_text_lines` limits and `_report_text` object identity;
  no-output-before-end and injected `_report_text` exception leaving empty
  stdout in-process and in a subprocess; call-time stdout lookup; simulated
  CRLF stdout raw byte parity; structural no-payload/stable-sort pins; and
  public API signature pins.
- The optional `RUNEVIDENCE_RUNS_TEXT_DIFF_BASE` base differential is not
  wired in CI. It accepts a materialized source tree, which may be a non-git
  directory: the test suite verifies a git commit only when the supplied tree
  has a `.git` directory and otherwise checks only that the expected source
  files exist. The recorded base differential run used a materialized
  `35c64ffd` source tree verified byte-identical to `git archive 35c64ffd`.
- Updated `tests/test_row_route_streamed_load.py` replaces the old
  text-retention negative control with the text release pin and a
  `_runs_streamed` negative control, and updates `cmd_runs` private stream call
  counts while retaining the existing JSON and matrix pins.
- Test counts were recorded under Python 3.12 with source-first `PYTHONPATH`
  listing the implementation candidate's `src`,
  `packages/runevidence-tensorboard/src` and `tests` directories ahead of any
  installed package. The focused module passed 55 tests with
  `RUNEVIDENCE_RUNS_TEXT_DIFF_BASE` set and 36 passed with 19 skipped when the
  base variable was absent. The focused combined run on
  `tests/test_runs_text_streamed.py`, `tests/test_workspace_runs.py`,
  `tests/test_cli_runs.py`, `tests/test_runs_metadata_streamed.py`,
  `tests/test_rungraph_cli.py`, `tests/test_row_route_streamed_load.py` and
  `tests/test_public_text.py` passed 241 tests and skipped 65 base-differential
  arms with both `RUNEVIDENCE_RUNS_TEXT_DIFF_BASE` and
  `RUNEVIDENCE_DIFF_BASE_DB` unset; full-suite and Windows CI checks remain
  implementation-delivery checks.
- Public text checking passed with no findings on this RFC and the changed
  source and test files, and the changed Python files compile cleanly.
- Fresh-child probe evidence was collected with tracemalloc off, post-reset
  `VmHWM`, one operation per child, source-root verification for each child,
  and identical output sha256 values for every completing base and
  implementation candidate pair.
  No probe number is a test assertion or a bound.

## 7. Queued residuals

- **Single-manifest `runevidence runs` text and loaded manifest retention.**
  The legacy single-manifest route still loads and retains its `Manifest`,
  `LoadedManifest.source_bytes` and row list; its text-mode large scalar
  serialization is specified for the single-manifest text route by
  [`docs/runs-text-bounded-prefix-rfc.md`](runs-text-bounded-prefix-rfc.md),
  while workspace runs text mode remains an accepted residual and runs JSON
  large scalar string streaming is specified by
  [`docs/runs-json-large-string-streaming-rfc.md`](runs-json-large-string-streaming-rfc.md).
  A focused probe recorded a 32 MiB dict-value writer peak of 32.003 MiB and
  a list-contained 32 MiB peak of 64.004 MiB; a 32 MiB single-manifest
  metadata delta of 128.379 to 128.395 MiB showed no gain from the runs JSON
  streaming unit. This workspace text RFC proposes no text-mode change here;
  single-manifest runs text bounded-prefix output is specified by
  [`docs/runs-text-bounded-prefix-rfc.md`](runs-text-bounded-prefix-rfc.md).
- **Matrix text mode, public `matrix_data`/`_matrix_streamed` and legacy
  `runevidence matrix`.** Workspace matrix text and the public eager matrix
  APIs still retain full cell lists; legacy `run_matrix.py::metric_matrix` is
  separate, with its JSON route specified by
  [`docs/run-matrix-json-streamed-rfc.md`](run-matrix-json-streamed-rfc.md).
  On streamed dense matrix JSON, rows retention dominates (29.523
  MiB of the 34.000 MiB dense-250x250 CLI delta; sparse-1000x1000 CLI
  1,056.973 to 3.770 MiB; wall time 5.57 to 6.47 s sparse and 0.51 to 0.97 s
  dense, one-run with `latest=False`); latest-specific peak memory is
  unmeasured. No change is proposed here.
- **`graph --detail --format json` and object-dense regime.** Direction A is
  the next queued feasibility candidate for a byte-identical memory reduction
  in graph/view state, with direction C as the documented residual if the
  implementation candidate cannot show material reduction at rich-1,000 with
  identical bytes.
  Direction B (a new output or object cap with refusal and new text/exit 2) is
  not admitted: it would refuse shapes that work today and needs its own
  evidence and public contract. The recorded plain `VmHWM` one-run figures are
  in `docs/scale-measurement.md` (not the single-pass RFC table): heavy-100
  6.727 MiB / 36,166,576 B, heavy-250 7.488 MiB / 90,416,176 B, heavy-1,000
  11.172 MiB / 361,664,176 B, rich-1,000 281.852 MiB / 167,475,176 B and
  near-cap 1,439.309 MiB / 507,914,167 B. Rich-10,000 is a declared cannot-run
  row because fixture construction hits `SessionBuildDeadline` at about
  2.75 GiB arithmetic, not an observed OOM. A cap is not justified by output
  size alone because output size poorly predicts retained memory.
- **`report --baseline`.** The target set stays on the full loaded-object path;
  the baseline side streams. Records cover 2N + N_b reads, whole-object
  equality and 4N versus 3N target-projection rows for four versus three
  objects (not a general target-projection formula). No change is proposed
  here.
- **Per-manifest byte cap before parse.** No parsed byte or component cap is
  added before parse. Manifest `load_manifest` reads are uncapped while
  protected workspace member reads have their existing cap. The earlier
  padded-child evidence rows (150/160 MB children at 321.50/321.45 MiB and
  354.92 MiB) are upstream residual; rows B to E need fresh provenance and
  measurement before use, and none is folded into this unit.
- **Discover coverage gaps.** Test-only gaps remain: the fan refusal lacks a
  `predicted_ref <= 200` assertion, no row makes `L_text` the maximum, exact
  `sys.getsizeof` is not pinned, and Windows/macOS coverage is simulated plus
  CI. No change is proposed here.
- **Docs, qualification counts and other queued items.** Public counts pages
  refresh at implementation delivery, not in this proposal. Row A path
  retention/trie, fingerprint coverage beyond 0.2, tag-filter cache and the
  optional SQLite item remain queued as before; P7 and its budgets are
  untouched.

## 8. No bound and budget statement

No figure in this RFC is a bound. The initial text-route base measurement
(348.3867 MiB at 250 and 1,388.2656 MiB at 1,000), the fresh base and
implementation candidate post-reset `VmHWM` deltas, the output byte counts
and one-run wall times, the `_report_text` tracemalloc peaks, and every
payload-arm measurement are one-run observations on one host and one set of
shapes. The delivered
300 MiB and 2.5x four-family claim in `docs/scale-measurement.md`, P7 budgets,
caps and refusal texts are unchanged and are not extended to this route. No
memory, output, per-member or wall-time bound is added.
