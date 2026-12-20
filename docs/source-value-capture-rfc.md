# Explicit source-value capture for author-batch templates RFC (Q17)

Status: design proposal for the Q17 design gate, documentation only. Recommendation:
**NOT JUSTIFIED**. Section 3 records the five-value measurement and the explicit
NOT JUSTIFIED criteria that this RFC meets. Section 4 records the evaluated design so the
decision is auditable, but it is not a proposal to implement and authorises nothing. Q18
should be recorded NOT JUSTIFIED and skipped. No source, test, schema, fixture, adapter,
workflow, database or runtime behaviour is changed by this document.

Base main: `ac5a6c2fe98edb71920ed2fec85037403e70ad81`, which includes the merged Q15 JSONL
batch locators and Q16 CSV-cell batch locators. The disposable prototype ran against the
tree of commit `f9547ef` from the Q16 branch; its tree object is
`d6be934487cbb061838b4a0dd28381b91f1c262e` and is identical to the base main tree. No
tracked file in the prototype worktree was changed.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. The unit would extend batch input
parsing at a trust boundary and read source files before an atomic manifest write, so the
eligible panel is Opus on the direct route, Sol and DeepSeek only. Neon, Gemini and any hosted
fallback route are excluded from planning, implementation and review of this unit; the
ordinary four-seat panel is not eligible. An unavailable seat is recorded as unavailable,
never as an acceptance, and is never replaced by an excluded seat. All three eligible seats
must accept a design unanimously before implementation, and the design recommendation here
is not to implement at all.

## 1. Summary and recommendation

`flagmark experiment author-batch` already adds runs, existing-file artifacts, results,
evidence claims and relationships transactionally, and since Q15/Q16 it accepts JSON Pointer,
`jsonl` and `csv-cell` locators in one batch. A researcher still types both a locator and the
value selected by that locator. Q17 asked whether an explicit, opted-in marker that asks the
batch to read the value from the already chosen locator is worth implementing.

A narrow design was evaluated: a per-result `"capture": true` marker in the existing batch
JSON, resolved through the existing protected snapshot reader, strict JSON/JSONL/CSV
profiles, shared selection helpers and type comparator, with a deterministic preview and
apply-time source verification. A design-only prototype on a copied five-value public
fixture verified that the design is mechanically feasible and that capture and manual
authoring produce byte-identical manifests.

The measured saving does not justify implementation. On the five-value fixture, capture:

- does not remove any file, command, locator field or result ID;
- replaces five `value` fields with five `capture` fields, the same number of fields;
- reduces the batch file by only 3 bytes (1776 to 1773 bytes) and replaces 33 literal
  value characters (13 digits) with 105 characters of capture markers;
- adds 3062 bytes of capture preview output (3429 bytes versus 367 bytes for the ordinary
  dry-run JSON), review of which is itself operator work;
- prevents no failure that the existing dry-run does not already catch: a transcribed value
  that disagrees with the source is refused before write, with no manifest change and no
  backup;
- still requires the operator to inspect the source to choose every locator, the harder half
  of the double entry.

The explicit NOT JUSTIFIED criteria in section 3 are met. The Q18 implementation should not
be started, no branch for it should be opened, and the queue should advance to independent
work. Section 6 records what verification would be required only if a future design gate
reopens the unit with new evidence.

## 2. Current-code and contract inventory

### 2.1 Batch input, transaction and output contracts

The implementation is `src/runevidence/batch_authoring.py` and `cmd_author_batch` in
`src/runevidence/cli.py`.

- `BATCH_FORMAT` is `"runevidence-author-batch-v1"`. `MAX_BATCH_FILE_BYTES` is 4 MiB and
  `MAX_BATCH_ENTRIES` is 10,000 across the five sections `runs`, `artifacts`, `results`,
  `evidence` and `relationships`. `read_batch_file` checks a regular file, the cap before
  and after read, strict UTF-8, duplicate keys, non-finite JSON constants, a JSON object top
  level and recursion bounds.
- `_RESULT_KEYS` currently allows `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`,
  `metadata` and `metric_definition`. Unknown result keys are refused. `_normalise_result`
  copies those fields, canonically sorts nested `metadata`, `metric_definition` and `value`
  objects, requires non-empty IDs and names, and validates locator shape and value type.
- Planning order is fixed (`runs`, `artifacts`, `results`, `evidence`, `relationships`).
  ID-bearing entries are written in sorted ID order and relationships in their existing
  deterministic order. Existing entries are never changed or removed; new entries are
  appended. Cross-references are checked against the final intended manifest, so a claim can
  cite a result added in the same batch.
- New artifacts are read once through `_targeted_parts` and `_read_snapshot_parts` from
  `src/runevidence/checks/files.py`; their digest and size are computed from the protected
  snapshot, not accepted from the batch. Existing artifacts with a locator must have a
  recorded `sha256` and current bytes that match it, except that the legacy JSON-pointer path
  keeps its historical volatile rule. Structured locators also refuse volatile, directory
  and digestless existing artifacts.
- `cmd_author_batch` holds the existing cooperative writer admission lock for a real apply
  where supported, loads the manifest snapshot, plans the whole batch, checks that the
  manifest bytes have not changed since load, writes the next backup generation and calls
  `save_raw` with the expected bytes. A refusal during planning exits `2` and writes
  nothing: no manifest change, no backup generation, no staging file. A dry run takes no
  lock, creates no backup and writes nothing.
- The batch output contract is fixed. Text refusal is `ERROR: <message>` followed by
  `Nothing was written.` on the next line. JSON refusal has `format`, `ok: false`, `error`,
  `exit_code: 2`, with optional `code` only for `BUSY` or `LOCK_UNAVAILABLE` and optional
  `backup` only after a staged replacement failure. Success JSON has `format`, `ok`,
  `dry_run`, `written`, `changed`, `unchanged`, `backup` and `exit_code`. Exit `0` covers
  success, no-op and dry run; exit `2` covers refusal or failure. There is no exit `1` in
  `author-batch`.
- Q04 redaction is already implemented for structured locator paths: `_safe_id` renders only
  a bounded safe ID or `'<redacted-id>'`, `display_locator` renders a bounded escaped locator
  without headers, and structured refusals use fixed text and closed state tokens. The legacy
  JSON-pointer path keeps its historical value and path messages byte-identically.

### 2.2 Result value rules by locator kind

| Locator | Schemas | `value` required? | Omitted `value` | Explicit `null` | Accepted recorded types | Source rules and comparator |
| --- | --- | --- | --- | --- | --- | --- |
| JSON Pointer string | 0.1 through 0.11 | no | Validation treats omitted as `null`; it matches only a source `null` and stays omitted when written | Writes `"value": null`; matches only a source `null` | `null`, bool, int, finite float, string; object/array not a single scalar | `.json` artifact, strict whole-document profile (`parse_json_document`), project path with `resolve_pointer`; existing pointer validation uses `values_match`, which compares bool strictly, null to null, numbers with relative `1e-9`/absolute `1e-12` tolerance when mixed, strings by equality |
| `jsonl` object | 0.3 through 0.11 | no | Same as pointer: omitted behaves like `null` for `compare_values`, matches only selected `null`, and stays omitted when written | Writes `"value": null`; matches only selected `null` | JSON scalar `null`, bool, int, finite float, string; object/array refused at normalisation | `.jsonl` artifact, strict JSONL profile (UTF-8, one leading BOM, LF or CRLF, 1 MiB line cap, 50 MiB file cap, 64 nesting, 512 integer digits, duplicate-key refusal, non-finite source tokens accepted by the profile parser); shared `select_jsonl_value` and `compare_values`; batch JSON itself rejects non-finite input |
| `csv-cell` object | 0.4 through 0.11 | yes | Refused at normalisation: `value` is not a supported scalar for this locator kind | Refused at normalisation | Finite `int` or `float` only; bool, string, `null`, omitted and containers refused | `.csv` artifact, strict comma-only RFC 4180-derived profile (UTF-8, BOM, LF/CRLF, quoted fields, no bare CR, NUL or ragged records; 1 MiB record, 64 KiB field, 1,024 columns, 1,000,000 rows, 10,000,000 cells, 50 MiB file); `select_csv_cell` with row then column then header selection; numeric grammar gives `int` for integer literals and `float` for fraction/exponent literals; `compare_values`; manifest caps 10,000 eligible csv-cell entries and 16 MiB header metadata checked for added csv-cell results |

Additional shared rules:

- The protected reader caps each artifact snapshot at 50 MiB, returns one `bytearray` reused
  for artifact verification and all locators on that artifact, and refuses absolute paths,
  `..`, `.`, empty components, symlinked parents, escaping leaf links, directories,
  non-regular files, over-cap files and identity changes with fixed states. POSIX descriptor
  walk protections are not claimed on Windows or macOS.
- Batch non-finite JSON numbers are refused during input parsing. The strict source profiles
  can parse a source `NaN`, `Infinity` or `-Infinity` token, but manifest authoring has no
  normal finite recording path for them, and JSON preview output uses `allow_nan=False`.
  Any capture design must therefore refuse a non-finite source number rather than write it.
- Existing JSON-pointer result validation uses `values_match` while JSONL and CSV use
  `compare_values`. Both compare booleans only to booleans and null only to null, and both
  use the same mixed numeric tolerance. Capture must write a concrete value of the source's
  own JSON type, not a coerced number or string, so that later validation has the exact same
  strength as manual authoring.
- `dump_raw` in `src/runevidence/manifest.py` serializes the raw planned manifest with
  indented UTF-8 JSON and a trailing newline. A result with omitted `value` therefore stays
  byte-distinct from one with `"value": null`. `_strict_equal` compares booleans and numbers
  by exact type, so idempotence and conflict checks preserve that distinction.

### 2.3 Q03 case-study friction

`progress/FLAGMARK-Q03-SECOND-WORKFLOW-2026-12-20.md` recorded a published-package run on a
disposable copy of committed `examples/dogfood-mlp-sweep` with 2 runs, 6 source values and 2
claims. The observed friction:

- One `author-batch` pointer file added 4 JSON values, then the structured `jsonl` attempt
  was refused by the pre-Q15 batch implementation.
- The fallback used 2 individual `result add` JSON files and commands for the JSONL values,
  plus a separate claims batch after those results existed: 4 JSON input files and 5
  authoring command attempts (1 refusal and 4 writes), plus init and schema migration.
- After Q15 and Q16, the same 6 values and 2 claims fit one batch file and one write command.
  The remaining Q17 burden is transcribing 6 values besides the 6 locators. The larger
  savings came from Q14 to Q16 (3 files and 3 command attempts, and avoiding the claim
  ordering failure), not from value capture.

### 2.4 Relevant code, docs and tests

| Area | Files and symbols |
| --- | --- |
| Batch planning and input | `src/runevidence/batch_authoring.py`: `read_batch_file`, `_normalise_result`, `_validate_locator`, `_result_artifact_source`, `_plan_batch`, `_candidate_manifest_cap_error`, `plan_batch` |
| CLI and writer lock | `src/runevidence/cli.py`: `cmd_author_batch`, `_batch_failure`, `_writer_lock`, `_write_backup_generation`, `save_raw` |
| Models and schemas | `src/runevidence/models.py`: `Scalar`, `Result` through `Result11`, `JsonlLocator`, `CsvCellLocator`, schema constants 0.1 through 0.11 |
| Manifest load/dump | `src/runevidence/manifest.py`: `load_manifest`, `parse_manifest_source`, `validate_manifest`, `dump_raw`, `LoadedManifest` |
| Protected reader | `src/runevidence/checks/files.py`: `_targeted_parts`, `_read_snapshot_parts`, `Snapshot` |
| Shared selection and comparison | `src/runevidence/checks/results.py`: `resolve_pointer`, `values_match`, `_LocatorValues`, `select_jsonl_value`, `select_csv_cell`; `src/runevidence/checks/csv.py`: `CsvProfile`, `require_number`, caps; `src/runevidence/locator_profiles.py`: `parse_json_document`, `JsonlDocument`, `compare_values`, `display_locator`, caps |
| Docs | `docs/authoring-files.md`, `docs/cli-reference.md`, `docs/schema-0.3-locators.md`, `docs/schema-0.4-csv-cell.md`, `docs/structured-locator-batch-rfc.md`, `docs/limits-and-platform.md`, `docs/claim-review-and-assurance.md` |
| Tests | `tests/test_batch_authoring.py`, `tests/test_batch_jsonl_locators.py`, `tests/test_batch_csv_locators.py`, `tests/test_locator_profiles.py`, `tests/test_csv_profile.py`, `tests/test_csv_checker.py`, `tests/test_authoring.py`, `tests/test_flagmark_cli.py`, `tests/test_docs_contract.py`, `tests/test_public_text.py` |

## 3. Five-value measurement and NOT JUSTIFIED criteria

### 3.1 Fixture

The prototype copied committed `examples/dogfood-mlp-sweep` into disposable
`/tmp/opencode/q17/fixture-template` and added two small synthetic files in that copy because
the committed example has no JSON `null` or boolean source value:
`capture_cases.json` (`{"flag": true, "note": null}`) and `capture_cases.jsonl` (used only
for the extra type matrix). The committed source bytes were unchanged. Each scenario copy ran
`flagmark experiment init` with the generic adapter and `migrate --to 0.4`, which tracked the
copied files as existing artifacts.

Fixture hashes and sizes:

| File | SHA-256 | Bytes |
| --- | --- | --- |
| synthetic `capture_cases.json` | `ae99c1346f4d3e96d35e156c06d942d468f3eb676ece2115acf2602caad0e8f1` | 35 |
| synthetic `capture_cases.jsonl` | `6c782c1ba6092d2dac7a1b2f6761e3fb5ca4476a4642ef4b818fd132f9b6efb6` | 80 |
| committed job 0 `metrics.json` | `fefec510350e4bdef7d52e2ae66b6c615d26937c5aafbada3f55dd7b785cd99d` | 166 |
| committed job 0 `history.jsonl` | `efc51dd764700a71e5e3e36f57377ed6fbbd5325d2d3f22e6f956aeba1677f97` | 2552 |
| committed `data/processed/val.csv` | `a7b31b454b197cde11a29504892b481f99b5ba3ba8d395f8716b2db12ad809b4` | 5110 |

The five results and two claims span all three supported locator kinds and all five JSON
scalar types:

| Result ID | Artifact and locator | Captured type | Literal value |
| --- | --- | --- | --- |
| `case-bool` | `capture_cases.json`, `/flag` | boolean | `true` |
| `case-null` | `capture_cases.json`, `/note` | null | `null` |
| `case-string` | job 0 `metrics.json`, `/status` | string | `"completed"` |
| `case-float` | job 0 `history.jsonl`, `{"kind":"jsonl","line":40,"pointer":"/train_loss"}` | float | `1401.255402` |
| `case-int` | `data/processed/val.csv`, `{"kind":"csv-cell","row":1,"column":11,"header":"progression"}` | integer | `178` |

### 3.2 Operator steps and measured inputs

Both variants used the same one batch file, the same 5 result IDs, the same 5 locator fields,
the same run and the same 2 claims. The only difference is the five result value fields in
`manual-batch.json` versus the five `"capture": true` fields in `capture-batch.json`.

| Measure | Manual value entry | Explicit capture | Saving |
| --- | --- | --- | --- |
| Batch files | 1 | 1 | 0 |
| Authoring commands (dry run plus apply) | 2 | 2 | 0 |
| Result entries | 5 | 5 | 0 |
| Result ID and locator fields typed | 10 | 10 | 0 |
| Run and claim entries | 1 run, 2 claims | 1 run, 2 claims | 0 |
| Value-related result fields | 5 `value` fields | 5 `capture` fields | 0 fields |
| Batch file size | 1776 bytes | 1773 bytes | 3 bytes (0.17%) |
| Value-related field text | 108 characters | 105 characters | 3 characters |
| Source value literals typed | 33 characters, 13 digits | none (5 boolean flags) | 33 characters, 13 digits |
| Ordinary dry-run JSON output | 367 bytes | n/a | n/a |
| Capture-aware preview JSON | n/a | 3429 bytes for 5 captures | 3062 bytes more to review |
| CLI apply wall time, one run | 0.1997 s | 0.1865 s plus 0.0019 s preview | not a meaningful difference |
| Result manifest bytes | 12831 bytes | 12831 bytes | 0; byte-identical, SHA-256 `9fd693e15e011fa03954e1f8cb04ab3c0a68f801f5632247236e69d376eef609` |

The wall times are single-run observations of a scripted local operation, not a human
benchmark. The operator effort saving consists only of not copying 33 value characters (13
digits) across 5 values; there is no file, command, locator or field reduction, and the
capture variant adds a 3429-byte preview output to inspect. A human transcribing 5 short
values already visible beside the locator they are typing saves seconds, not minutes.

### 3.3 Explicit NOT JUSTIFIED criteria and decision

The criteria applied before the prototype result are:

- Mark **NOT JUSTIFIED** when, on the five-value fixture, explicit capture saves zero files,
  zero commands and zero result/locator fields; replaces a single-digit or small number of
  short literal values (fewer than 10 values or under 100 typed source characters); offers an
  estimated human transcription saving under one minute; adds preview output or refusal
  surface; and prevents no error class that existing dry-run validation does not already
  catch without writing.
- Mark **JUSTIFIED** only if at least one of these holds and a revised prototype demonstrates
  it: capture removes an authoring command or file; a realistic multi-value batch (for
  example at least 10 values or at least 2 minutes of measured or carefully estimated
  transcription) shows material operator savings; or it closes an observed, reproducible error
  class that existing dry-run mismatch refusal does not already catch, without weakening the
  current verification.

Measured outcome: zero files/commands/fields saved, 5 short values replaced one-for-one,
3 bytes and 3 field characters saved in the batch, 13 digits and 33 literal characters
avoided, preview output 3062 bytes larger, and the existing dry-run already refuses a
mistyped value before any write with the same exit `2` and no manifest or backup change.
The saving is trivial and the additional input/preview/refusal surface is not justified.

Decision: **NOT JUSTIFIED**. Q18 should be skipped and recorded NOT JUSTIFIED. The design in
section 4 is retained only as the evaluated alternative for a future reopening.

## 4. Evaluated design (not recommended for implementation)

This section specifies the narrow design that was evaluated and prototyped. It is not an
implementation proposal. No implementation is authorised unless a future design gate reopens
Q17 with new evidence and all three eligible seats unanimously accept a revised RFC.

### 4.1 Opt-in marker and value interactions

Marker spelling: a JSON member `"capture": true` on one result object in the `results` array
of a `runevidence-author-batch-v1` batch file. It is not a CLI flag, not a manifest field, not
a schema version, not accepted by single-result `result add`/`result edit`, workspace
commands or any other batch section.

Exact rules:

- `capture` is an allowed batch result key only when its value is the JSON boolean `true`.
  `false`, `null`, `1`, `"true"`, objects and arrays are refused with fixed text: `results[N].capture must be true when present; omit the key to record a value manually`.
- When `capture` is `true`, the `value` key must be absent. Any `value` key, including
  explicit `null`, is refused with fixed text: `results[N].capture cannot be combined with value; omit value when capture is true`.
  This keeps one source of truth and makes double entry impossible on the capture path.
- `capture: true` requires both a non-null locator and a non-empty `artifact_id`; a locator-less
  capture is refused with `results[N].capture needs a non-null locator and artifact_id`.
- `capture` is never written to the manifest. The written result is the ordinary result
  entry with a concrete `"value"` member and no `"capture"` member. The marker is input-only.
- Capture never chooses result IDs, names, run IDs, artifact IDs, locators or metrics, never
  scans for files, never selects a metric, never creates a run or claim, never edits an
  existing claim, and never rehashes an artifact. The operator supplies all identity,
  locator and evidence fields exactly as today.

Exact distinction between omission, explicit null and capture:

| Batch result form | Existing or new semantics | Manifest bytes | Source requirement |
| --- | --- | --- | --- |
| `value` omitted, no `capture` | Existing semantics unchanged: omitted behaves like `null` during validation | `value` remains absent | JSON Pointer or JSONL only accepts a selected source `null`; CSV refused at normalisation because a value is required |
| `"value": null`, no `capture` | Existing semantics unchanged: explicit null assertion | `"value": null` is written | JSON Pointer or JSONL accepts only a selected source `null`; CSV refused at normalisation |
| `"capture": true`, no `value` | New opt-in request: read the value selected by the supplied locator and write it as a concrete value | `"value": <captured scalar>` is always written; a source null writes `"value": null` explicitly, never omitted | The selected source value must be one allowed scalar of the locator kind and schema, finite, and within capture caps |
| `"capture": true` plus any `value`, including null | Refused | Nothing written | No source read needed |
| `"capture": false` or non-boolean | Refused | Nothing written | No source read needed |

Capture on a source null writes explicit `"value": null`; it does not change what an omitted
`value` means and does not turn omission into capture. An existing result with omitted
`value` and a capture request resolving to null are not equal under `_strict_equal`, so a
rerun against such an existing result is a conflict refusal rather than a silent rewrite.

### 4.2 Locator and schema support

| Locator form | Schema versions | Capture support | Refusal for unsupported combination |
| --- | --- | --- | --- |
| JSON Pointer string | 0.1 through 0.11 as currently admitted | Supported on a regular `.json` artifact through the existing strict whole-document profile | Non-`.json` artifact, malformed pointer, missing pointer, container selection, profile error, unsafe path or digest failure refused |
| `jsonl` object | 0.3 through 0.11 | Supported through the existing strict JSONL profile and shared selection helper | Schema 0.1 or 0.2 refused with the existing `migrate PATH --to 0.3` hint; extension, shape, profile, line/pointer, container or digest refusal |
| `csv-cell` object | 0.4 through 0.11 | Supported through the existing strict CSV profile and shared selection helper | Schema 0.1, 0.2 or 0.3 refused with the existing `migrate PATH --to 0.4` hint; extension, shape, profile, row/column/header, nonnumeric, non-finite or cap refusal |
| TensorBoard kinds and every other structured object | 0.5 through 0.11 where the schema admits them to validation | Not supported for capture | `results[N].capture is not supported for this locator kind`, no migration hint, no source read |
| `null` or omitted locator | any | Refused | `results[N].capture needs a non-null locator and artifact_id` |
| Non-string non-object locator, unknown kind | any | Refused by existing locator normalisation before capture | Existing fixed unsupported-locator-kind message |

Capture does not add any schema admission. It uses the exact existing locator object shapes,
extension/kind rules, schema migration hints and manifest csv-cell eligibility caps. A
recognised structured locator on an ineligible schema still receives the existing migrate
hint.

### 4.3 Bounded source read, type preservation and caps

Source read and digest:

- Capture resolves only an explicit locator on an explicit artifact entry already in the
  manifest or added in the same batch. No directory walk, header guess, metric search, glob,
  adapter call or network access occurs.
- The artifact is read once through `_targeted_parts` and `_read_snapshot_parts` with the
  existing 50 MiB cap. The same snapshot bytes, digest and size serve the artifact check and
  every capture on that artifact in the batch. No second read occurs per result.
- An existing artifact must be a regular file, non-directory, non-volatile, have a recorded
  `sha256` and match that digest. A new artifact in the same batch is read once and its digest
  and size are computed from the snapshot. Missing, unreadable, changed, symlinked-parent,
  refused-path, refused-alias, escaping-root, over-cap, directory, volatile, digestless and
  digest-mismatch states are fixed refusals before write. Unlike the legacy pointer path,
  capture does not permit a volatile source.
- Path safety remains the existing protected reader: relative manifest paths, no absolute
  root, `..`, `.`, empty components, NUL, trailing slash or symlinked parent, and only an
  in-root leaf symlink alias that passes the existing protected walk. POSIX descriptor walk
  protections are not claimed on Windows or macOS.

Exact type preservation per schema and comparator:

| Source selected type | JSON Pointer and JSONL recorded type | CSV-cell recorded type | Rules |
| --- | --- | --- | --- |
| JSON `null` | `null`, written explicitly as `"value": null` | Not selectable: empty or nonnumeric cell is refused; CSV requires numeric | Never coerced to string or omitted |
| JSON boolean `true`/`false` | boolean, written `true`/`false` | Not selectable: CSV requires numeric, bool recorded value refused | Never coerced to `1`/`0`; comparator treats bool strictly |
| JSON integer | exact `int` up to the 512-digit source profile limit | exact `int` when the cell matches the integer grammar without `.`, `e` or `E`, up to 512 digits | Never coerced to float; `1` and `1.0` remain different JSON types |
| JSON float | finite `float`, preserving `1.0`, `-0.0`, exponent forms as IEEE value; overflow/underflow refused by profile | finite `float` when the cell matches the fraction/exponent grammar | `NaN`, `Infinity` and `-Infinity` are refused as non-finite and never written; batch input itself rejects non-finite tokens |
| JSON string | exact Unicode string, UTF-8 encodable, no lone surrogate | Not selectable: CSV numeric profile refuses nonnumeric cells | Capture-specific string cap 65,536 UTF-8 bytes per value; longer strings refused so preview and manifest growth stay bounded |
| Object or array | Refused, never auto-indexed or flattened | Not selectable as a cell | Fixed unsupported-value refusal |

Additional capture caps:

- Existing batch caps remain: 4 MiB batch file, 10,000 total entries, 50 MiB artifact
  snapshot, 1 MiB JSONL line, 64 nesting, 512 integer digits, 1 MiB CSV record, 64 KiB CSV
  field, 1,024 columns, 1,000,000 CSV rows, 10,000,000 CSV cells, 512 integer digits,
  10,000 eligible csv-cell manifest entries and 16 MiB csv-cell header metadata.
- Capture adds a per-value string limit of 65,536 UTF-8 bytes and a total serialized captured
  value limit of 4 MiB across one batch, matching the batch file cap. Exceeding either is a
  fixed refusal before write. Numeric and boolean scalars are already small under the source
  profiles.
- Capture performs no source execution, imports, checkpoint loading or secondary parsing.
  It reuses `parse_json_document`, `JsonlDocument`, `_LocatorValues`, `CsvProfile`,
  `resolve_pointer`, `select_jsonl_value` and `select_csv_cell`.

### 4.4 Deterministic preview, apply and source change between them

Preview is the existing `flagmark experiment author-batch PATH --file BATCH.json --dry-run`
with optional `--json`. No new command or flag is added. Preview takes no lock, creates no
backup and writes nothing, but performs the same full validation as apply.

For a batch with no capture result, all existing text and JSON output remains byte-identical.
For a batch containing at least one capture result, the success JSON document keeps the
existing keys in order and appends one optional `captures` array after `exit_code`, sorted by
result ID. Each element has these exact deterministic members:

```json
{
  "result_id": "case-float",
  "artifact_id": "multirun-2026-10-25-18-12-38-0-history.jsonl",
  "locator": {"kind": "jsonl", "line": 40, "pointer": "/train_loss"},
  "locator_display": "jsonl:40#/train_loss",
  "source_sha256": "efc51dd764700a71e5e3e36f57377ed6fbbd5325d2d3f22e6f956aeba1677f97",
  "source_size_bytes": 2552,
  "value_type": "float",
  "value": 1401.255402,
  "action": "add",
  "result": {
    "id": "case-float",
    "run_id": "run-q17",
    "name": "train_loss",
    "value": 1401.255402,
    "artifact_id": "multirun-2026-10-25-18-12-38-0-history.jsonl",
    "locator": {"kind": "jsonl", "line": 40, "pointer": "/train_loss"}
  }
}
```

- `value_type` is one of the closed tokens `null`, `boolean`, `integer`, `float`, `string`.
- `value` is the exact captured JSON scalar; non-finite numbers cannot appear. `result` is
  the exact canonical result object that would be appended (or that matched as unchanged),
  including an explicit `"value": null` for a captured null and never including `capture`.
- `action` is `add` for a new result and `unchanged` for an existing result that matches
  after capture resolution.
- `source_sha256` is the lowercase hex digest of the single protected snapshot used to
  resolve the value; `source_size_bytes` is its size. `locator` is the canonical locator
  object with sorted keys, or the pointer string; `locator_display` is bounded display text.
- Text preview for a capture batch keeps the existing plan lines and adds, for each capture
  in sorted result ID order, fixed lines:
  `capture <result_id>: <value_type> <compact-json-value> source <artifact_id> sha256 <source_sha256> action <add|unchanged>`
  and `result-json <result_id>: <compact-json-result>`. All JSON is serialized with
  `allow_nan=False`, sorted object keys inside nested values and canonical result key order,
  so reordered input arrays or locator key order produce identical preview bytes.
- Applying a capture batch under the writer lock appends the same `captures` array with
  `action: add` or `unchanged` to its JSON success output and prints the same capture lines
  in text mode before the existing summary lines. A no-op capture rerun prints the existing
  no-op text or JSON with `captures` actions `unchanged`.

Apply-time source verification and source-change behavior:

- A preview is a diagnostic plan, not a binding commit token; it holds no lock and stores no
  state. The real apply reloads the manifest and re-reads every source through the protected
  reader under the existing writer admission lock. It never trusts preview bytes or values.
- For an artifact already in the manifest, source bytes must match the recorded `sha256`.
  If the source changes between preview and apply, apply refuses with a fixed digest-mismatch
  refusal, exit `2`; the manifest is unchanged, no backup generation is created and no
  result is written. It never silently writes the preview value against changed bytes.
- For an artifact newly added in the same batch, there is no previously recorded digest.
  Apply re-resolves under the lock and computes the artifact digest and the captured value
  from the same single protected snapshot. If the source changed since preview, apply writes
  the new digest and the new matching value together, or refuses if the new bytes no longer
  satisfy the locator/profile/type rules. The written assertion always matches the bytes
  recorded in that same transaction; the preview value is never paired with newer bytes and
  the new digest is never paired with the preview value. A caller needing byte-exact preview
  binding must compare the re-reported digest after apply or keep the source unchanged.
- Whole-batch transaction rules remain: any capture refusal during planning exits `2` and
  creates no manifest change, no backup generation and no temporary staging file. A backup is
  written only after the whole candidate manifest validates and the stale-manifest byte check
  passes; if staged replacement itself fails after backup, the existing failure object names
  that backup. No automatic rehash, claim edit, claim creation, run creation or artifact
  bytes update occurs.

### 4.5 Refusal, redaction, idempotence and compatibility contracts

Capture-specific refusals use the existing `runevidence-author-batch-v1` error envelope,
exit `2`, `ERROR: <message>` plus `Nothing was written.` in text mode, and fixed messages
with bounded section indexes, `_safe_id` result and artifact IDs, and `display_locator`
where a locator is shown. They repeat no submitted locator payload, source value, source
line, cell text, CSV header, pydantic detail, OS error text, absolute path or traceback.
Pointer-path manual authoring keeps its existing refusal bytes unchanged. Representative
capture refusal messages:

| Condition | Fixed refusal |
| --- | --- |
| Marker not boolean true | `results[N].capture must be true when present; omit the key to record a value manually` |
| Marker combined with value | `results[N].capture cannot be combined with value; omit value when capture is true` |
| Missing locator or artifact ID | `results[N].capture needs a non-null locator and artifact_id` |
| Unsupported locator kind | `results[N].capture is not supported for this locator kind` |
| Source artifact unsafe or wrong state | `result {safe_id} locator {display} capture source artifact {safe_artifact_id} could not be used ({state})` with a closed state token |
| Strict profile refusal | `result {safe_id} locator {display} capture could not be read under the strict profile in source artifact {safe_artifact_id}` |
| Missing selection or header mismatch | `result {safe_id} locator {display} capture was not found in source artifact {safe_artifact_id}` or the existing fixed selectable/header variants |
| Container or unsupported scalar | `result {safe_id} locator {display} capture selects an unsupported value in source artifact {safe_artifact_id}` |
| Non-finite source number | `result {safe_id} locator {display} capture selects a non-finite number in source artifact {safe_artifact_id}` |
| CSV nonnumeric or overflow | `result {safe_id} locator {display} capture selected cell is not a number under the csv-cell profile in source artifact {safe_artifact_id}` |
| String or total capture cap | `results[N].capture string value exceeds the 64 KiB capture limit` or `the batch capture values exceed the 4 MiB total capture limit` |

Idempotence and canonical output:

- Captured results are substituted before the existing sorted-ID plan loop. New entries are
  appended after existing entries; result key order is the existing canonical order; locator
  and nested metadata objects are canonically sorted; the marker never appears in manifest
  bytes.
- Repeating the same capture batch with unchanged source and manifest yields exit `0`,
  `written: false`, `unchanged.results` counting the matching results, no backup and
  byte-identical manifest, with preview actions `unchanged`.
- An existing result ID with different value, omitted versus explicit null mismatch, or
  different metadata is refused exactly like a conflicting manual batch; capture never edits
  existing results. An existing result that matches after capture resolution is still
  revalidated against the current source and recorded digest before being counted unchanged.
- No schema version, model field, locator kind, finding code, SQLite authority, cache,
  workspace format, release workflow or adapter changes are involved. JSON remains the sole
  manifest authority.

### 4.6 Explicit non-goals

- Auto-selecting metrics, tags, columns, JSON keys, lines or cells; guessing result IDs,
  names, runs, artifacts or claims; scanning unbounded files or directories.
- Changing omitted-value meaning, explicit-null meaning, existing JSON Pointer batch success
  or refusal bytes, existing JSONL/CSV batch acceptance, or comparator tolerances.
- Automatic artifact rehash, automatic claim prose updates, claim creation, run creation,
  scientific adjudication, remote download or source execution.
- Adding a new CLI route or flag, a new envelope format identifier, a new schema field or
  version, a new database authority, or a new dependency.
- Windows or macOS parity for the POSIX protected directory-descriptor race protections.

## 5. Design-only prototype evidence

Environment: Python 3.12.3, editable install from disposable worktree
`/tmp/opencode/q17/q16-src` at commit `f9547ef` whose tree equals base main `ac5a6c2`.
Evidence under `/tmp/opencode/q17/`; no tracked repository file was modified.

Prototype method and honesty limit: the proposed CLI marker is not implemented in the
package. `/tmp/opencode/q17/prototype.py` is a standalone design-only simulation. It validates
the proposed marker rules, reads source bytes through the existing
`_targeted_parts`/`_read_snapshot_parts` protected reader, uses the existing strict profiles
and shared selection helpers, produces the proposed preview object above, replaces each
capture marker with the resolved concrete `value`, and then runs the unmodified Q16
`author-batch` CLI on the equivalent concrete batch. The simulation validates the design
semantics and byte output; it is not production implementation and does not by itself prove
an integrated apply-time lock re-read. The stale-source cases below test the existing batch
digest refusal and the re-resolution contract at the simulation boundary.

Commands and exits:

```text
python3 -m venv /tmp/opencode/q17/venv
/tmp/opencode/q17/venv/bin/python -m pip install -q -e '/tmp/opencode/q17/q16-src[dev]' pyyaml
/tmp/opencode/q17/venv/bin/python -m pip check                                   # exit 0
/tmp/opencode/q17/venv/bin/python /tmp/opencode/q17/prototype.py                 # exit 0
/tmp/opencode/q17/venv/bin/python -m pytest -q tests/test_batch_authoring.py \
  tests/test_batch_jsonl_locators.py tests/test_batch_csv_locators.py            # exit 0, 268 passed
```

Captured prototype results:

- Five-value fixture preview: 5 captures resolved with types `boolean`, `null`, `string`,
  `float`, `integer`; preview JSON
  `/tmp/opencode/q17/evidence/capture-preview.json` SHA-256
  `e61d30b7e38ea9043aa2d3697b68a756ff3dcaeead6fde470513abea6df52a80`; capture template
  SHA-256 `2c10c4fca4e6c832761e2a20c3ac87a9a60807192c58b518f4070df3f01e835d`.
- Manual apply exit `0`; simulated capture apply exit `0`; manual and capture manifests are
  byte-identical, both 12831 bytes, SHA-256
  `9fd693e15e011fa03954e1f8cb04ab3c0a68f801f5632247236e69d376eef609`; `cmp` exit `0`.
- Parsed manifest result types: `case-bool` Python `bool true`, `case-null` `NoneType null`
  with an explicit `value` key, `case-string` `str "completed"`, `case-float`
  `float 1401.255402`, `case-int` `int 178`; no result contains `capture`.
- `validate --strict` exit `0`, `OK: 0 errors, 0 warnings`; `assurance --json` exit `0`,
  `results_value_verified: 5`.
- Capture rerun exit `0`, `written: false`, `unchanged.results: 5`, `backup: null`,
  manifest bytes unchanged, backup file list unchanged, all preview actions `unchanged`.
- Extra type matrix: pointer bool/null/string, JSONL bool/null/int/float/string and CSV
  int/float all preserved exact Python and JSON types (for example JSONL `count` is `int 7`,
  `score` is `float 1.25`, `flag` is `bool false`, `note` is `NoneType null`; CSV `age` is
  `float -0.63254097` and `progression` is `int 178`).

Stale-source mutation between preview and apply:

- Existing manifest artifact: preview resolved `/flag` as boolean `true` with source digest
  `ae99c1346f4d3e96d35e156c06d942d468f3eb676ece2115acf2602caad0e8f1`; copying
  `capture_cases.json` to `{"flag": false, "note": null}` changed its digest to
  `529613132abf102a905c5847333fb446dc74fa23b0c7db0b73d4cf1a5f2dd87c`. Apply simulation
  exited `2` with `capture source artifact digest mismatch`; manifest bytes unchanged at
  SHA-256 `314352455c3f05b98c3719d6fd92d7093a1f38b8dccef74a63dbfa5be9e05683`;
  only the pre-existing migrate backup remained, with no new backup generation.
- New artifact in the same batch: preview resolved `late_cases.json` `/flag` as boolean
  `true` with digest `8639eda7c6b35e8563319ec8fde9014674a7d12c8a5aea8588bfa32956f6028f`;
  changing the file to `{"flag": false}` gave digest
  `56ea625e3922a97d7ce0d655b61f8d2118718e1cd8dbae048ec30ed7fcaf7708`. Apply re-resolved
  under the batch and exit `0`; the manifest recorded artifact digest `56ea...` and result
  value boolean `false` (not `0`, not a string), matching the source after mutation;
  `validate --strict` exit `0`. This is the documented re-resolve behavior, never a stale
  value paired with new bytes.

Malformed, unsupported, non-finite and cap refusal matrix, every case exit `2` with manifest
bytes unchanged (all entries in `/tmp/opencode/q17/evidence/refusals.json`):

- capture combined with numeric value, capture combined with explicit null, `capture: false`,
  `capture: "true"`, capture with null locator, unsupported TensorBoard locator kind;
- JSONL malformed line profile refusal, JSONL line out of range, JSONL non-finite `NaN`
  refusal; CSV nonnumeric cell refusal, CSV header mismatch; JSON Pointer container
  selection refusal; source file over the 50 MiB cap refusal;
- batch file over the existing 4 MiB cap refused by the real CLI exit `2` with the existing
  `larger than the 4194304-byte limit` message and no manifest change.

Prototype limits: the simulation used simplified internal refusal strings, not the final
public message catalogue in section 4.5; preview JSON shape and captured types/bytes are the
design evidence. CSV capture depends on the merged Q16 `author-batch` path. No production
lock integration, concurrency race, or Windows/macOS behaviour was exercised, and the result
stands as design evidence supporting the NOT JUSTIFIED recommendation rather than an
implementation proof.

## 6. Conditional Q18 verification and test plan (not activated)

Because section 3 marks Q17 NOT JUSTIFIED, Q18 is not authorised and no implementation
branch should be opened. If a later design gate reopens the unit with new evidence and
unanimously accepts a revised RFC, an implementation would require at least:

- Byte-exact tests for each supported locator kind and scalar type: capture null, bool,
  int, float, string and JSONL omitted-null behavior, exact manifest value bytes and origin
  artifact digest; pointer/JSONL/CSV parity with manually authored concrete batches; explicit
  `value: null` written for captured null and never omitted; matrix for container and
  non-finite refusal; exact type preservation (`true` is not `1`, `1` is not `1.0`, CSV
  integer versus float grammar).
- Refusal and no-write matrix: marker false/string/number/null, marker plus value including
  explicit null, missing locator/artifact, unsupported TensorBoard and other kinds,
  schema-ineligible jsonl/csv migrate hints, malformed locator shapes, strict profile errors,
  missing/out-of-range/header mismatch, nonnumeric CSV, non-finite source, source digest
  mismatch, volatile/directory/digestless/over-cap/symlink/path-escape sources, 64 KiB string
  and 4 MiB total caps, batch file over 4 MiB and entry over 10,000. Every case asserts exit
  `2`, unchanged manifest bytes, no new backup, no temporary staging file and text/JSON parity.
- Duplicate result and race tests: existing unchanged result is no-op and still revalidates
  source; existing result with different value or omitted-versus-null mismatch refuses;
  duplicate IDs within batch and across sections refuse; concurrent manifest edit between
  load and apply uses existing stale-byte refusal; writer lock BUSY/LOCK_UNAVAILABLE keeps
  existing envelopes. Source change between preview and apply tests both the existing
  artifact digest refusal and the new-artifact re-resolve contract, plus manifest byte and
  result type assertions.
- Deterministic preview tests: two runs over reordered batch arrays and reordered locator
  keys yield identical capture preview bytes and identical applied manifest bytes; preview
  includes exact values, types, source SHA-256, action and result object; no-capture batches
  remain byte-identical to base for legacy and FlagMark routes; preview takes no lock and
  writes nothing.
- Legacy/FlagMark parity, docs and CI: `runevidence author-batch` and `flagmark experiment
  author-batch` produce byte-identical output and manifests for capture and non-capture
  batches; existing Q15/Q16 tests pass; any implementation would update
  `docs/authoring-files.md` and `docs/cli-reference.md` (not this RFC) and any generated
  counts page only through `scripts/refresh_counts.py`; run the public text checker on
  changed docs, `git diff --check`, targeted batch/locator tests and complete CI. No em
  dashes, AI names or attribution trailers are allowed in docs or commits.
- Compatibility and failure discipline: no change to schemas 0.1 through 0.11, existing
  omitted-value semantics, pointer refusal bytes, manifest authority or SQLite boundary;
  record baseline SHA, exact commands, exits, expected and observed output, CI run and
  eligible panel verdict; at most two bounded redesign attempts before BLOCKED.
- Security classification: remains [DESIGN GATE] [SECURITY-ADJACENT] because it parses
  source files and writes manifests; eligible panel is Opus direct route, Sol and DeepSeek
  only, no Neon/Gemini or hosted fallback. Any actual reopening must include a fresh
  unanimous design ACCEPT before implementation.
- Explicit SKIP/NOT JUSTIFIED conditions: if a revised measurement still saves no file,
  command or locator field, or saves only a trivial number of short values or seconds, mark
  NOT JUSTIFIED and skip Q18; if a future design would require auto-selecting metrics,
  scanning unbounded files, changing omitted-value semantics, implicit rehash or claim
  updates, or a new schema field, reject it at design gate rather than narrowing silently.

## 7. Open design questions

- Preview binding: the evaluated design re-resolves a new artifact under the lock and refuses
  a changed existing artifact. A stricter optional expected-digest token could refuse any
  source change between preview and apply, but would add another operator-supplied field and
  new refusal surface; whether that is needed is unresolved.
- Capture value caps: 64 KiB per string and 4 MiB total were chosen to match source/batch
  bounds. A reopened design should justify or revise them based on real fixtures rather than
  copying the numbers.
- Reopening evidence: a realistic batch with at least 10 to 20 source values, measured
  operator transcription time, or observed source-value mismatch failures that existing
  dry-run refusal cannot already prevent would be needed to reconsider the NOT JUSTIFIED
  decision.
