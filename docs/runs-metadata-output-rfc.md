# `runs --metadata` output and emitter RFC

Status: design proposal, documentation only. Superseding note (2026-12-19):
runs JSON large scalar string streaming for these two emitters is specified by
[`docs/runs-json-large-string-streaming-rfc.md`](runs-json-large-string-streaming-rfc.md);
the single large scalar token and list-contained newline-replace statements in
sections 4.1, 4.6, 7, 8.3 and 9 are amended by that RFC for the two runs
emitters, while the envelope, indentation, key order, encoding flags and
matrix-route default behavior remain as described. Nothing in this document
changes source, test, schema, adapter, database, release or authority. It is
written against `main` at `54d7d5068d6dbc2c05d2e9e79b894c019d446c06` (`54d7d506`,
FlagMark `0.2.0a2` release). A scratch prototype was measured on one Linux
host to check byte identity and memory behavior; every prototype figure is
labelled and none is a bound. No public text, schema, schema version, adapter,
database, release or authority change is proposed.

None of the figures in this document is a bound. P7 and the existing budgets,
caps, refusals and the four-family 300 MiB or 2.5x claim are untouched.

## 1. Scope and non-goals

In scope are the two JSON run-inventory emitters:

- the workspace emitter, `rungraph runs --json` through
  `src/runevidence/rungraph_cli.py::cmd_runs`, with `--metadata`,
  `--summaries` and `--member`;
- the single-manifest emitter, `runevidence runs --json` through
  `src/runevidence/cli.py::cmd_runs`, with `--metadata` and `--summaries`.

Direction A has two parts:

1. Byte-identical incremental JSON emission for both emitters. The same header
   keys and order, row key order, indentation, escaping, number formatting,
   empty array spelling, separators and exactly one trailing newline are
   written through the text stdout stream.
2. Single-member row retention for the workspace emitter. The workspace route
   reads and parses members in sorted member-ID order, sorts one member's rows
   by run ID, emits that member's rows, releases that member's rows and payload
   references, then reads the next member. The single-manifest emitter streams
   rows only and keeps its one loaded `Manifest`.

Non-goals and explicit scope limits:

- Workspace text output and single-manifest text output are unchanged. The
  workspace text `--metadata` alias retention remains a named residual and no
  count pre-pass is added.
- The single-manifest loaded `Manifest` and its row list are still retained;
  direction A removes only the one whole output string there, not model
  retention.
- No new cap, refusal, flag, schema field, adapter, database behavior, public
  type, public API or budget is added. `runs_data`, `runs_manifest` and
  `format_runs` keep their signatures and behavior.
- Declaration-order read and parse trace parity is dropped for the workspace
  JSON stream. The read/parse trace for existing lexicographic fixtures stays
  equal because declaration order already equals sorted member-ID order there;
  a non-lexicographic fixture now traces sorted member-ID order. N reads and N
  parses remain.
- Byte identity applies to completing runs and pre-byte refusals. It does not
  cover failures after emission starts, including a write or flush failure or
  a serializer error found after the first byte.

## 2. Measured problem and labelled evidence

Current behavior at `54d7d506`:

- Workspace `src/runevidence/rungraph_cli.py:704` calls
  `src/runevidence/workspace_consumers.py:901` `_runs_streamed`, which streams
  member reads and parses through `src/runevidence/workspace_consumers.py:460`
  `_streamed_manifests`, but accumulates every member's rows in one list,
  sorts all rows by `(member, run)`, and returns one envelope from
  `src/runevidence/workspace_consumers.py:851` `_runs_envelope`. `cmd_runs`
  then emits the whole dictionary with
  `src/runevidence/rungraph_cli.py:79` `_print_json`, which calls
  `json.dumps(data, indent=2, sort_keys=False)` and `print`.
- Workspace rows come from `src/runevidence/run_inventory.py:44`
  `inventory_rows`. Each row keeps `run.params` and `run.metadata` by
  reference, a `model_dump(mode="json")` copy of `run.conditions`, and
  optional `summarize_metadata` copies under `summaries` (see
  `src/runevidence/run_inventory.py:11` and `:44`). The stream releases each
  model and source bytes after parsing, but the accumulated rows keep the
  params and metadata aliases, the conditions copies and the summaries copies
  alive across every later member.
- Single-manifest `src/runevidence/cli.py:711` loads one manifest through
  `src/runevidence/cli.py:149` `_load_or_report`, builds `runs_manifest`
  (`src/runevidence/run_inventory.py:87`), and emits one whole string through
  `json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False)` and
  `print`. The loaded `Manifest`, `LoadedManifest.source_bytes` and the row
  list remain live while that whole string exists.

Recorded evidence, with labels:

| Figure | Shape and label | Status |
| --- | --- | --- |
| 921.2 MiB at 250 | `runs --metadata --json`, measured median from the earlier metadata-heavy shape | Record-only historical measurement, not a bound |
| 8.6x multiplier | Emitter output multiplier on a variant | Probe, not a constant and not a bound |
| 7.5x multiplier | Emitter output multiplier on one measured shape | Measured on one shape, not a constant and not a bound |
| 1,059.8 MiB at 1,000 metric names | Matrix cell term with 1,000 distinct metric names | Probe, not a bound |
| 596.03 MiB after JSON emission at 750 members | Matrix cell term | Probe, not a bound |
| 317,075,146 output bytes at 1,000 | `runs --metadata` output on the earlier metadata-heavy shape | One-run figure, not a bound |
| 97.250, 97.426 and 97.805 MiB at 250 | Earlier row-route `params`, `conditions` and `summaries` payload arms | Record-only one-run probe record, not a bound |

The historical figures are prioritization evidence only. The fresh
measurements in section 8 use the canonical `tests/scale_vectors.py` payload
builders at 250 members, a 59,000-byte-per-run string metadata shape at 250
and 1,000 members, and the original 59,000-byte run-metadata shape with 7,200
`{"i": 0}` dicts on `runs[0].metadata` at 250 and 1,000 members. They are
record-only fresh-child numbers, not bounds.

## 3. Alternatives

- **A, chosen.** Byte-identical incremental JSON emission plus single-member
  row retention for workspace `runs`, and incremental output-only streaming for
  single-manifest `runs`. This removes the whole-document `json.dumps` string
  in both emitters and removes the cross-member row retention in the workspace
  emitter while keeping every completing output byte equal to `54d7d506`.
- **B.** Streaming emitter only, keeping the accumulated workspace row list.
  Smaller and byte-identical, but leaves the params/metadata alias,
  conditions-copy and summaries-copy retention open across all members. The
  fresh-child probe shows the emitter term and alias term are separable, and
  direction A closes both for the workspace JSON route.
- **C.** Keep the route record-only and document the residual, with no code.
  Preserves all behavior but leaves both growing terms and the 921.2 MiB
  historical median shape without an emitter or retention change.

Other queued residuals remain separate units: the `matrix` cell term
(1,059.8 MiB at 1,000 distinct metric names and 596.03 MiB at 750 members, both
probes), the `graph --detail --format json` output/object cap and object-dense
regime (direction D), the per-manifest byte cap before parse, `report
--baseline`, rows B to E, and the discover coverage gaps. None is folded into
this unit.

## 4. Chosen design

### 4.1 Shared private writer and separate emitters

Add one private helper,
`src/runevidence/run_inventory.py:109` `_write_runs_json_document`, shared by
the two runs JSON emitters. The caller passes its own scalar encoder for small
header fields, its own incremental chunk encoder for rows and its own header
fields, so each emitter keeps its own encoder flags and envelope separation.
The helper writes `{`, each header field in order as `<json key>`:
`<json value>` with two-space indentation and commas between fields, then
`"runs": [`. Each row is consumed from the caller's incremental chunk iterator
(`JSONEncoder.iterencode(row)`, the chunks whose join is
`json.dumps(row, indent=2)`) and written chunk by chunk. A chunk with no
newline is written directly without copying or replacing it; only a chunk
containing a newline receives the four-space continuation indent after each
newline. No whole-row string and no whole-row indented copy are built. A single
large scalar token is still emitted by the encoder as one chunk, which is an
accepted size limit, not a bound. CPython's list encoder yields a separator
and the encoded item in one chunk, and a list member's chunk contains a
newline, so a list-contained large scalar also takes the newline-replace path
and copies that chunk. This replace copy is disclosed next to the single-token
limit, not fixed in the original proposal: a focused `tracemalloc` probe
measured a 32 MiB dict-value scalar at 32.003 MiB writer peak and the same
string in a list at 64.004 MiB. Amended (2026-12-19): the two runs emitters
opt into bounded large-string streaming as specified by
`docs/runs-json-large-string-streaming-rfc.md`; calls that keep the default
flag, including workspace matrix JSON, retain this token and replace-copy
limit.
Empty rows write `[]`. After the closing bracket the helper writes
`,\n  "exit_code": <json value>`, `\n}\n` and calls `stream.flush()`. Header
scalar values are serialized through the caller's scalar encoder, never
f-strings. Each chunk, chunk iterator and row reference is deleted before the
next row is requested.

The two encoders stay separate:

- Workspace: `src/runevidence/workspace_consumers.py:932`
  `_encode_workspace_runs_json` uses
  `JSONEncoder(ensure_ascii=True, allow_nan=True, indent=2, sort_keys=False)`
  `.encode(value)` for header scalars, and `:937`
  `_encode_workspace_runs_json_chunks` returns `.iterencode(value)` for rows.
  This preserves the existing `src/runevidence/rungraph_cli.py:79`
  `_print_json` defaults: `ensure_ascii=True` and `allow_nan=True`.
- Single-manifest: `src/runevidence/cli.py:716` `_encode_runs_json` uses
  `JSONEncoder(ensure_ascii=True, allow_nan=False, indent=2,
  sort_keys=False)` `.encode(value)` for header scalars, and `:721`
  `_encode_runs_json_chunks` returns `.iterencode(value)` for rows. This
  preserves the existing single-manifest `cmd_runs` flags.

The helper does not unify the encoders and does not choose envelope keys.
A focused test proves the one behavioral encoder difference: the workspace
encoder emits `NaN` for a nonfinite float through both its scalar encoder and
its chunk iterator, while the single-manifest encoder refuses it with
`ValueError` through both paths. Parsed manifests reject nonfinite values, so
CLI byte tests cannot exercise this difference.

Workspace `src/runevidence/workspace_consumers.py:987` `_runs_json_stream`
passes the workspace envelope and both workspace encoders; single-manifest
`src/runevidence/cli.py:726` `_write_runs_json` passes the single-manifest
envelope derived from `runs_manifest` output and both single-manifest
encoders.

Prototype anchors for new private code (current prototype):

- `src/runevidence/run_inventory.py:109` `_write_runs_json_document`
- `src/runevidence/workspace_consumers.py:932`
  `_encode_workspace_runs_json`
- `src/runevidence/workspace_consumers.py:937`
  `_encode_workspace_runs_json_chunks`
- `src/runevidence/workspace_consumers.py:942` `_runs_json_rows`
- `src/runevidence/workspace_consumers.py:987` `_runs_json_stream`
- `src/runevidence/rungraph_cli.py:705` `cmd_runs`
- `src/runevidence/cli.py:716` `_encode_runs_json`
- `src/runevidence/cli.py:721` `_encode_runs_json_chunks`
- `src/runevidence/cli.py:726` `_write_runs_json`
- `src/runevidence/cli.py:744` `cmd_runs`

### 4.2 Workspace ordered read and emission, and the trace change

`src/runevidence/workspace_consumers.py:942` `_runs_json_rows` is a private
generator used only by `_runs_json_stream`:

1. Iterate `sorted(members)` in sorted member-ID order.
2. Initialize `source = None` and `digest = None` for the member, then read
   and parse that member through the same `read_member_manifest` and
   `parse_manifest_source` seams used by
   `src/runevidence/workspace_consumers.py:460` `_streamed_manifests`. Catch
   the same `(ManifestLoadError, OSError, ValueError)` classes, delete
   `source`, `digest` and `item`, and skip that member's rows, preserving
   failed-member swallow behavior and the per-failure read and parse counts.
   Clearing `digest` on every iteration and in the failure branch ensures no
   prior member's digest string survives.
3. If a `--member` filter is set and does not match this member, delete the
   parsed model, source bytes, digest and item and continue to the next member.
   All N members are still read and parsed; only matching members produce rows.
4. Build this member's rows with `inventory_rows`, then delete the model,
   source bytes, digest and item. Sort this member's rows by `run` ID with a
   stable sort. Because members are visited in sorted member-ID order and one
   member is emitted completely before the next, the emitted order is exactly
   the previous global `rows.sort(key=lambda row: (row["member"], row["run"]))`
   order.
5. Yield rows one at a time to the shared writer. After each yield delete the
   row reference; after the last row delete the row list before the generator
   resumes to the next member.

The declaration-order read and parse trace parity is explicitly dropped for
this JSON stream: on an unsorted declaration, reads and parses now occur in
sorted member-ID order, while N reads and N parses stay. The existing
`src/runevidence/workspace_consumers.py:901` `_runs_streamed` remains unchanged
for text mode and direct callers, including its declaration-order
`_streamed_manifests` read/parse order and global row sort. The pre-byte
unknown-member refusal in `cmd_runs` also uses `_runs_streamed` as a no-output
drain, so that refusal keeps declaration-order read/parse behavior and builds
no rows because no member matches the unknown filter.

Tests: `tests/test_runs_metadata_streamed.py:704` pins a non-lexicographic
declaration (`zeta`, `alpha`, `mu`) and asserts the sorted trace
`alpha`, `mu`, `zeta`, sorted output rows, N reads and N parses for both plain
JSON and `--member`. `tests/test_runs_metadata_streamed.py:744` pins full N
reads and parses for unknown-member JSON before the error envelope.
`tests/test_row_route_streamed_load.py:1250` pins the per-member `digest = None`
initialization and the failure-branch `del digest`.

Snapshot behavior under input changes: the workspace document and resolved
member map are loaded once at the start of the route. Member reads now happen
while output is being written, because each member manifest is read and parsed
at its sorted read position and emitted immediately. The time between the
first and last member read therefore depends on how fast the stdout reader
consumes output. No cross-member snapshot guarantee is added or claimed. A
member file changed between reads can still be observed at each member's read
time, which is the existing read-time behavior and local-racer class for the
streamed routes. On a stable tree, output bytes and ordering match
`54d7d506`.

### 4.3 Single-manifest streaming

`src/runevidence/cli.py:744` `cmd_runs` still calls `_load_or_report` and
`runs_manifest`, keeping the one loaded `Manifest`, `LoadedManifest` and row
list. For `--json`, `src/runevidence/cli.py:726` `_write_runs_json` emits the
single-manifest envelope and rows through the shared writer instead of
building one whole `json.dumps(data, indent=2, ensure_ascii=True,
allow_nan=False)` string. Manifest run order is preserved because
`inventory_rows` walks `manifest.runs` in declaration order and this route
does not sort rows. Text mode still calls `format_runs(data)` and is
unchanged.

### 4.4 Envelope and byte contract

Workspace envelope key order is fixed as:

`format`, `version`, `member`, `metadata`, `summaries`, `runs`, `exit_code`.

Values are `"rungraph-runs"`, `"0.1"`, the `--member` value or `null`, the
booleans for `--metadata` and `--summaries`, the row array, and `0`.

Single-manifest envelope key order is fixed as:

`format`, `version`, `manifest`, `metadata`, `summaries`, `runs`, `exit_code`.

Values are `"runevidence-runs-v1"`, `"0.1"`, the manifest path string, the two
booleans, the row array, and `0`.

Row key order is preserved from `inventory_rows`:
`member`, `run`, `name`, `started_at`, `params`, `conditions`, `counts`, then
`metadata` when the flag is set, then `summaries` when the flag is set and the
summaries dictionary is non-empty. `conditions` remains the
`model_dump(mode="json")` object or `null`, and counts keep `artifacts` then
`results`.

Empty rows spell `"runs": []` with no interior newline. Non-empty rows use
the indentation, commas, separators and key order of one whole
`json.dumps(..., indent=2)` call, and every document ends with exactly one
trailing newline. The raw subprocess reference tests in
`tests/test_runs_metadata_streamed.py:432` and `:468` compare head CLI bytes
against a fresh reference child using the public whole-document encoder and
`print`, through the same platform text stdout layer, on Linux and Windows CI.
`tests/test_runs_metadata_streamed.py:496` and `:532` add the FlagMark
workspace and experiment entry points, and `:552` covers a known member whose
manifest fails to parse and emits `"runs": []`. A reconfigured
`newline="\r\n"` child simulation at `tests/test_runs_metadata_streamed.py:586`
checks raw byte parity and platform newline translation on Linux as well as
native Windows CI.

Windows and encoding contract: all writes are `str` writes to the text
stdout layer looked up at call time (`sys.stdout if out is None else out` in
the workspace helper and `stream = sys.stdout` in the single-manifest helper).
No code writes to `sys.stdout.buffer`, calls `os.write`, or inserts manual
CRLF or `os.linesep`. The Windows CI job therefore exercises the platform
`TextIOWrapper` newline translation on both head and reference children, and
raw subprocess byte identity is checked there too. Tests do not rely only on
`capsys` or `StringIO`. Failure prefix and suffix assertions use
`os.linesep.encode()` where they are not raw differential comparisons.

Serialization timing limit: the whole-document encoder used to fail before any
byte for a non-serializable or, with `allow_nan=False`, later NaN row. The
incremental emitter writes the header before serializing the first row, so a
serializer failure on a later row is now a mid-stream failure under section
4.5. This is part of the disclosed partial-output exception; byte identity is
asserted for completing runs and pre-byte refusals.

### 4.5 Unknown member, filter and failure contracts

Unknown member, JSON route:

- `cmd_runs` checks `args.member not in members` before calling
  `_runs_json_stream`. It drains all N members through `_runs_streamed` so the
  full N read and N parse pass happens, emits no prefix byte, then prints the
  existing error envelope through `_error`: format `"rungraph-error"`, version
  `"0.1"`, command `"runs"`, error code `"member"`, message
  `unknown member '<id>'`, `exit_code: 2`, and process exit `2`.
- The text route keeps its existing order and behavior. Known `--member`
  filters still read and parse all N members in both routes; the JSON route
  emits only the matching member's rows. Failed-member swallow behavior and
  failure-specific read/parse counts are unchanged because both JSON and text
  catch the same exceptions at the same read/parse seams. A known member whose
  manifest fails to parse emits `"runs": []` with exit 0.

Completing-run count parity is scoped to runs that complete and to pre-byte
refusals. If a write or flush fails after emission begins, the route aborts and
does not read or parse remaining members; that partial-output case is covered
by the failure contract below, not by N count parity.

Mid-stream failure contract, consistent with
`src/runevidence/workspace_consumers.py:162` `_graph_detail_stream`:

- An unhandled failure after the first byte leaves the partial JSON document
  on stdout, prints the traceback to stderr, appends no error envelope, and
  exits nonzero. The route calls `stream.flush()` explicitly before returning
  so a write or flush failure surfaces inside the route and
  `rungraph_cli.py:1069` or `cli.py:5047` `_broken_pipe` handles
  `BrokenPipeError` write failures.
- `src/runevidence/rungraph_cli.py:705` wraps `_runs_json_stream` in
  `try/except WorkspaceError` and raises
  `RuntimeError("runs stream failed after output began")` from the error. This
  stops `src/runevidence/rungraph_cli.py:1095` `_main`, which catches
  `WorkspaceError` and would append an error envelope after partial bytes,
  from matching a post-byte `WorkspaceError`. Single-manifest
  `src/runevidence/cli.py:5078` `_main` has no `WorkspaceError` handler and
  appends no envelope; a post-byte exception is an ordinary traceback.
- On a POSIX capped-stdout write or flush failure under CPython 3.12 the
  observed process exit is `120` (never `1`) because of the interpreter's
  shutdown flush retry; older CPython and other platforms are only promised a
  nonzero exit. This document makes no single-exit-code assumption across
  platforms or versions.
- Tests: `tests/test_runs_metadata_streamed.py:863` and `:877` inject
  mid-stream runtime and `WorkspaceError` failures; `:933` and `:992` cap
  stdout on POSIX for write and flush failures; `:1070` injects a
  single-manifest mid-stream encoder failure. They assert partial stdout, a
  stderr traceback, no appended envelope, and a nonzero exit. The injected
  uncaught failures assert `returncode == 1` as the CPython uncaught-exception
  expectation; the public contract is only nonzero. The capped-stdout rows
  assert exact `120` only on CPython 3.12 and only a nonzero exit otherwise.
  `tests/test_runs_metadata_streamed.py:772` pins invalid and over-cap member
  swallow with N reads and failure-specific parse counts under `--member`.
- Broken pipe: focused unit tests at
  `tests/test_runs_metadata_streamed.py:1130` and `:1160` inject
  `BrokenPipeError` on write and flush through a custom stream for both
  routes, asserting that the private writers propagate the error and each CLI
  `main` returns its handled broken-pipe exit with stdout closed. Real
  closed-pipe SIGPIPE behavior on POSIX for these two routes and Windows
  broken-pipe and exit-code parity remain named residuals; this document does
  not claim untested parity there.

### 4.6 Release and structural test pin plan

- `_runs_json_rows` initializes `source = None` and `digest = None` for each
  member and deletes `manifest`, `source` bytes, `digest`, `item`, each
  yielded row reference and the member's entire `rows` list before resuming
  for the next member; the failure branch also deletes `source`, `digest` and
  `item`. `_write_runs_json_document` consumes each row from its chunk
  iterator, deletes each chunk after writing it, then deletes the chunk
  iterator and row reference before requesting the next row, and flushes
  explicitly. It never builds a whole-row string or a whole-row indented copy.
  Chunks stay as Python `str` values and are handed to the stdout text layer,
  which transiently encodes them to bytes internally as part of the text
  stream; no whole-output Python `bytes` object and no accumulated document
  string are built. A single large scalar token is still one encoded chunk
  from the caller's encoder, which is an accepted size limit, not a bound on
  the default-flag path. The list-contained scalar replace copy disclosed in
  4.1 is avoided for the two runs emitters by the opt-in streaming in
  `docs/runs-json-large-string-streaming-rfc.md`; the default-flag path
  retains that limit.
- The old alias survival pin
  `tests/test_row_route_streamed_load.py:839` is replaced by
  `tests/test_row_route_streamed_load.py:876`
  `test_runs_json_releases_member_payloads_before_the_next_parse`. The child
  disables GC, wraps each parsed run's `params` and `metadata` in
  weak-referenceable dict subclasses, wraps the actual emitted
  `row["conditions"]` dict copy from `inventory_rows` in a weak-referenceable
  dict subclass and records its weak reference without tracking the model
  itself, and wraps each `summarize_metadata` result in a weak-referenceable
  dict. At every
  subsequent parse entry the child records how many earlier tracked objects of
  each kind are still live. The test asserts every parse entry sees zero live
  earlier params, metadata, conditions and summaries objects, the after-route
  dictionary is empty, and all four kinds were actually tracked.
- Negative control: `tests/test_row_route_streamed_load.py:902`
  `test_runs_json_release_pin_detects_text_route_retention` runs the text
  route, which uses the retaining `_runs_streamed` row list, through the same
  instrumentation and asserts that earlier params, metadata, conditions and
  summaries are all observed live at later parse entries. This proves the
  instrumentation catches real retention and records the text-mode workspace
  residual.
- Existing structural pins are updated deliberately, not loosened:
  `test_runs_stream_keeps_no_manifest_in_a_container` remains for
  `_runs_streamed`; `tests/test_row_route_streamed_load.py:1210` adds the same
  AST checks for `_runs_json_rows` including its `sorted(members)` loop and
  `del manifest`; `:1250` pins the digest initialization and failure cleanup;
  `:1290` pins `del chunk`, `del chunks`, `del row` and the explicit
  `stream.flush()` in `_write_runs_json_document`.
  `test_the_cli_route_calls_the_private_stream` keeps the other four routes,
  and `tests/test_row_route_streamed_load.py:1326`
  `test_cmd_runs_calls_the_private_runs_streams` pins one
  `_load_workspace_core` call, one `_runs_json_stream` call, two
  `_runs_streamed` calls (unknown JSON drain and text path), and no direct
  `load_workspace`, `read_member_manifest`, `parse_manifest_source` or
  `_streamed_manifests` call in `cmd_runs`. The row seam pin still checks
  `_latest_rows` has one call site in `_finalize_rows` and none in
  `_runs_streamed`, `_runs_json_rows` or `_runs_json_stream`.
- Public `runs_data`, `runs_manifest`, `format_runs` and `_runs_streamed`
  signatures and return shapes stay unchanged. All model loading remains
  private inside `workspace_consumers` or `run_inventory`; no public type or
  flag is added and no count pre-pass is added.

## 5. Current anchors at `54d7d506`

| Anchor | Current line at `54d7d506` |
| --- | --- |
| `src/runevidence/rungraph_cli.py:79` `_print_json` | whole workspace document encoder |
| `src/runevidence/rungraph_cli.py:83` `_error` | runs error envelope writer |
| `src/runevidence/rungraph_cli.py:704` `cmd_runs` | workspace runs route |
| `src/runevidence/rungraph_cli.py:1075` `_main` | catches `WorkspaceError` and appends an envelope |
| `src/runevidence/cli.py:711` `cmd_runs` | single-manifest runs route |
| `src/runevidence/cli.py:5045` `_main` | no `WorkspaceError` envelope handler |
| `src/runevidence/run_inventory.py:44` `inventory_rows` | row builder and row key order |
| `src/runevidence/run_inventory.py:87` `runs_manifest` | single-manifest envelope |
| `src/runevidence/run_inventory.py:113` `format_runs` | unchanged text formatter |
| `src/runevidence/workspace_consumers.py:460` `_streamed_manifests` | current declaration-order read/parse generator |
| `src/runevidence/workspace_consumers.py:851` `_runs_envelope` | workspace envelope key order |
| `src/runevidence/workspace_consumers.py:868` `runs_data` | unchanged public eager route |
| `src/runevidence/workspace_consumers.py:901` `_runs_streamed` | unchanged dict-returning text/direct helper |
| `tests/test_row_route_streamed_load.py:839` | replaced alias pin |
| `tests/test_row_route_streamed_load.py:1093` | existing no-manifest AST pin |
| `tests/test_row_route_streamed_load.py:1143` | `cmd_runs` private stream pin |
| `tests/test_scale_memory.py:1354` | record-only `runs-metadata` row |
| `tests/test_scale_memory.py:1380` | record-only payload placement rows |

## 6. Prototype files and tests

Changed in the scratch prototype:

- `src/runevidence/run_inventory.py`: shared private chunked
  `_write_runs_json_document`; existing public functions unchanged.
- `src/runevidence/workspace_consumers.py`: private workspace scalar and
  chunk encoders, `_runs_json_rows`, `_runs_json_stream`; existing
  `_runs_streamed`, `_streamed_manifests`, `runs_data`, `_runs_envelope`
  unchanged.
- `src/runevidence/rungraph_cli.py`: `cmd_runs` chooses streaming JSON and
  guards post-byte `WorkspaceError`; text branch unchanged.
- `src/runevidence/cli.py`: private single-manifest scalar encoder, chunk
  encoder and writer; JSON branch uses the shared writer; text branch
  unchanged.
- `tests/test_row_route_streamed_load.py`: gc-disabled release pin for the
  actual emitted conditions copy replaces the alias pin; text-route negative
  control added; digest and writer structural pins added.
- `tests/test_runs_metadata_streamed.py`: raw subprocess byte identity for
  both emitters and the FlagMark workspace and experiment entry points;
  known failing member `"runs": []`; non-lexicographic read/parse trace;
  unknown-member full N read/parse pre-byte refusal; invalid and over-cap
  member swallow with failure-specific counts; mid-stream runtime and
  `WorkspaceError` guard; POSIX capped-stdout write and flush failures;
  single-manifest mid-stream failure through the chunk encoder seam;
  reconfigured CRLF stdout simulation for raw bytes and failure prefixes;
  encoder-flag difference test; broken-pipe unit tests for write and flush
  failure on both routes.
- `tests/test_experimental_cli_parser_contract.py`: the current CLI byte hash
  pair is updated on purpose for the changed `src/runevidence/cli.py` bytes
  (the same CLI_HASH is checked by `tests/test_cli_adapter_tags.py`).

## 7. Required tests and invariants

1. Raw subprocess stdout bytes, stderr bytes and exit codes equal `54d7d506`
   for both emitters on metadata off/on, summaries off/on, combined flags,
   known member filter, unknown member JSON, unsorted member declarations,
   empty runs, Unicode and escaping, numeric formatting, and legacy
   single-manifest runs cases, plus the FlagMark `workspace runs` and
   `experiment runs` entry points and a known member whose manifest fails to
   parse and emits `"runs": []`. This includes Windows raw subprocess bytes
   through the text stdout layer and the reconfigured CRLF simulation test.
   Text-mode unknown-member behavior is covered by existing workspace runs
   tests and the base-differential `runs-member-unknown` scenario, not by the
   raw JSON byte table.
2. Workspace JSON reads and parses all N members in sorted member-ID order and
   sorts each member's rows by run ID; the non-lexicographic test pins the
   sorted trace and sorted output. Text mode and `_runs_streamed` keep their
   existing declaration-order behavior. Unknown-member JSON performs full N
   reads and N parses, emits no prefix byte, then prints the existing error
   envelope and exits 2. Known `--member` still reads all N and emits only the
   matching member's rows. Failed-member counts and swallowing match
   `54d7d506`.
3. Workspace envelope keys, single-manifest envelope keys, row key order,
   empty `runs: []`, indentation, separators, escaping, numeric formatting,
   one trailing newline and each emitter's encoder flags are preserved.
   Header scalar values go through the caller's scalar encoder; rows go
   through the caller's incremental chunk iterator. The encoders stay
   separate, and the focused encoder test proves workspace `allow_nan=True`
   emits `NaN` while single-manifest `allow_nan=False` refuses it.
4. All writes are text `sys.stdout` writes looked up at call time; no buffer
   writes, `os.write`, manual CRLF or `os.linesep`. The explicit flush exists
   before return. Mid-stream and capped-stdout tests keep partial stdout, a
   stderr traceback, no appended envelope and a nonzero exit; the
   `WorkspaceError` guard turns a post-byte `WorkspaceError` into a
   `RuntimeError`; injected uncaught failures assert exit 1 as the uncaught
   exception expectation while the contract promises only nonzero; capped rows
   assert exact 120 only on CPython 3.12; and no single exit code is asserted
   across platforms or versions. Broken-pipe unit tests cover write and flush
   injection on both routes, while real POSIX closed-pipe behavior for these
   routes and Windows broken-pipe parity remain named residuals.
5. The gc-disabled release pin wraps and tracks the actual emitted
   `row["conditions"]` dict copy and proves no earlier member params, metadata,
   conditions or summaries objects remain live at the next parse entry; the
   text-route negative control proves the same instrumentation observes all
   four kinds retained. Each chunk, chunk iterator and row reference is
   released before the next row is requested, and each member clears its
   digest on entry and on failure. Single-manifest keeps its one loaded
   `Manifest`; only its whole output string is removed. The writer builds no
   whole-row string and no whole-row indented copy, flushes explicitly, and
   has no whole-output Python bytes object or accumulated document string; the
   single large scalar token and list-contained replace copy disclosed in 4.1
   are amended for the two runs emitters by
   `docs/runs-json-large-string-streaming-rfc.md` and remain limits on the
   default-flag path, not bounds.
6. Public `runs_data`, `runs_manifest`, `format_runs` and `_runs_streamed`
   signatures and behavior are unchanged; the structural pins are updated on
   purpose rather than loosened; no public type or flag is added; no text
   output changes; no count pre-pass is added.
7. The queued docs and qualification counts refresh is recorded separately for
   the implementation delivery; this proposal updates no public counts page.

## 8. Prototype measurements and evidence

### 8.1 Tests run in the prototype

- Focused five-file run after all fixes: `tests/test_workspace_runs.py`,
  `tests/test_cli_runs.py`, `tests/test_runs_metadata_streamed.py`,
  `tests/test_row_route_streamed_load.py` and `tests/test_public_text.py`.
  It passed 181 tests and skipped 46 base-differential arms because
  `RUNEVIDENCE_DIFF_BASE_DB` was unset. `tests/test_runs_metadata_streamed.py`
  passed 44 tests, including the encoder, CRLF-simulation and broken-pipe
  tests (`:638`, `:586` and `:1130`/`:1160`). The new release,
  negative-control, digest and writer tests live in
  `tests/test_row_route_streamed_load.py` (`:876`, `:902`, `:1250` and
  `:1290`).
- The base-differential arm of `tests/test_row_route_streamed_load.py` was run
  with base `194ebf4` materialized read-only in a scratch clone and exported
  through `RUNEVIDENCE_DIFF_BASE_DB`. All 72 tests passed. In-tree raw tests
  compare head against an independent whole-document reference child; the
  out-of-tree base `54d7d506` comparison is recorded in 8.2 and 8.3.
- The public text checker exited 0 with no findings on the RFC and changed
  test and source files.
- The full suite and native Windows CI remain implementation pre-merge checks
  for the feature PR/CI; this design proposal does not update qualification
  counts.

### 8.2 Raw byte identity against release base `54d7d506`

Every case ran fresh subprocesses for the scratch prototype and base at the
same absolute fixture path and compared raw stdout bytes, stderr bytes and
exit codes. Each child recorded the imported `runevidence` package file and
verified it under its requested source root; the base child imported from the
base `src` tree and the prototype child from the prototype `src` tree, and the
two roots differed in every case. All 29 cases matched:

| Case | stdout bytes | exit |
| --- | ---: | ---: |
| workspace default | 1,839 | 0 |
| workspace metadata | 2,761 | 0 |
| workspace summaries | 2,530 | 0 |
| workspace metadata and summaries | 3,452 | 0 |
| workspace member filter | 518 | 0 |
| workspace unknown member | 171 | 2 |
| workspace unknown member with flags | 171 | 2 |
| workspace empty runs | 145 | 0 |
| workspace empty member filter | 147 | 0 |
| workspace unsorted declarations, Unicode and numeric | 3,452 | 0 |
| workspace failing member | 884 | 0 |
| workspace known failing member filter | 147 | 0 |
| legacy single-manifest default | 765 | 0 |
| legacy single-manifest metadata | 972 | 0 |
| legacy single-manifest summaries | 898 | 0 |
| legacy single-manifest metadata and summaries | 1,105 | 0 |
| legacy single-manifest empty runs | 214 | 0 |
| FlagMark workspace default | 1,839 | 0 |
| FlagMark workspace metadata | 2,761 | 0 |
| FlagMark workspace summaries | 2,530 | 0 |
| FlagMark workspace metadata and summaries | 3,452 | 0 |
| FlagMark workspace member filter | 518 | 0 |
| FlagMark workspace unknown member | 171 | 2 |
| FlagMark workspace known failing member | 148 | 0 |
| FlagMark experiment default | 765 | 0 |
| FlagMark experiment metadata | 972 | 0 |
| FlagMark experiment summaries | 898 | 0 |
| FlagMark experiment metadata and summaries | 1,105 | 0 |
| FlagMark experiment empty runs | 214 | 0 |

The `workspace failing member` fixture has one invalid member; the known
failing member filter selects it by id and emits `"runs": []` with exit 0.
The FlagMark entry-point bytes are identical to the corresponding direct
workspace and experiment routes on the same fixture.

### 8.3 Fresh-child memory probe against release base `54d7d506`

Apparatus is the delivered `tests/scale_harness.py` fresh-child pattern: one
child per row, parent builds every fixture before any child, one operation per
child, Linux `VmHWM` reset through `/proc/self/clear_refs`, no bound asserted,
and the reported source root verified under the requested source tree. Each
child records the imported package file, with the base child importing from
the base source root and the prototype child from the prototype source root.
Workspace rows carry N reads, N parses and zero `load_manifest` calls, with
exit 0 except the unknown-member refusal's exit 2. Fixtures use
`tests/scale_vectors.py::build_row_route_payload` with 131,072-byte payloads
for the canonical params/conditions/summaries rows, and 59,000-byte per-run
string metadata payloads for the metadata-heavy runs shape (placement
`summaries`, emitted with `--metadata --json`). The original run-metadata
shape is reconstructed as schema 0.3, project `p`/`P`, one run
`{"id":"r","name":"R","metadata":{"rows":[7,200 x {"i":0}]}}`, one result with
`metadata: {}`, padded with whitespace inside the run metadata object to
exactly 59,000 bytes; its document is 9,587 bytes at 250 members and 38,087
bytes at 1,000 members. The additional shapes use the same custom child
apparatus with the same reset and source-root guards:
`single-manifest-metadata` is one `runevidence runs --metadata --json` run with
a 32 MiB dict-value metadata payload (`load_manifest` 1,
`parse_manifest_source` 1, `read_member_manifest` 0, exit 0);
`workspace-member-filter-250` is the metadata-heavy 250 fixture with
`--member m00123 --metadata --json` (250 reads, 250 parses, exit 0);
`workspace-unknown-member-250` is that fixture with `--member nope --json`
(250 reads, 250 parses, exit 2 and the error envelope); `failing-member-250`
is that fixture with `member-00123/runevidence.json` replaced by `{not json`,
emitted with `--metadata --json` (250 reads, 250 parse attempts, exit 0, one
failed member swallowed).

These probe numbers are record-only one-run measurements on one host, not
bounds:

| Fixture | Source | Output bytes | Baseline KiB | Peak KiB | Delta MiB | Seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| canonical params, 250 | base `54d7d506` | 32,829,397 | 43,476 | 142,624 | 96.824 | 0.58 |
| canonical params, 250 | prototype | 32,829,397 | 43,460 | 46,208 | 2.684 | 0.48 |
| canonical conditions, 250 | base `54d7d506` | 32,838,147 | 43,536 | 143,112 | 97.242 | 0.30 |
| canonical conditions, 250 | prototype | 32,838,147 | 43,492 | 46,232 | 2.676 | 0.26 |
| canonical summaries, 250 | base `54d7d506` | 32,862,146 | 43,564 | 143,304 | 97.402 | 0.33 |
| canonical summaries, 250 | prototype | 32,862,146 | 43,536 | 46,320 | 2.719 | 0.26 |
| string metadata, 250 | base `54d7d506` | 14,843,896 | 43,436 | 90,108 | 45.578 | 0.20 |
| string metadata, 250 | prototype | 14,843,896 | 43,524 | 46,008 | 2.426 | 0.14 |
| string metadata, 1,000 | base `54d7d506` | 59,375,146 | 43,480 | 224,468 | 176.746 | 0.84 |
| string metadata, 1,000 | prototype | 59,375,146 | 43,500 | 48,096 | 4.488 | 0.55 |
| runmeta, 250 | base `54d7d506` | 79,268,896 | 44,896 | 987,060 | 920.082 | 10.55 |
| runmeta, 250 | prototype | 79,268,896 | 44,896 | 48,996 | 4.004 | 7.21 |
| runmeta, 1,000 | base `54d7d506` | oom, 0 partial | 44,884 | 2,450,476 | 2,349.211 | 54.07 |
| runmeta, 1,000 | prototype | 317,075,146 | 44,844 | 50,004 | 5.039 | 47.10 |
| `single-manifest-metadata` | base `54d7d506` | 33,554,951 | 46,660 | 178,120 | 128.379 | 0.33 |
| `single-manifest-metadata` | prototype | 33,554,951 | 46,604 | 178,080 | 128.395 | 0.26 |
| `workspace-member-filter-250` | base `54d7d506` | 59,525 | 44,896 | 46,108 | 1.184 | 0.40 |
| `workspace-member-filter-250` | prototype | 59,525 | 44,904 | 46,060 | 1.129 | 0.08 |
| `workspace-unknown-member-250` | base `54d7d506` | 171 | 45,036 | 46,188 | 1.125 | 0.09 |
| `workspace-unknown-member-250` | prototype | 171 | 44,888 | 46,036 | 1.121 | 0.09 |
| `failing-member-250` | base `54d7d506` | 14,784,521 | 44,892 | 90,020 | 44.070 | 0.16 |
| `failing-member-250` | prototype | 14,784,521 | 44,968 | 46,136 | 1.141 | 0.12 |

The runmeta rows verify the historical output sizes exactly: 79,268,896 bytes
at 250 and 317,075,146 bytes at 1,000. At 250 both base and prototype
completed and their output sha256 values were identical
(`1063534a7a5e33f59bf839a06df190f15cd06159aefe8a30043f57dc7e424212`). At
1,000 the base child hit the delivered 2.5 GiB address-space limit and raised
`MemoryError` after 54.07 s with 0 partial output bytes and a 2,450,476 KiB
`VmHWM`; its outcome is recorded honestly as `oom`, not hidden by a larger
limit or a shorter deadline. The base run metric operation deadline was 600 s
against the historical 429 s maximum, and the prototype row still completed
with 5.039 MiB delta and output sha256
`49e653fc4e27aac557543098fd950c10f2b4c8293e8fb620eaf90970843becca`. This
confirms the historical shape's base peak above the delivered limit and the
prototype's byte-identical output size at 1,000; byte-for-byte equality at
1,000 against a completing base run was not possible under the delivered
limit. Output bytes are identical for every completing base/prototype pair.
The other added shapes also record identical `output_sha256` values:
`single-manifest-metadata`
`2ea6515672da5e086687ca17d5d934b7a620172ee04832c5995d5d52b52282d1`,
`workspace-member-filter-250`
`b7868fcd4c55ed39df3257b9a6b7e488b729c9c521cb844820a138264e58b0dc`,
`workspace-unknown-member-250`
`27148e8175552da54b827c4869eead0e003dd847095b41de9fe17ee16b238776` and
`failing-member-250`
`a6d2289d3ae936438866340ad4eb6edf03c0bb90dee3488673ec5ab42b778f32`.

The `single-manifest-metadata` row is a dict-value scalar shape: its 32 MiB
metadata payload is a dictionary value, whose chunk has no newline and is
written without a replace copy. The focused `tracemalloc` writer probe
measured 32.003 MiB peak for that dict-value shape and 64.004 MiB peak for
the same 32 MiB string contained in a list, where the CPython list chunk
contains a newline and takes the replace copy. Both routes still transiently
hold one encoded chunk for a large scalar token and one text-layer encoding
transient while the loaded manifest stays live; the probe records those
observations without a bound or claim. The single large scalar token and
list-contained replace copy are amended for the two runs emitters by
`docs/runs-json-large-string-streaming-rfc.md`; the recorded probe remains
pre-amendment evidence and the default-flag path keeps the limit. The
`single-manifest-metadata` row measures only the large metadata payload
emitter shape and still retains its loaded `Manifest`, `LoadedManifest` and
row list; remaining text-mode and single-manifest large model retention rows
stay queued residuals. These are record-only one-run probes, never bounds.

## 9. Queued residuals

- Workspace text `runs --metadata` alias retention: text mode still uses
  `_runs_streamed`, accumulates all rows and retains params/metadata,
  conditions copies and summaries copies across members. Left unchanged and
  recorded as a residual; the text-route negative control observes all four
  kinds live. No count pre-pass was attempted.
- Single-manifest model and row retention: `runevidence runs` still retains
  its one loaded `Manifest`, `LoadedManifest` and row list; only the whole
  output string is removed. Runs JSON large scalar string streaming is
  specified by `docs/runs-json-large-string-streaming-rfc.md` (Python 3.12
  measured; loader/model residual remains); the default-flag path, including
  workspace matrix JSON, keeps the token and replace-copy limits, not bounds.
- Real closed-pipe SIGPIPE behavior on POSIX for these two routes and Windows
  broken-pipe and exit-code parity remain named residuals; only injected
  `BrokenPipeError` unit coverage is present.
- Emitter output size and multiplier: neither output bytes nor the 7.5x
  measured / 8.6x probe multiplier is bounded by this unit; no cap or refusal
  is added.
- `matrix` cell term: 1,059.8 MiB at 1,000 distinct metric names and
  596.03 MiB at 750 members remain probes and a separate design unit.
- `graph --detail --format json` output/object cap and object-dense regime:
  queued as direction D with its own public text.
- Per-manifest byte cap before parse, `report --baseline`, rows B to E, and
  discover coverage gaps remain separate residuals.
- Public docs and qualification counts refresh after implementation is queued
  and is not changed by this proposal.

## 10. No bound and budget statement

No figure in this RFC is a bound. The historical 921.2 MiB median, the 8.6x and
7.5x multipliers, the 1,059.8 MiB and 596.03 MiB matrix probes, the
317,075,146-byte historical output figure, the 97.250/97.426/97.805 MiB
payload records and the fresh prototype probe deltas are measurements or
probes on one host and one shape. The delivered 300 MiB and 2.5x four-family
claim in `docs/scale-measurement.md`, P7 budgets, caps and refusal texts are
unchanged and are not extended to these routes.
