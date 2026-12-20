# Structured locator batch authoring RFC (Q14)

Status: design proposal for the Q14 design gate, documentation only. No
implementation is authorised until the eligible panel unanimously accepts this
RFC. Design acceptance is not implementation acceptance; Q15 (JSONL locators)
and Q16 (CSV cell locators) are separate implementation PRs and gates. Nothing
in this document changes source, tests, schemas, fixtures, adapters, workflows,
database authority or runtime behaviour.

This RFC is written against `main` at
`1ca24d269c90413f2590b06f02ad0f1bff0ec132`, which includes the merged Q13,
Q11, Q22, Q06 and earlier work. Prototype runs used only disposable locations
under `/tmp/opencode/q14`; no tracked file other than this RFC is added.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. The unit extends batch
input parsing at a trust boundary: it accepts structured locator objects from
batch JSON, reads source artifacts through the protected readers, validates
locator addressing and recorded values before an atomic manifest write, and
keeps refusal diagnostics redacted. Eligible panel: Opus on the direct route,
Sol and DeepSeek only. Neon, Gemini and any hosted fallback route are excluded
for planning, implementation and review of this unit; the ordinary four-seat
panel is not eligible. An unavailable seat is recorded as unavailable, never
as ACCEPT, and is never replaced by an excluded seat. All three eligible seats
must accept this RFC unanimously before Q15 or Q16 starts.

## 1. Summary and decisions

`flagmark experiment author-batch` already adds runs, existing-file artifacts,
results, evidence claims and relationships transactionally, but its result
locator normaliser admits only a JSON-pointer string or `null`. Core FlagMark
already supports and verifies two structured locator objects: `jsonl` on
schema 0.3 and later, and `csv-cell` on schema 0.4 and later. A researcher with
JSONL training histories or CSV metric tables must currently split one
authoring intent into individual `result add` files and a later claims batch.
The Q03 case study measured four JSON input files and five command attempts for
six values and two claims, including one ordering failure.

This RFC proposes one narrow extension to the existing batch input:

- Accept exactly the existing `jsonl` locator object on manifest schema 0.3
  through 0.11 and the existing `csv-cell` locator object on manifest schema
  0.4 through 0.11. Both are the exact model shapes already admitted by
  `result add`, `validate`, `assurance` and the existing readers.
- Reuse the existing model admission, protected snapshot reader, strict JSONL
  and CSV profiles, row/line/column/header selection rules, type and scalar
  comparator rules, caps and fixed refusal mapping. Do not add a second
  verifier, a new parser or a new dependency.
- Keep the existing JSON-pointer batch path, including its default success
  text, JSON document, manifest ordering, idempotence and refusal messages,
  byte-identical. The new path is additive only when a result locator is a JSON
  object of one of the two accepted kinds.
- Keep the batch JSON and text error envelopes, exit codes (`0` success, dry
  run or no-op; `2` refusal or failure), atomic staged replacement, backup
  generation, dry-run and stale-manifest rules unchanged. No new CLI flags,
  manifest fields, schema versions, finding codes or SQLite changes are added.
- Refuse unsupported structured kinds (including every TensorBoard kind) and
  schema-ineligible locators before any read, backup or write. Refuse a
  structured locator whose source fails profile, selection, type, cardinality,
  comparison, digest, ownership or manifest-cap checks with fixed redacted
  messages and no write or backup.

Settled design decisions in this proposal:

- Schema admission is checked against the loaded manifest's schema version
  before locator shape validation, matching the Q04 result-add hint precedence:
  a recognised `jsonl` object on 0.1 or 0.2 gets the `migrate --to 0.3` hint,
  and a recognised `csv-cell` object on 0.1, 0.2 or 0.3 gets the `migrate
  --to 0.4` hint. An unrecognised kind or non-object locator is refused as an
  unsupported locator kind and never claims migration can enable it.
- Structured locator objects are normalised with the same canonical nested-key
  ordering already used for batch metadata and object values, so input object
  key order does not change new manifest bytes.
- The final candidate manifest is checked against the existing csv-cell
  manifest eligibility caps (10,000 eligible entries or 16 MiB of header
  metadata) before backup or write. A batch that would push the manifest over
  a cap is refused rather than written into a manifest that `validate` would
  immediately reject.
- New structured-locator refusal messages use bounded safe result and artifact
  IDs, a bounded escaped locator display with no CSV header or JSONL line
  content, and no source cell text, parser text, OS error text, pydantic text,
  absolute private path or submitted arbitrary locator payload. Existing
  JSON-pointer refusal messages stay unchanged for byte parity.
- No new dependency or parser is added. Strict reuse of the existing readers
  and selection logic is preferred over a new streaming or CSV library; the
  trade-off is recorded in section 4.5.

## 2. Current-code, test and contract inventory

### 2.1 Batch input shape and caps

The batch implementation is `src/runevidence/batch_authoring.py`.

- `BATCH_FORMAT` is `"runevidence-author-batch-v1"` (line 31). The input file
  cap is `MAX_BATCH_FILE_BYTES = 4 * 1024 * 1024` (line 32) and the total entry
  cap across the five sections is `MAX_BATCH_ENTRIES = 10_000` (line 33).
- `read_batch_file` (line 104) checks a regular file, checks the cap before and
  after read, decodes strict UTF-8, rejects duplicate object keys through
  `_unique_object`, rejects non-finite JSON constants, rejects non-object top
  level, rejects text that cannot be encoded as UTF-8, and bounds recursion.
- The only allowed top-level keys are optional `"format"` and the five optional
  section arrays: `"runs"`, `"artifacts"`, `"results"`, `"evidence"` and
  `"relationships"`. Unknown keys, non-list sections, non-object entries,
  duplicate IDs across the whole batch and existing IDs in another section are
  refused (lines 580 to 650).
- `_normalise_result` (line 310) copies the allowed fields `id`, `run_id`,
  `name`, `value`, `artifact_id`, `locator`, `metadata` and
  `metric_definition`, deep-copies and canonically sorts metadata,
  metric_definition and value objects, requires non-empty string IDs and
  names, requires `artifact_id` to be a non-empty string when present, and
  currently refuses every non-string non-null locator at lines 325 to 333:
  `results[N].locator uses an unsupported locator kind; batch authoring accepts
  only a JSON-pointer string locator or null. Use a JSON-pointer string
  locator, or add this result separately with 'result add' after migrating to
  the schema version that supports the locator kind (0.3 for jsonl, 0.4 for
  csv-cell).`
- Sections are planned in dependency order (`runs`, `artifacts`, `results`,
  `evidence`, `relationships`); ID-bearing entries are sorted by ID and
  relationships by source, target, type and canonical JSON. Existing entries
  are never edited or removed. New entries are appended after existing entries.
- `plan_batch` (line 568) wraps `_plan_batch` and bounds recursion. Planning
  validates all IDs, paths, source reads, references, final manifest validation
  and link kinds before returning a plan. `cmd_author_batch` in
  `src/runevidence/cli.py` (line 1538) emits the plan, handles dry run, checks
  the manifest bytes again, writes a backup generation, and calls `save_raw`
  with the expected bytes (lines 1580 to 1610). Any refusal before replacement
  returns exit `2` through `_batch_failure` (line 1518) and writes no manifest
  and no backup.
- The batch error envelope is fixed: JSON error documents have keys `format`
  (`"runevidence-author-batch-v1"`), `ok: false`, `error` and `exit_code: 2`,
  with optional `code` only for `BUSY` or `LOCK_UNAVAILABLE`, and optional
  `backup` only after a staged replacement failure. Text refusals are
  `ERROR: <message>` followed by `Nothing was written.` on the next line.
  Success JSON keys are fixed as `format`, `ok`, `dry_run`, `written`,
  `changed`, `unchanged`, `backup`, `exit_code`. No structured error code is
  added for this unit.

### 2.2 Existing JSON-pointer result path and exact behaviour

The existing pointer path is the compatibility baseline that Q14 must not
change.

- A result locator of `null` or an omitted locator is accepted as a
  locator-less result. The manifest reports it as unverified in a 0.3+ schema
  but batch authoring does not require a locator.
- A string locator is processed by `_normalise_result`: it must be the empty
  string or start with `/` (lines 334 to 338). The final manifest model also
  enforces the full 0.3 JSON Pointer grammar: no CR, LF, U+2028 or U+2029, and
  only `~0` and `~1` tilde escapes. Other errors use the existing wording.
- `_validate_locator` (line 456) requires the targeted artifact path to end in
  `.json` case-insensitively, parses the source bytes with
  `parse_json_document` (the strict whole-document profile), resolves the
  pointer with `resolve_pointer`, refuses a missing pointer with
  `result '<id>' locator '<pointer>' was not found in artifact '<path>'`,
  refuses an object or array with `does not resolve to a single scalar`, and
  compares the recorded `value` with the selected scalar through
  `values_match` (line 486). A mismatch reports both the recorded expression
  and the source expression in the existing message.
- `_result_artifact_source` (line 493) requires an existing artifact referenced
  by a locator to have a recorded `sha256`; a missing digest is refused before
  the result is added. A non-volatile existing artifact's current bytes are read
  through the protected snapshot path and must match its recorded digest; a
  mismatch refuses with `artifact '<id>' bytes do not match its recorded
  sha256; run rehash or restore it before adding results`. A missing source
  file is refused even for a locator-less result on an existing artifact. A
  new artifact is read once in the artifact loop, its digest and size are
  computed from the protected snapshot, and the same bytearray is retained for
  result locators in that batch.
- A new result checks that its `run_id` exists in the final manifest and, when
  the artifact has a `run_id`, that the result's run matches the artifact's
  owner; a conflict is refused. Artifact IDs, paths, self-manifest tracking,
  manifest backups, workspace documents, absolute paths, `..`, `.`, empty path
  components, symlinked parents, escaping leaf links and over-cap files are
  refused through `_targeted_parts` and `_read_snapshot_parts`.
- An unchanged existing result is compared with strict JSON equality
  (`_strict_equal`, line 541; booleans are not numbers and `1` is not `1.0`).
  If it is unchanged, the batch still re-reads its source artifact, verifies
  its digest and re-validates any locator before counting it as unchanged. A
  changed or missing source is therefore refused rather than silently counted
  as a no-op. An existing ID with different content is refused, never
  overwritten.
- Existing JSON-pointer results, ordering, manifest bytes, success text and
  JSON output, dry-run/no-op behaviour, backups, stale checks and refusal
  messages remain byte-identical after Q14. In particular, the existing pointer
  path keeps using `values_match`; the new structured paths use the checker's
  `compare_values`, as described in section 4.6. This means Q14 does not fix
  any pre-existing pointer comparator edge case and records that boundary
  honestly.

### 2.3 Q04 sanitized error context and safe ID rendering

Q04 is implemented on the base in `src/runevidence/batch_authoring.py` and
`src/runevidence/authoring.py`.

- `_safe_id` (batch_authoring.py line 55) displays an ID only when it is a
  string of at most 64 characters matching `ID_PATTERN` and containing no `/`;
  otherwise it returns the fixed placeholder `'<redacted-id>'` (line 52). This
  is presentation only and does not change ID acceptance.
- Batch claim reference refusals render both claim and target IDs through
  `_safe_id` and add the fixed remediation sentence (lines 910 to 915).
- Batch artifact construction catches any exception and returns fixed text from
  `_batch_artifact_validation_message` without interpolating the exception, a
  pydantic URL, an `input_value` fragment or an invalid artifact ID.
- Final manifest validation catches any exception and returns the existing
  `_manifest_validation_hint` or the fixed sentence `the batch would produce an
  invalid manifest`. The hint recognises a `jsonl` object on schema 0.1 or 0.2
  and a `csv-cell` object on schema 0.1 through 0.3 and names the route-neutral
  `migrate PATH --to VERSION` command. Other schema validation failures receive
  the fixed generic fallback.
- Q04 changed the structured locator batch refusal text to include `.locator`
  and a safe remediation sentence without adding submitted values, IDs, paths
  or locator payload. The Q04 test
  `test_batch_structured_locator_refusal_names_locator_and_remediation` in
  `tests/test_batch_authoring.py` pins that text for a `jsonl` object on the
  default schema 0.1 manifest. Q14 implementation must update that expectation
  to the new schema-version refusal because a recognised `jsonl` object on
  schema 0.1 now specifically requires migration to 0.3; an unknown kind must
  still produce the unsupported-kind phrase and redaction tests.
- Q04's other contracts remain unchanged: no raw pydantic text, no
  `input_value`, no pydantic URL, no unbounded IDs, no manifest or input path
  leak in newly changed refusal text, exact text/JSON parity, exit `2`, and
  unchanged manifest bytes with no backup.

### 2.4 Core JSONL and CSV-cell locator support

Schema admission:

- `src/runevidence/models.py` defines `SCHEMA_VERSION_0_3 = "0.3"` (line 45),
  `SCHEMA_VERSION_0_4 = "0.4"` (line 48), and later versions through 0.11.
  `MAX_JSONL_LINE = 2**63 - 1` (line 71) and `MAX_CSV_CELL_HEADER = 65536`
  (line 72).
- `JsonlLocator` (line 753) is a closed object with constant `kind: "jsonl"`,
  strict integer `line` from 1 to `2**63 - 1`, and `pointer` using the 0.3 JSON
  Pointer grammar (`is_valid_locator_pointer`). `CsvCellLocator` (line 783) is
  a closed object with constant `kind: "csv-cell"`, strict integer `row` and
  `column` from 1 to `2**63 - 1`, and `header` as a non-empty strict string of
  at most 65,536 code points with a UTF-8 encodable/lone-surrogate check.
- `Manifest` admits schema 0.1 through 0.3 and `Result.locator` is a string or
  `JsonlLocator` in 0.3. Schema 0.1 and 0.2 refuse an object locator.
  `Manifest04` (line 2509) and `Result04` (line 1543) admit string, `jsonl` and
  `csv-cell`. Later manifest models 0.5 through 0.11 admit those two kinds plus
  their version's TensorBoard kinds. `validate_manifest` in
  `src/runevidence/manifest.py` (line 337) dispatches 0.4 and later to their
  manifest model and sends 0.1 through 0.3 to the base model. In 0.3 a
  non-null locator requires `artifact_id`; in 0.4 and later the same rule
  holds. Unknown or missing `kind` is a schema-invalid load refusal, never a
  silent string downgrade. No schema 0.12 exists on the base.
- `src/runevidence/authoring.py` `_manifest_validation_hint` (line 118) is the
  existing fixed hint used by single-result authoring for schema-ineligible
  structured objects. Q14 reuses its fixed wording and allowlist rather than
  duplicating a second schema message source.

Protected reader and snapshot behaviour:

- `src/runevidence/checks/files.py` `_targeted_parts` and
  `_read_snapshot_parts` implement the protected reader. The snapshot cap for
  JSON, JSONL and CSV is 50 MiB (`MAX_JSON_BYTES` and
  `locator_profiles.MAX_FILE_BYTES`). A targeted artifact is opened through a
  descriptor walk on POSIX: parent components use directory descriptors with
  `O_NOFOLLOW`, `O_DIRECTORY` and `O_CLOEXEC`; the leaf uses
  `O_NOFOLLOW`, `O_NONBLOCK`, `O_NOCTTY` and `O_CLOEXEC`; `fstat` must report a
  regular file; pre-open and post-read identities must match. Symlinked parent
  directories, escaping leaf links, alias-target shape problems, absolute
  paths, `..`, `.`, empty components, NUL and trailing slashes are refused with
  fixed states; an in-root leaf symlink alias is permitted only after its
  target is walked under the same rules. On platforms without directory
  descriptor support the leaf flags and identity checks remain, but the parent
  swap race is not closed and no POSIX parity is claimed.
- A successful read returns one `bytearray` snapshot and its digest/size; it
  is not copied to `bytes`. The validator reuses that single snapshot for the
  artifact check and all locators on that artifact. An over-cap file is
  stream-hashed without retaining bytes. The same protected reader is used by
  batch authoring for new artifacts and existing result artifacts.
- `src/runevidence/checks/results.py` `_LocatorValues` (around line 261)
  caches the whole-document parse, the `JsonlDocument` and selected line values
  per artifact without holding exception tracebacks. `JsonlDocument` lives in
  `src/runevidence/locator_profiles.py` (line 219): it validates file-wide
  bytes once, validates UTF-8 once, strips one leading BOM, counts physical
  lines, indexes requested line offsets in one forward scan, and slices only
  selected lines. `CsvProfile` lives in `src/runevidence/checks/csv.py` (line
  438): it validates the whole file once in bounded chunks, retains only the
  parsed header and requested row offsets, and decodes only the selected field
  in pass two. Both are reused directly by batch authoring in this design.

JSONL profile and outcomes:

- Caps: file 50 MiB, physical line 1 MiB, nesting depth 64, integer digits 512
  (`locator_profiles.py` lines 15 to 18). File-wide refusals: NUL byte, bare CR
  anywhere (including outside the selected line), invalid UTF-8 anywhere,
  line over cap anywhere. A leading BOM is stripped before line accounting and
  cap measurement; CRLF is accepted; an unterminated final line is accepted.
  Selected lines are parsed with duplicate-key refusal, finite-token checks,
  integer digit cap, float overflow and nonzero underflow refusal, and depth
  check. Unselected malformed lines are tolerated, but file-wide checks still
  apply. Physical lines are one-based; a blank selected line is
  `locator-mismatch`; line out of range is `locator-mismatch`; profile refusal
  is `locator-unreadable`.
- Pointer resolution uses RFC 6901 `resolve_pointer` (`checks/results.py` line
  115), including empty pointer and array index rules with no giant integer
  conversion. A missing pointer is `locator-mismatch`; an array or object
  result is `locator-unsupported-value`; a differing scalar is
  `result-value-mismatch`.
- `compare_values` (`locator_profiles.py` line 319) is the 0.3/0.4 checker
  comparator: booleans match only identical booleans; `None` matches only
  `None`; `int`/`int` matches exactly; mixed `int`/`float` uses relative
  tolerance `1e-9` and absolute tolerance `1e-12`; `NaN` matches `NaN`;
  infinities match themselves; strings compare by equality. JSON manifest input
  and batch input reject non-finite numeric tokens, so a recorded non-finite
  value cannot be authored; a source `NaN` or infinity therefore cannot match a
  recorded finite value and is refused as a mismatch.

CSV-cell profile and outcomes:

- `CsvProfileError` reasons are closed in `PROFILE_REASONS` (`checks/csv.py`
  line 93): `file-over-cap`, `nul-byte`, `invalid-utf8`, `bare-cr`, `empty-file`,
  `blank-record`, `quote-in-unquoted-field`, `unclosed-quote`,
  `data-after-closing-quote`, `ragged-record`, `header-only`, `header-empty`,
  `header-duplicate`, `columns-over-cap`, `record-over-cap`, `field-over-cap`,
  `rows-over-cap`, `cells-over-cap`. The documented exception strings never
  contain cell text, header text, raw rows, parser detail or OS text.
- Caps (`checks/csv.py` lines 68 to 72): record 1 MiB, unescaped field 64 KiB,
  columns 1,024, data rows 1,000,000, total cells 10,000,000, plus the shared
  50 MiB file cap. The per-manifest eligibility caps are 10,000 eligible
  csv-cell entries and 16 MiB of total header UTF-8 bytes
  (`checks/__init__.py` lines 55 to 56), counted by `_csv_cell_cap` (line 79)
  without reading a file; an eligible entry is a non-directory `.csv` artifact
  with a recorded `sha256` and not volatile. `CSV_CELL_CAP_MESSAGE` is fixed.
- Dialect: comma only, no delimiter sniffing, no stdlib `csv` module; LF or
  CRLF record terminators; bare CR refused anywhere; one leading BOM stripped;
  interior BOM is data; UTF-8 only; NUL refused; quoted fields support commas,
  doubled quotes and LF/CRLF inside quotes; blank records refused; ragged
  records refused; header must be non-empty, unique and not header-only; the
  header is never selectable. Numeric grammar accepts
  `-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?` and the three spellings
  `NaN`, `Infinity`, `-Infinity`; leading plus, leading dot, trailing dot,
  whitespace, underscores, empty cells, hex and thousands separators are
  refused; integers up to 512 digits are exact; overflow and nonzero underflow
  are refused.
- Selection order is row, then column, then header (`_check_one_csv_cell` in
  `checks/results.py` line 455). Row is one-based over data records after the
  header; row out of range is `locator-mismatch` with `was not found`;
  column out of range is `locator-mismatch` with `was not selectable`; header
  mismatch is `locator-mismatch` with `selected header does not match the
  header at this column`. Recorded values must be an `int` or `float` and not
  a `bool`; string, bool and null recorded values are
  `locator-unsupported-value`. The selected cell is parsed with
  `profile.number`, and a nonnumeric or overflow/underflow cell is
  `locator-unreadable` with `selected cell is not a number under the csv-cell
  profile`. Comparison uses `compare_values`.
- Display and privacy: `display_locator` in `locator_profiles.py` (line 386)
  renders a `csv-cell` object as `csv-cell:<row>,<column>` with numbers only
  and never the recorded header. JSONL display is `jsonl:<line>#<escaped
  pointer>` with delimiter escaping and a 200-character bound. Findings never
  include cell text, parsed or recorded header text, raw rows, OS error text or
  parser text. Batch structured refusals must preserve the same privacy.

Validate, assurance and rehash semantics already tied to these locators:

- `src/runevidence/checks/results.py` `check_targeted_results` (line 794)
  runs reference and kind checks before digest/content checks: extension/kind
  mismatch is `locator-kind-mismatch`; directory target gets
  `directory-locator-unsupported`; missing/unreadable/changed/refused paths
  keep artifact-level findings; no-digest gets `locator-no-digest`; volatile
  gets `locator-unverified`; over-cap gets `locator-unreadable`; capped CSV
  gets one artifact-level `locator-unreadable` cap finding and no cell read.
  On a normal path, a digest mismatch (`hash-mismatch`) and size mismatch still
  compare the value in legacy fashion, but the result is never counted as
  verified. Result-value mismatch is `result-value-mismatch`; claims resting
  on broken artifacts/results are `claim-at-risk` through existing graph
  propagation.
- `assurance` (`src/runevidence/run_assurance.py`) classifies a result as
  `value_verified` only when the result has a locator, its findings have no
  error and no unverified warning, and its artifact is byte-verified. A
  structured locator on a verified, non-volatile, digest-matched artifact is
  therefore counted exactly like a JSON-pointer locator. Scientific validity
  remains not evaluated.
- `rehash` (`src/runevidence/edit.py`, `plan_rehash`) refuses any artifact read
  through an object locator with the fixed code
  `LOCATOR_REFRESH_UNSUPPORTED`: `rehash cannot accept new bytes for ...:
  recorded values read ... through a structured locator. Restore the original
  file, or re-run the adapter into a new folder and reconcile the result;
  replacing this manifest with a fresh scan would discard authored values and
  locators.` Q14 adds no refresh semantic and keeps this refusal. A changed
  JSONL line or CSV cell after authoring therefore remains a validation
  finding until the user restores the source or deliberately re-authors the
  evidence; `rehash` does not silently accept it.
- `claim-review` runs the same checks and reports affected claims; `migrate`
  and SQLite authority/cache boundaries are unchanged.

### 2.5 Current structured-locator refusal in batch and Q03 friction

The Q03 record `progress/FLAGMARK-Q03-SECOND-WORKFLOW-2026-12-20.md` observed
a published-package run on an isolated copy of `examples/dogfood-mlp-sweep`:

- Hydra init recorded 2 runs and 28 artifacts but no metrics in one command;
  `migrate --to 0.3` was needed before JSONL locators were eligible.
- The first structured batch attempt, with a `jsonl` locator object, exited `2`
  with `results[2] uses an unsupported locator kind; batch authoring accepts
  only a JSON-pointer string locator or null`. The batch was refused without
  write.
- The fallback needed four JSON input files: one pointer batch for four JSON
  values, two individual JSONL result files and one claims batch. It took five
  authoring command attempts (one refusal and four writes) because the claims
  batch failed when it referenced JSONL results that were not in the manifest
  yet. It also required two individual `result add` commands.
- With structured batch support, the same six source values and two claims fit
  in one batch file and one write command after init/migrate, saving three
  manual files and three command invocations and avoiding the ordering error.
- The Q03 drift captures already prove the core checker semantics: changing
  one JSONL line yields `hash-mismatch`, `result-value-mismatch` with display
  `jsonl:40#/val_rmse` and `claim-at-risk` for the dependent claim; restoring
  the line returns `validate --strict` to exit `0`. The Q03 record also notes
  `assurance` reports all six values as locator-verified and the single-result
  schema error wording is handled by Q04.

### 2.6 Relevant tests and documentation

- Batch tests: `tests/test_batch_authoring.py` covers insertion order,
  dry-run JSON, rerun no-op, conflict refusal, late invalid item no-write,
  pointer value mismatch, structured locator refusal, path safety, symlinks,
  caps, stale manifest, lock contention, source digest checks, single
  `bytearray` buffer use, over-cap artifacts, no-digest locator refusal,
  canonical object value key order, non-finite and unencodable refusal, Q04
  error-context tests and route parity between `runevidence` and
  `flagmark experiment`.
- Locator and CSV tests: `tests/test_locator_profiles.py` covers JSONL BOM,
  CRLF, bare CR, line caps, UTF-8, line indexing, parser refusal, comparator
  and display; `tests/test_csv_profile.py` covers the full dialect, caps,
  selection, numeric grammar and comparator; `tests/test_csv_checker.py`
  covers CSV checker routing, precedence, privacy and per-manifest caps;
  `tests/test_locator_slice_b.py`, `tests/test_locator_safety.py`,
  `tests/test_cli_locator_0_3.py`, `tests/test_migrate_0_3.py` and
  `tests/test_migrate_0_4.py` cover schema 0.3/0.4 admission, protected path
  behaviour, display privacy, validation outcomes and migration.
- Authoring, assurance and review tests: `tests/test_authoring.py` covers
  single-result structured locator schema hints and refusals;
  `tests/test_claim_review_assurance.py` and `tests/test_assurance_gate.py`
  cover verified-value assurance, claims and policy gate; existing
  `tests/test_cli_locator_0_3.py` pins `rehash` refusal for object locators.
- Documentation and contract tests: `tests/test_docs_contract.py` checks
  public links, route flags, schema pages, counts and declaration-base
  citations; `tests/test_public_text.py` and `tests/test_public_text_ci.py`
  check the public text checker and advisory workflow; `tests/test_flagmark_cli.py`
  checks `flagmark experiment` and legacy `runevidence` byte parity.
- Current docs: `docs/authoring-files.md` (result locator shapes and batch
  authoring section), `docs/cli-reference.md` (author-batch row),
  `docs/schema-0.3-locators.md`, `docs/schema-0.4-csv-cell.md`,
  `docs/csv-locator-slice-c-rfc.md`, `docs/verified-value-locators-rfc.md`,
  `docs/authoring-error-context-rfc.md`, `docs/claim-review-and-assurance.md`,
  `docs/manifest-and-schemas.md`, `docs/limits-and-platform.md` and
  `docs/qualification.md`. Current `docs/authoring-files.md` explicitly states
  that batch authoring refuses structured locator objects; Q15/Q16 must update
  that statement, while historical RFCs remain historical records.

## 3. Problem evidence and step reduction

Q03 observed the concrete gap and its cost. The current batch accepts a JSON
Pointer into a `.json` file but cannot accept the existing structured locator
object for a `.jsonl` line or a `.csv` cell. A researcher who wants both values
and claims in one transaction must either pre-compute separate JSON files and
use pointers (changing the recorded evidence) or split authoring into
individual `result add` commands followed by a claims batch. The latter also
fails if the claims batch is submitted before the referenced results exist.

The desired outcome is not a new fact model or a weaker verification: it is the
same existing locator object and the same existing verification, accepted in
the same batch transaction as the runs, artifacts and claims that reference it.
The value added over reporting a file checksum is exact line/cell addressing,
recorded value-to-source comparison, schema admission, digest protection and
claim impact reporting through the existing validate and assurance paths.

## 4. Proposed design

### 4.1 Scope and version eligibility

In scope:

- `jsonl` locator objects of the exact existing shape
  `{"kind": "jsonl", "line": <strict int>, "pointer": <JSON Pointer string>}`
  on schema 0.3 through 0.11.
- `csv-cell` locator objects of the exact existing shape
  `{"kind": "csv-cell", "row": <strict int>, "column": <strict int>,
  "header": <string>}` on schema 0.4 through 0.11.
- Existing result fields, result ordering, value comparison, protected source
  reads, artifact digest/ownership/path checks, final reference checks, batch
  atomicity, backups, dry run, no-op idempotence and error envelopes.
- The Q03 fixture paths and values as examples can be authored in one batch
  after the manifest has the required schema version.

Out of scope:

- Any new locator kind, including TensorBoard scalar, string, histogram,
  image, audio, tensor, TF2 image/audio/histogram kinds, media objects and
  `tensorboard-*` kinds. Those stay refused by `author-batch` even on schemas
  that admit them to `validate`.
- Schema 0.12 or any new schema version, field, migration target or database
  change.
- TensorBoard event scanning, media decoding, source execution, checkpoint
  loading, network access or arbitrary user code.
- Arbitrary CSV dialect detection, delimiter sniffing, semicolon/TAB support,
  header guessing, Excel import, multi-file tables, or a new CSV parser.
- Automatic value capture (Q17/Q18), automatic claim prose updates, automatic
  rehash, claim correction (Q12/Q13), workspace batch changes, adapter changes,
  new dependencies, or changing existing JSON-pointer batch behaviour.
- Changing core `validate`, `assurance`, `claim-review` or `rehash` output,
  finding codes, schema models or locator storage.

Version eligibility table:

| Manifest schema | JSON Pointer string | `jsonl` object | `csv-cell` object | Other locator object kinds |
| --- | --- | --- | --- | --- |
| 0.1 or omitted | accepted as today | refused, migrate to 0.3 | refused, migrate to 0.4 | refused unsupported kind |
| 0.2 | accepted as today | refused, migrate to 0.3 | refused, migrate to 0.4 | refused unsupported kind |
| 0.3 | accepted as today | accepted | refused, migrate to 0.4 | refused unsupported kind |
| 0.4 | accepted as today | accepted | accepted | refused unsupported kind |
| 0.5 through 0.11 | accepted as today | accepted | accepted | refused unsupported kind |
| 0.12 or unknown | manifest load refusal before batch | n/a | n/a | n/a |

For a schema-ineligible recognised kind, the refusal message is the fixed
schema hint naming the required version and `migrate PATH --to VERSION`; an
unknown kind or non-object/non-string/non-null locator receives the fixed
unsupported-kind message that lists the accepted forms and does not suggest a
migration can enable TensorBoard or other kinds.

### 4.2 Batch JSON examples

These are exact batch input examples for the committed Q03 fixtures. Paths are
relative to the experiment folder copied from `examples/dogfood-mlp-sweep`.
Both examples author results and a claim in one batch, so the claim references
results created in the same transaction.

Schema 0.3 JSONL example using job 0 `history.jsonl` line 40:

```json
{
  "format": "runevidence-author-batch-v1",
  "runs": [
    {"id": "job0", "name": "MLP sweep job 0"}
  ],
  "artifacts": [
    {
      "id": "job0-history",
      "path": "multirun/2026-10-25/18-12-38/0/history.jsonl",
      "kind": "metrics"
    }
  ],
  "results": [
    {
      "id": "job0-final-train-loss",
      "run_id": "job0",
      "name": "train_loss",
      "value": 1401.255402,
      "artifact_id": "job0-history",
      "locator": {"kind": "jsonl", "line": 40, "pointer": "/train_loss"}
    },
    {
      "id": "job0-final-val-rmse",
      "run_id": "job0",
      "name": "val_rmse",
      "value": 44.983173,
      "artifact_id": "job0-history",
      "locator": {"kind": "jsonl", "line": 40, "pointer": "/val_rmse"}
    }
  ],
  "evidence": [
    {
      "id": "claim-job0-final",
      "claim": "Job 0 line 40 records final train loss 1401.255402 and val rmse 44.983173.",
      "supports": ["job0-final-train-loss", "job0-final-val-rmse"],
      "contradicts": []
    }
  ]
}
```

The first fixture line 40 is
`{"epoch": 40, "train_loss": 1401.255402, "val_rmse": 44.983173}` and the
committed file has 40 physical lines and SHA-256
`efc51dd764700a71e5e3e36f57377ed6fbbd5325d2d3f22e6f956aeba1677f97`.

Schema 0.4 CSV-cell example using `data/processed/val.csv` row 1, column 11:

```json
{
  "format": "runevidence-author-batch-v1",
  "runs": [
    {"id": "eval", "name": "Validation evaluation"}
  ],
  "artifacts": [
    {
      "id": "val-csv",
      "path": "data/processed/val.csv",
      "kind": "dataset"
    }
  ],
  "results": [
    {
      "id": "val-row1-progression",
      "run_id": "eval",
      "name": "val_progression",
      "value": 178,
      "artifact_id": "val-csv",
      "locator": {
        "kind": "csv-cell",
        "row": 1,
        "column": 11,
        "header": "progression"
      }
    }
  ],
  "evidence": [
    {
      "id": "claim-val-row1",
      "claim": "Validation row 1 progression is 178.",
      "supports": ["val-row1-progression"],
      "contradicts": []
    }
  ]
}
```

The committed `val.csv` header is
`age,sex,bmi,bp,s1,s2,s3,s4,s5,s6,progression`; row 1 is the first data record
after the header, column 11 value is `178`, the file has 44 data rows and 11
columns, and its SHA-256 is
`a7b31b454b197cde11a29504892b481f99b5ba3ba8d395f8716b2db12ad809b4`.

### 4.3 Result normalisation and schema admission

The result normaliser keeps the existing branches first:

- Omitted locator or `null`: unchanged.
- String locator: unchanged code path and messages.
- Dict locator: inspect `locator.get("kind")` only as an object member. If the
  object is not a dict, or its kind is not exactly `"jsonl"` or `"csv-cell"`,
  refuse with the fixed unsupported-kind message. Do not echo the submitted
  kind, payload, keys, header, pointer, line, row, column or value.
- For a recognised kind, check the loaded manifest schema version against the
  allowlist of existing schema constants before full shape validation. The
  message names the required schema version and route-neutral migration
  command, and echoes only the allowlisted current schema label.
- Validate shape by calling the existing model validators
  (`JsonlLocator.model_validate` or `CsvCellLocator.model_validate`, or the
  existing discriminator adapter) rather than reimplementing range or grammar
  checks. Catch pydantic `ValidationError` and map only allowlisted field
  locations and safe categories to fixed messages; never interpolate
  `input_value`, pydantic `msg`, URL, version text or extra key names.
- Canonicalise the accepted locator dict with the same nested key sorting used
  for batch metadata and values, so input object key order does not affect new
  manifest bytes. For `jsonl` the canonical sorted order is `kind`, `line`,
  `pointer`; for `csv-cell` it is `column`, `header`, `kind`, `row`. The
  supported input may supply keys in any order. Existing manifest entries are
  compared semantically by `_strict_equal`, so an already-present structured
  result with a different key order is still recognised as unchanged.
- Check result-level value type before reading a source where it is cheap and
  deterministic: `csv-cell` requires `value` to be present as an `int` or
  `float` and not a `bool`; a local batch check refuses string, bool, null or
  omitted values before source reads. `jsonl` requires a JSON scalar value
  (`null`, bool, int, float, str) and finite numbers; an object/array recorded
  value is refused at the normalisation boundary rather than through a raw
  validation error. The fixed normalisation messages follow the same redaction
  rules.
- After normalisation, the planned result is validated by the existing final
  `validate_manifest(working)` call as before. The final validation catches
  pydantic exceptions with the existing Q04 safe fallback and uses the Q04
  locator migration hint when applicable.

Error precedence is therefore deterministic: unsupported kind or non-object
kind first, then schema eligibility for a recognised kind, then locator shape
and result value type, then artifact existence/path/ownership/digest/read,
then extension/kind matching, source profile, selection, recorded type and
comparison, then final references, final manifest validation and the csv-cell
manifest cap check.

### 4.4 Accepted and refused locator table

The table below covers the request matrix. "Fixed refusal" means a
`BatchAuthoringError` with the matching fixed message in section 4.9, exit
`2`, unchanged manifest bytes and no backup. Existing JSON-pointer refusals
keep their current exact bytes.

| Case | JSONL object on 0.3+ | CSV-cell object on 0.4+ | Refusal or outcome |
| --- | --- | --- | --- |
| Locator omitted or `null` | n/a | n/a | Accepted as today; no locator verification, result-unverified semantics unchanged |
| JSON Pointer string | n/a | n/a | Existing path unchanged: `.json`, strict whole-document parse, pointer resolution, scalar check, `values_match` |
| Exact valid object | accepted | accepted | Source read, profile/selection, scalar/type check, comparison; written in one batch |
| Missing `kind` | refused | refused | Fixed unsupported-kind message |
| Wrong or unknown `kind` (for example TensorBoard) | refused | refused | Fixed unsupported-kind message; no migration hint |
| Schema 0.1 or 0.2 for `jsonl` | refused | n/a | Fixed schema-version message for 0.3 |
| Schema 0.1, 0.2 or 0.3 for `csv-cell` | n/a | refused | Fixed schema-version message for 0.4 |
| Extra key in object | refused | refused | Fixed locator-shape message; extra key name not echoed |
| Missing required field | refused | refused | Fixed locator-shape or field message |
| `line`, `row` or `column` not a strict integer (string, float, bool, null) | refused | refused | Fixed field message |
| `line`, `row` or `column` zero, negative or above `2**63 - 1` | refused | refused | Fixed field message |
| `pointer` not a string | refused | n/a | Fixed pointer message |
| `pointer` missing leading `/` for non-empty value, invalid `~` escape, CR, LF, U+2028 or U+2029 | refused | n/a | Fixed pointer message |
| `header` missing, not a string, empty, over 65,536 code points or lone surrogate | n/a | refused | Batch file UTF-8 refusal for a lone surrogate before normalisation; otherwise fixed header message |
| Artifact path not ending `.jsonl` for JSONL | refused | n/a | Fixed extension/kind mismatch message |
| Artifact path not ending `.csv` for CSV-cell | n/a | refused | Fixed extension/kind mismatch message |
| Artifact missing, unreadable, changed during read, symlinked parent, escaping leaf symlink, absolute path, `..`, `.`, empty component, NUL or trailing slash | refused | refused | Fixed source-state message from the protected reader/walk; no write |
| Artifact is a directory | refused | refused | Fixed directory-target message |
| Artifact has no recorded `sha256` | refused | refused | Existing no-digest phrase with safe IDs; no write |
| Existing artifact bytes differ from recorded digest | refused | refused | Existing digest-mismatch phrase with safe IDs; no write |
| Existing artifact is volatile | refused | refused | Fixed volatile-target message; no write |
| Result `run_id` conflicts with artifact `run_id` | refused | refused | Fixed ownership conflict message with safe IDs |
| JSONL line out of range | refused | n/a | Fixed not-found message |
| JSONL blank line | refused | n/a | Fixed not-found message |
| Malformed selected JSONL line | refused | n/a | Fixed strict-profile message |
| JSONL file-wide NUL, bare CR, invalid UTF-8 or unselected/selected line over 1 MiB | refused | n/a | Fixed strict-profile message |
| JSONL file over 50 MiB | refused | n/a | Fixed over-cap source message |
| JSONL selected line has duplicate key, nesting over 64, integer over 512 digits, number overflow/underflow or parse error | refused | n/a | Fixed strict-profile message |
| JSONL pointer absent | refused | n/a | Fixed not-found message |
| JSONL pointer selects array/object or empty pointer selects a non-scalar line | refused | n/a | Fixed unsupported-value message |
| JSONL recorded value is array/object or non-finite (batch input rejects non-finite) | refused | n/a | Fixed unsupported-value or batch non-finite message |
| CSV file empty, BOM-only, header-only, header empty, duplicate header, ragged, blank record, bare CR, NUL, invalid UTF-8, quote in unquoted field, unclosed quote, data after closing quote | n/a | refused | Fixed strict-profile message; no cell or header text |
| CSV record over 1 MiB, field over 64 KiB, columns over 1,024, rows over 1,000,000, cells over 10,000,000 or file over 50 MiB | n/a | refused | Fixed strict-profile or over-cap message |
| CSV row out of range | n/a | refused | Fixed row not-found message |
| CSV column out of range | n/a | refused | Fixed column not-selectable message |
| CSV header assertion differs from parsed header at column | n/a | refused | Fixed header-mismatch message; no header text echoed |
| CSV recorded value string, bool, null or omitted | n/a | refused | Fixed unsupported-value message |
| CSV selected cell nonnumeric, leading plus/dot, whitespace, overflow, underflow or over 512 digits | n/a | refused | Fixed cell-not-numeric message |
| Recorded value differs from selected scalar/number | refused | refused | Fixed value-mismatch message; no source line or cell text echoed |
| Final manifest would exceed 10,000 eligible csv-cell entries or 16 MiB header metadata | n/a | refused | Fixed manifest-cap message; no write |
| Batch file over 4 MiB, over 10,000 entries, invalid UTF-8, duplicate keys or non-finite JSON | refused | refused | Existing batch input refusal unchanged; no write |
| Cross-reference to a result added in the same batch | accepted | accepted | Evidence validation runs against the final intended manifest |
| Existing result unchanged and source still matches | no-op | no-op | Exit 0, no write, no new backup |
| Existing result unchanged but source changed or missing | refused | refused | Source revalidation refusal; no write |

JSONL accepts a leading BOM, CRLF, an unterminated final line and malformed
unselected lines that do not violate file-wide checks. CSV accepts a leading
BOM, LF or CRLF, quoted commas/newlines/doubled quotes, whitespace as data and
an unterminated final record. Symlink and path escape rules are the existing
protected-reader rules, not a new policy.

### 4.5 Reader reuse, shared checker seam and dependency trade-off

The design reuses existing code rather than creating a second verifier:

- Artifact snapshot reading stays in `checks/files.py` (`_targeted_parts`,
  `_read_snapshot_parts`, `_read_artifact`), and batch artifact creation stays
  in `batch_authoring.py`. For every artifact referenced by any result locator
  in a batch, the plan reads one protected snapshot, checks digest/current
  bytes, size, ownership and extension, and retains that one `bytearray` for
  the duration of that artifact's planned results. New artifacts already read
  once in the existing artifact loop; existing artifacts should be read once
  per batch rather than once per result. The reader buffer is released after
  planning or when the artifact's results are finished, whichever keeps peak
  memory bounded.
- For one artifact with JSONL structured results, construct one
  `JsonlDocument` over that bytearray and call `index_lines` with every
  requested line in one forward scan, then use `document.line(line)` and
  `resolve_pointer` per result. This reuses the exact strict profile, BOM/CRLF
  handling, line cap and caching semantics already used by validate.
- For one artifact with CSV structured results, construct one `CsvProfile`
  over that bytearray with `rows={requested rows}` and use its header,
  `row_count`, `column_count`, `cell`/`number` methods. This reuses the exact
  strict CSV validation, header retention and bounded pass-two decoding.
- Extract or expose two small shared selection helpers in
  `checks/results.py` (for example, select a JSONL line and pointer value, and
  select/validate a CSV row, column, header and numeric cell) so both
  `_check_one_targeted`/`_check_one_csv_cell` and batch authoring call the same
  selection order and typed refusal rules. Existing validate findings and
  messages must stay byte-identical; existing tests plus differential output
  comparisons guard the refactor. This avoids copying the row, column, header
  and profile precedence into `batch_authoring.py`, which would be a second
  verifier likely to drift.
- Batch compares with the same comparator used by the checker:
  `compare_values` for JSONL and `require_number` plus `compare_values` for
  CSV-cell. The existing JSON-pointer helper `values_match` stays on the
  pointer path to preserve its baseline bytes and is not reused for the new
  structured paths.
- Value cardinality and type rules remain shared: JSONL rejects object/array
  selection as non-scalar; CSV requires a recorded int/float and translates
  `CsvNotNumeric` and `CsvNumberOverflow` to the fixed refusal. No source
  execution or arbitrary expression evaluation occurs.
- Manifest-wide csv-cell cap reuse: after the candidate manifest validates,
  call the existing `_csv_cell_cap`/constants or equivalent pure count over the
  candidate model and refuse if capped. No artifact is read for this check.

Dependency trade-off:

- Strict reuse with the standard library and existing pydantic models is
  preferred. It adds no dependency to `pyproject.toml`, no new wheel surface,
  no new supply-chain exposure and no parser divergence between authoring and
  validation. The existing CSV profile is deliberately narrower than RFC 4180
  and the standard `csv` module; adding a dependency or using `csv` would
  change dialect and refusal behaviour and create a second verifier.
- The cost of strict reuse is coupling to existing internal reader/selection
  seams and a small refactor of checker selection helpers. That cost is
  bounded by the existing 265 targeted locator/batch tests (section 6) and by
  exact before/after validate output tests in Q15/Q16. Adding a dependency was
  rejected because it would not reduce parsing disagreement risk and would
  expand packaging and security review for no user benefit.
- The existing JSONL profile decodes the selected file to one string for
  indexing; the CSV profile validates UTF-8 incrementally and retains no full
  string. Reuse keeps those deliberate bounded behaviours. Batch must not
  copy the protected bytearray to `bytes`, decode the whole file a second time
  per result, or build a full row/line table. It should reuse the snapshot and
  one reader instance per artifact.

### 4.6 Type, cardinality and value comparison rules

- A locator selects exactly one value. JSONL pointer resolution may return a
  scalar (`null`, bool, int, float, str) or a container; a container is
  refused (`selects an unsupported value`). CSV always selects one cell and
  parses it as a number; the recorded result value must be `int` or `float` and
  not `bool`. String, bool, null and omitted values are refused for csv-cell.
- JSONL recorded values use the manifest scalar union and the checker
  comparator `compare_values`. Booleans match only identical booleans; `null`
  matches only null; `int`/`int` is exact; mixed numeric values use the
  existing relative `1e-9` and absolute `1e-12` tolerance; strings compare
  exactly; `NaN` matches `NaN` in the reader but batch input and manifest load
  reject non-finite numeric tokens, so a non-finite value cannot be recorded;
  infinity source values likewise cannot match a recorded finite value and are
  refused as mismatches.
- CSV cell values use the strict RFC 4180-derived profile and numeric grammar
  in `checks/csv.py`. Integer literals up to 512 digits are exact; a longer
  integer is refused; float overflow and nonzero underflow are refused; `NaN`,
  `Infinity` and `-Infinity` parse in the profile but cannot be recorded as
  non-finite batch values, so a source cell of that spelling cannot be authored
  through batch and is refused as a mismatch. Leading plus, leading or
  trailing dot, whitespace, underscores, hex, empty cells and thousands
  separators are nonnumeric refusals. `compare_values` applies the same
  int/int exact and mixed tolerance rules.
- JSONL pointer grammar and CSV header assertion are checked before source
  reads by the existing models. The source profile and selection run before
  comparison so a malformed profile or header mismatch is reported as its
  fixed refusal rather than a false value mismatch.

### 4.7 Atomicity, no-write/no-backup, ordering and idempotence

All structured locator diagnostics are raised during planning, before
`_write_backup_generation` and `save_raw`. Therefore every refusal listed in
section 4.4 exits `2`, leaves the original manifest bytes unchanged, creates
no backup generation and leaves no temporary staging file. A dry run takes no
writer lock, creates no backup and writes nothing; it still performs the same
validation and returns its existing JSON/text plan shape. A real apply takes
the existing POSIX cooperative writer admission lock where supported, loads
the manifest, plans under the lock, checks the current manifest bytes against
the loaded snapshot, writes the next backup generation and performs the staged
replacement. If the manifest changed between load and apply, the existing
stale-manifest refusal applies. If the staged replacement fails after a backup
was written, the existing contract applies: the manifest is unchanged and the
failure object names the backup in `backup`; that is not a refusal before
replacement.

Existing artifact checks remain in force for structured results:

- New artifacts are read through the protected reader once; caller-supplied
  digest and size are not allowed; digest and size are computed from the
  snapshot; the manifest itself, workspace document, manifest backups,
  directories, missing files, absolute paths, `..`, `.`, empty components,
  symlinked parents and escaping links are refused.
- Existing artifacts must be present, regular, safely addressed, non-volatile,
  have a recorded `sha256`, and current bytes must match that digest. A
  structured locator on a volatile or digestless existing artifact is refused
  before write; unlike the legacy pointer path, Q14 does not accept a result
  that validate would immediately treat as unverified.
- Artifact path and ID uniqueness, cross-section ID clashes, result `run_id`
  existence and artifact `run_id` ownership are checked exactly as today.
- Cross-reference ordering: evidence in the same batch may support or
  contradict a result, artifact or run added in the same batch, and
  relationships may reference any final ID. Evidence validation uses the final
  intended manifest IDs, so the Q03 split-authoring ordering failure disappears.
  Unknown targets still receive the Q04 bounded-ID remediation refusal.
- Ordering and idempotence: ID-bearing entries are sorted by ID, relationships
  by their existing deterministic key, nested metadata/value/locator objects
  canonically sorted, and new entries appended after existing entries. Repeating
  an unchanged structured batch returns exit `0`, `written: false`, counts in
  `unchanged`, no write and no new backup. Existing unchanged structured results
  are still revalidated against the current source artifact digest/profile/
  selection/value before counting as unchanged; a changed, malformed or missing
  source is a refusal. An existing ID with different content or a different
  section is refused rather than overwritten. Canonical locator key ordering
  does not change semantic equality for existing entries.
- Manifest csv-cell cap precheck: if the final candidate would exceed 10,000
  eligible csv-cell entries or 16 MiB of header UTF-8 metadata, refuse before
  write. The error is a single fixed batch refusal, not a new finding code.

### 4.8 Error envelopes, Q04 redaction and stable output

Text and JSON envelopes stay exactly as delivered:

- Text refusal, exit `2`:
  `ERROR: <fixed message>` followed by `Nothing was written.` on the next line.
- JSON refusal, exit `2`: pretty JSON with keys in order `format`, `ok`,
  `error`, `exit_code`, where `format` is `"runevidence-author-batch-v1"`,
  `ok` is `false`, `error` equals the text message after the `ERROR: ` prefix
  and without the `Nothing was written.` line, and `exit_code` is `2`.
  `code` appears only for `BUSY` or `LOCK_UNAVAILABLE`; `backup` only for a
  staged replacement failure. No new keys or error codes are introduced.
- Success output, dry run, no-op and backup reporting keep the existing JSON
  keys and text lines, with counts including new structured results/evidence
  in the existing sections. The existing `Next:` line is unchanged.
- All new structured-locator messages use only fixed text, the allowlisted
  schema label, a bounded `results[N]` index, safe result/artifact IDs through
  `_safe_id`, and `display_locator` for the structured locator (bounded escaped
  JSONL pointer or `csv-cell:<row>,<column>` with no header). No new message
  includes a submitted locator payload, header text, cell text, source line
  content, recorded/actual value expressions, absolute path, file path,
  pydantic text, URL, OS error text, raw parser exception text or traceback.
- For structured paths, source-state messages use safe result and artifact IDs
  and a fixed state phrase rather than echoing a submitted artifact path
  spelling. Existing pointer-path messages, including their current path and
  value expressions, are not changed. This split is deliberate: preserving
  existing pointer refusal bytes is a compatibility requirement, while new
  structured paths follow Q04 redaction. The existing shared artifact-path
  error wording remains a documented limitation for the pointer path and for
  non-result artifact-section errors; Q14 does not expand that scope.

Fixed message catalogue for new structured-locator refusals (`where` is a
bounded section index such as `results[2]`; `safe_id` is `_safe_id`; `display`
is `display_locator`; schema version is an allowlisted label):

| Condition | Message |
| --- | --- |
| Unsupported/missing/non-object kind | `{where}.locator uses an unsupported locator kind; batch authoring accepts a JSON-pointer string locator, a jsonl locator object (schema 0.3 or later), a csv-cell locator object (schema 0.4 or later), or null.` |
| JSONL schema ineligible | `{where}.locator requires schema_version 0.3 or later for a jsonl locator object; this manifest declares schema {version}. Run 'migrate PATH --to 0.3' and retry.` |
| CSV-cell schema ineligible | `{where}.locator requires schema_version 0.4 or later for a csv-cell locator object; this manifest declares schema {version}. Run 'migrate PATH --to 0.4' and retry.` |
| JSONL line field invalid | `{where}.locator.line must be an integer from 1 to 9223372036854775807` |
| JSONL pointer field invalid | `{where}.locator.pointer must be a JSON Pointer string (empty or starting with '/', with ~0/~1 escapes only)` |
| JSONL shape otherwise invalid | `{where}.locator must be a jsonl locator object with exactly the keys kind, line and pointer` |
| CSV row field invalid | `{where}.locator.row must be an integer from 1 to 9223372036854775807` |
| CSV column field invalid | `{where}.locator.column must be an integer from 1 to 9223372036854775807` |
| CSV header field invalid | `{where}.locator.header must be a non-empty UTF-8 string of at most 65536 code points` |
| CSV shape otherwise invalid | `{where}.locator must be a csv-cell locator object with exactly the keys kind, row, column and header` |
| Recorded value invalid at normalisation | `{where}.value is not a supported scalar for this locator kind` |
| Extension/kind mismatch | `result {safe_id} locator {display} needs a .jsonl artifact (artifact {safe_artifact_id})` or `.csv` respectively |
| Source artifact state refusal | `result {safe_id} locator {display} source artifact {safe_artifact_id} could not be used ({state})` with a closed state token such as `missing`, `unreadable`, `changed`, `symlinked-parent`, `refused-path`, `refused-alias`, `escapes-root`, `over-cap`, `directory` or `volatile` |
| Source artifact no recorded digest | `artifact {safe_artifact_id} has no recorded sha256; a locator needs a recorded digest to verify its value` |
| Existing artifact digest mismatch | `artifact {safe_artifact_id} bytes do not match its recorded sha256; run rehash or restore it before adding results` |
| Result/artifact run ownership conflict | `result {safe_id} run_id {safe_run_id} conflicts with artifact {safe_artifact_id} run_id {safe_artifact_run_id}` |
| JSONL/CSV selection missing | `result {safe_id} locator {display} was not found in source artifact {safe_artifact_id}` |
| CSV column not selectable | `result {safe_id} locator {display} was not selectable in source artifact {safe_artifact_id}` |
| CSV header mismatch | `result {safe_id} locator {display} selected header does not match the header at this column in source artifact {safe_artifact_id}` |
| Strict JSONL/CSV profile refusal | `result {safe_id} locator {display} could not be read under the strict profile in source artifact {safe_artifact_id}` |
| JSONL non-scalar or CSV recorded value wrong type | `result {safe_id} locator {display} selects an unsupported value in source artifact {safe_artifact_id}` |
| CSV selected cell nonnumeric/overflow | `result {safe_id} locator {display} selected cell is not a number under the csv-cell profile in source artifact {safe_artifact_id}` |
| Value mismatch | `result {safe_id} locator {display} does not match the recorded value in source artifact {safe_artifact_id}` |
| Manifest csv-cell cap | `the resulting manifest would exceed the csv-cell verification limit (10,000 entries or 16 MiB of header metadata)` |

The JSON error document for an example schema-ineligible JSONL batch is the
existing envelope with no new keys:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "results[0].locator requires schema_version 0.3 or later for a jsonl locator object; this manifest declares schema 0.1. Run 'migrate PATH --to 0.3' and retry.",
  "exit_code": 2
}
```

The text form is the same message prefixed with `ERROR: ` followed by the
`Nothing was written.` line, exit `2`, empty stderr, unchanged manifest bytes
and no backup. An unsupported TensorBoard object receives the unsupported-kind
message without a migration hint and with no submitted tag/step/occurrence
echoed.

### 4.9 Caps and bounded input proof

Bounded inputs for one batch:

| Input or object | Bound | Source |
| --- | --- | --- |
| Batch file bytes | 4 MiB | `batch_authoring.MAX_BATCH_FILE_BYTES` |
| Batch entries across all sections | 10,000 | `batch_authoring.MAX_BATCH_ENTRIES` |
| Each artifact snapshot for a batch result | 50 MiB, single protected bytearray | `checks.results.MAX_JSON_BYTES` and `locator_profiles.MAX_FILE_BYTES` |
| JSONL physical line | 1 MiB | `locator_profiles.MAX_JSONL_LINE_BYTES` |
| JSONL nesting depth | 64 | `locator_profiles.MAX_NESTING` |
| JSONL integer literal digits | 512 | `locator_profiles.MAX_INTEGER_DIGITS` |
| CSV record bytes (header or data) | 1 MiB | `checks.csv.MAX_RECORD_BYTES` |
| CSV field unescaped UTF-8 bytes | 64 KiB | `checks.csv.MAX_FIELD_BYTES` |
| CSV columns | 1,024 | `checks.csv.MAX_COLUMNS` |
| CSV data rows | 1,000,000 | `checks.csv.MAX_DATA_ROWS` |
| CSV total cells | 10,000,000 | `checks.csv.MAX_TOTAL_CELLS` |
| CSV header field code points in manifest | 65,536 | `models.MAX_CSV_CELL_HEADER` |
| csv-cell manifest eligible entries | 10,000 | `checks.CSV_CELL_MAX_ENTRIES` |
| csv-cell manifest header metadata | 16 MiB UTF-8 bytes | `checks.CSV_CELL_MAX_HEADER_BYTES` |
| JSONL line/row/column integer values | 1 to `2**63 - 1` | `models.MAX_JSONL_LINE` |

Bounded processing proof obligations for Q15/Q16:

- One protected read per artifact per batch plan. New artifacts are read once
  in the existing artifact loop; existing artifacts must not be read once per
  result. The snapshot `bytearray` is reused, not copied to `bytes`.
- One `JsonlDocument` per JSONL artifact with one `index_lines` call for all
  requested lines; one `CsvProfile` per CSV artifact with the requested row set;
  no full line table, no full row table, no second decode per result.
- For CSV, whole-file UTF-8 validation remains incremental in at most 1 MiB
  chunks and no full-file `str` is built; selected field decode remains bounded
  by the record cap. For JSONL, the existing one-string indexing and selected
  line slicing are reused; memory stays bounded by the 50 MiB snapshot plus
  the existing decoded text and selected parsed values, never by a per-line
  table.
- The batch file cap is checked before and after read; JSON duplicate keys and
  non-finite values are refused before planning. No source file is executed,
  imported, fetched, decoded as a model or written.
- A benchmark plan for Q15/Q16: on Linux, construct disposable near-cap
  fixtures (approximately 50 MiB JSONL with a dense line layout and roughly
  50 MiB strict CSV under the record/row/cell caps), with 100 structured
  results over one artifact and mixed pointer results on another artifact.
  Measure wall time and peak RSS (`VmHWM` or `resource.getrusage`) against the
  base commit using a fixed command and three runs; assert one protected read
  per artifact and one reader construction through monkeypatched counters,
  bounded RSS below a predeclared threshold, and byte/exit parity of the
  resulting manifest and validate output. Use the repository scale harness
  conventions and record host, kernel, Python and dependency versions. Do not
  claim universal memory bounds from one run; report the measured fixture and
  limitation.

## 5. No-false-clean proof obligations

Every implementation and test plan must demonstrate all of these:

1. **Recorded value verified before write against the source through existing
   read logic.** A batch cannot write a structured result unless the selected
   line/pointer or row/column/header/cell resolves through the same strict
   profile and selection order used by `validate`, and the recorded scalar or
   numeric value compares equal through the same comparator. Expose refusal
   for missing, out-of-range, blank, malformed, non-scalar, nonnumeric,
   unsupported recorded type, header mismatch and value mismatch.
2. **Source artifact digest and current bytes.** A new artifact's digest and
   size are computed from the same protected snapshot used for locator
   verification. An existing artifact must have a recorded digest, current
   bytes must match it and the artifact must be non-volatile and non-directory;
   a digest mismatch or changed identity is refused before backup. The manifest
   records the snapshot digest, so a source changed after the batch read remains
   a `hash-mismatch` finding on later validate, never a false clean.
3. **Changed source line or cell detected, with impact limited to dependent
   claims.** After a clean authored batch, changing one JSONL line or one CSV
   cell must make `validate` exit `1` with `hash-mismatch` for the artifact,
   `result-value-mismatch` for the affected result and `claim-at-risk` for
   claims whose dependency closure reaches the changed artifact/result;
   unrelated artifacts and their claims remain clean. Note the existing graph
   propagation boundary: a hash mismatch marks the artifact broken, so all
   claims citing any result on that same changed artifact are at risk, while
   only the changed result gets a value mismatch. Claims on separate
   artifacts remain clean. This is existing core semantics and must be recorded
   in Q15/Q16 tests rather than hidden.
4. **Malformed or oversized input preserves original manifest bytes.** Every
   refusal in the table, including batch file cap/entry cap, locator shape,
   schema, malformed JSONL/CSV, value mismatch, source digest mismatch,
   symlink/path escape, cap and manifest cap refusal, leaves the exact original
   manifest bytes and creates no backup or temporary file.
5. **No truncation, alias, reordering or parsing false match.** JSONL selected
   lines are parsed whole under the strict profile and line cap; CSV selected
   fields are decoded whole under record/field caps; JSON Pointer and header
   assertions are exact; duplicate JSON keys and non-finite numbers are
   refused; BOM/CRLF/CR/UTF-8 rules are the existing ones; physical line
   counting and one-based data row addressing are exact; protected path
   handling rejects symlinked parents, escaping aliases and non-canonical
   spellings; canonical manifest ordering does not reorder source lines or
   cells and does not change recorded values; a reordered batch input produces
   the same manifest bytes.
6. **Compatibility across schema versions and platforms.** Schema 0.1 and 0.2
   retain their existing behavior; 0.3 admits JSONL only; 0.4 through 0.11
   admit both supported structured kinds alongside existing pointer/other
   schemas; no schema, model, database or CLI output outside the intended
   structured batch path changes. JSONL and CSV profiles are deterministic on
   Linux, Windows and macOS; POSIX-only protected descriptor race protections
   remain documented as POSIX-only, with no new claim of Windows/macOS parity.
7. **Existing validate, assurance, claim-review and rehash semantics remain
   truthful.** Clean structured results are `value_verified` in assurance only
   when their artifact is byte-verified; a changed source lowers assurance and
   raises findings; `rehash` continues to refuse structured-locator artifacts,
   so it cannot turn a changed line or cell into an accepted value; claims are
   never rewritten; scientific validity remains not evaluated.

## 6. Design-only prototype evidence

All prototype work is under `/tmp/opencode/q14`; no tracked repository file was
changed by the prototype. Environment: Python 3.12.3, pydantic 2.14.4, editable
install from the disposable clone of base
`1ca24d269c90413f2590b06f02ad0f1bff0ec132`.

Commands run:

```text
python3 -m venv /tmp/opencode/q14/venv
/tmp/opencode/q14/venv/bin/python -m pip install -q -e '/tmp/opencode/q14-rfc[dev]' pyyaml
/tmp/opencode/q14/venv/bin/python /tmp/opencode/q14/prototype.py | tee /tmp/opencode/q14/transcript.txt
/tmp/opencode/q14/venv/bin/python -m pytest -q tests/test_batch_authoring.py tests/test_locator_profiles.py tests/test_csv_profile.py tests/test_csv_checker.py tests/test_cli_locator_0_3.py
```

Captured evidence files: `/tmp/opencode/q14/transcript.txt`,
`/tmp/opencode/q14/prototype.py` and `/tmp/opencode/q14/pytest-targeted.txt`.
Key captured results:

- Committed fixture hashes:
  - job 0 `history.jsonl`:
    `efc51dd764700a71e5e3e36f57377ed6fbbd5325d2d3f22e6f956aeba1677f97`,
    2,552 bytes.
  - job 1 `history.jsonl`:
    `16f9e67f57c2458c4280f236a73f309b56156a32575ae768863d79352a8b4fde`,
    2,549 bytes.
  - `data/processed/val.csv`:
    `a7b31b454b197cde11a29504892b481f99b5ba3ba8d395f8716b2db12ad809b4`,
    5,110 bytes, 44 data rows, 11 columns.
  - `data/processed/test.csv`:
    `2a882b6d17262947692eb507539d5cb9aa8b3535bfd86e35dc7bb347261c508d`,
    10,200 bytes, 88 data rows, 11 columns.
- Current base `flagmark experiment author-batch` structured JSONL attempt on
  schema 0.3 and structured CSV attempt on schema 0.4 both exited `2` with the
  existing unsupported-locator-kind JSON error, empty stderr, unchanged
  manifest SHA-256 and no backup. JSONL manifest SHA-256 was
  `a1472788df341bc6eafe0a04a803d0a6ac0c09a723f76f2ef48e8dfd3d0f4748`
  before and after; CSV manifest SHA-256 was
  `25d907237752440bb01c5512a962f5e28fb9e8c6460bdf65c7fe5f6d31a90b13`
  before and after.
- Existing JSON-pointer batch baseline succeeded with exit `0`, wrote result
  and claim, manifest SHA-256
  `050683dd637edec21375a9c620e09e0f7f642919d486862e204ca9625337663f` and
  backup SHA-256
  `5f3cccfb0e51bbcb83ac56d658ee801ca17a44e4d935cf59484a84736bb69c93`;
  rerun exited `0` with `written: false`, unchanged manifest and unchanged
  backup.
- Manual structured authoring through existing `result add` and `evidence add`
  (the current fallback path) produced clean `validate --strict` exit `0`,
  `assurance --json` with `results_value_verified=2` and
  `artifacts_byte_verified=2` for both JSONL and CSV experiments. `rehash --all
  --dry-run` exited `2` for both with
  `ERROR (LOCATOR_REFRESH_UNSUPPORTED)` and no write.
- JSONL drift: changed job 1 `history.jsonl` line 40 `val_rmse` from
  `44.61998` to `44.61997`. `validate --strict --json` exited `1` with
  findings `[('hash-mismatch', 'job1-history'),
  ('result-value-mismatch', 'job1-val-rmse'), ('claim-at-risk',
  'claim-job1')]`; job 0 claim was absent; `claim-review --gate` exited `1`;
  restoring exact bytes returned `validate --strict` exit `0` with zero
  findings.
- CSV drift: changed `val.csv` row 1 `progression` from `178` to `179`.
  `validate --strict --json` exited `1` with findings
  `[('hash-mismatch', 'val-csv'), ('result-value-mismatch',
  'val-row1-progression'), ('claim-at-risk', 'claim-val')]`; test claim was
  absent; `claim-review --gate` exited `1`; restoring exact bytes returned
  `validate --strict` exit `0` with zero findings.
- Schema admission through `validate_manifest`: JSONL refused on 0.1 and 0.2,
  accepted on 0.3, 0.4 and 0.11; CSV-cell refused on 0.1 and 0.3, accepted on
  0.4 and 0.11; TensorBoard refused on 0.4 and accepted by the model on 0.5
  (confirming batch must refuse it as out of scope).
- JSONL reader probes: line 40 `/train_loss` = `1401.255402`, `/val_rmse` =
  `44.983173`; line 41 out of range = `LocatorMismatch`; missing pointer =
  `MISSING`; blank line = `LocatorMismatch`; malformed selected line, bare CR,
  invalid UTF-8 and over-1-MiB line = `ProfileError`; BOM plus CRLF line parsed
  correctly.
- CSV profile probes: `val.csv` row 1 column 11 `progression` = `178`, row 2 =
  `85`; ragged, duplicate header, empty header, blank record, bare CR, invalid
  UTF-8, NUL, header-only, empty file, unclosed quote, quote in unquoted field,
  columns-over-cap, field-over-cap, record-over-cap and rows-over-cap produced
  their fixed reasons; BOM and quoted CRLF accepted; nonnumeric cell produced
  `CsvNotNumeric`; `1e999` produced `CsvNumberOverflow`; row 0 and row 46
  produced `CsvRowOutOfRange`; column 12 produced `CsvColumnOutOfRange`.
- Manifest cap probes through existing `_csv_cell_cap`: 10,000 entries not
  capped, 10,001 entries capped, 257 entries of 65,536-byte headers
  (16,842,752 bytes) capped; fixed `CSV_CELL_CAP_MESSAGE` captured.
- Design-only proposed policy simulation using existing models/readers accepted
  valid JSONL and CSV fixtures and refused line/row/column/header/pointer/
  type/extension/schema/shape/profile cases with the expected categories,
  including CSV BOM acceptance and JSONL malformed-line refusal.
- Safety probes: symlinked artifact and `../` escape both refused with exit
  `2`, unchanged manifest SHA-256 and no backup; batch file over 4 MiB and
  batch over 10,000 entries refused with exit `2`, unchanged manifest and no
  backup. Over-cap source validation produced `locator-unreadable` for both a
  JSONL line over 1 MiB and a CSV field over 64 KiB with no other findings.
- Targeted base tests: 265 passed in 18.86 seconds, exit `0` (runtime pin guard
  selected 0 guarded nodes in the targeted selection).

Limitations of this prototype: it exercises the existing readers and current
batch refusal path, and simulates the proposed eligibility/selection policy
without changing tracked code. It is not an implementation of Q15 or Q16 and
does not prove the proposed shared helper refactor or benchmark numbers; those
belong to the separate implementation gates.

## 7. Q15 and Q16 implementation and verification plan

Q15 implements JSONL authoring first on the shared result normalisation,
schema-admission and per-artifact source-context seams. Q16 adds csv-cell
authoring on the same seams after Q15; if Q15 changes shared seams, rebase and
confirm parity before Q16. Both require this RFC's unanimous design acceptance
and their own separate implementation review.

Test and verification plan:

1. **Existing JSON-pointer byte and exit parity.** Keep all existing
   `tests/test_batch_authoring.py` cases and add differential probes against
   the base commit for pointer success, dry-run, rerun no-op, conflicts, value
   mismatch, missing source, stale manifest, lock contention and Q04 refusal
   messages. Compare manifest bytes, success text/JSON, exit codes, backup
   bytes and route parity between `runevidence author-batch` and
   `flagmark experiment author-batch`. The base manifest SHA
   `050683dd637edec21375a9c620e09e0f7f642919d486862e204ca9625337663f` is the
   pointer prototype reference for its fixture; tests should pin their own
   disposable fixture bytes and not depend on `/tmp`.
2. **Accepted structured vectors.** Add JSONL schema 0.3 and CSV schema 0.4
   batch success cases with multiple results and a claim referencing results in
   the same batch, using committed fixture copies and synthetic tiny fixtures;
   include schema 0.4 through 0.11 eligibility for both kinds, value and claim
   counts, canonical key order, dry-run JSON, real apply backup, rerun no-op
   and no backup change on no-op. Assert `validate --strict` exit `0`,
   assurance `value_verified` counts and `rehash` refusal.
3. **Locator shape and schema refusals.** Cover missing/wrong/unknown kind,
   TensorBoard and other object kinds on 0.5 through 0.11, schema 0.1/0.2 JSONL
   and 0.1/0.2/0.3 CSV, extra keys, missing fields, wrong types, null/float/bool
   indices, zero/negative/overflow indices, invalid pointer grammar and CR/LF/
   U+2028/U+2029, empty/overlong/lone-surrogate header, non-scalar pointer
   target, wrong recorded value types (string/bool/null/omitted for CSV,
   container for JSONL), and non-finite batch input.
4. **Source, profile and value refusals.** Cover JSONL line out-of-range,
   blank line, malformed selected line, file-wide NUL/bare CR/UTF-8/line cap,
   duplicate key, nesting/integer/overflow/underflow, missing pointer; CSV
   empty/BOM-only/header-only/empty header/duplicate header/ragged/blank record/
   bare CR/NUL/invalid UTF-8/quote errors/record/field/columns/rows/cells/file
   caps; CSV row/column/header selection order and nonnumeric/overflow cells;
   value mismatch; extension/kind mismatch; symlink/path escape/absolute/`..`/
   `.`/empty/NUL/trailing slash; missing/unreadable/changed/directory/no-digest/
   digest-mismatch/volatile artifacts; run_id conflict; manifest csv-cell cap
   over 10,000 entries and over 16 MiB header bytes.
5. **Atomicity, stale, backup and no-write matrix.** For every refusal assert
   exit `2`, exact original manifest bytes, no new backup, no staging temp
   file, empty stderr, JSON `ensure_ascii`/`allow_nan=False` envelope keys and
   text/JSON error string equality. Include dry-run no lock/no write/no backup,
   real apply lock contention `BUSY`, unavailable lock `LOCK_UNAVAILABLE`,
   stale manifest after plan, and staged replacement failure after backup
   naming the backup. Confirm success writes the next backup generation and a
   repeated unchanged result batch writes nothing and keeps the backup bytes.
6. **Source revalidation and no-false-clean drift.** Test unchanged structured
   result resubmission with unchanged source = no-op; with changed source line/
   cell = refusal; with malformed/oversized source = refusal; after a clean
   authored batch, mutate line/cell and assert validate finding codes/subjects
   and claim-at-risk scope; restore and assert exit `0`. Include two-artifact
   isolation and the documented same-artifact hash propagation boundary.
7. **Redaction and privacy.** Use canary paths, IDs, headers, cell text, line
   content, long IDs, path-like IDs and pydantic-triggering values. Assert no
   absolute path, submitted header/cell/line text, pydantic URL/input_value,
   OS/parser exception text or traceback appears in text or JSON output;
   bounded ID rendering and `display_locator` privacy; structured errors use
   fixed messages and safe IDs. Keep existing Q04 tests green with the updated
   recognised-schema expectation.
8. **Platform, schema and docs checks.** Run existing Linux and Windows CI
   matrix (plus macOS job), minimum pydantic 2.6 job, POSIX-only protected
   path/race tests with their existing skips, CSV/JSONL encoding and newline
   vectors, route-parity tests, `test_docs_contract.py`,
   `test_public_text.py`, `scripts/check_public_text.py`, `git diff --check`
   and `python scripts/refresh_counts.py --check`. Adding tests changes
   collected counts: regenerate `docs/qualification.md` counts with
   `python scripts/refresh_counts.py` or record a real report as the script
   requires; never hand-edit count blocks. Update `docs/authoring-files.md`
   and `docs/cli-reference.md` for the accepted structured locator batch
   contract, adjust any current-facing statement that says batch refuses all
   structured objects, preserve historical RFC text, and keep schema pages
   accurate (schemas themselves do not change).

Benchmark verification for Q15/Q16: the bounded fixture and one-read/one-reader
counter test described in section 4.9, plus three matched runs on the host with
recorded environment and peak RSS. Report results and limitations; do not turn
one measurement into a universal performance claim.

## 8. Documentation impact, out-of-scope list, failure discipline and compatibility

Documentation impact:

- This RFC is the only design-stage document change.
- Q15/Q16 implementation docs update `docs/authoring-files.md` (result locator
  shapes and transactional batch section), `docs/cli-reference.md` (author-batch
  row) and any current-facing note that says batch refuses structured locator
  objects. Existing historical RFCs and release notes are not rewritten as if
  they had always said this.
- `docs/qualification.md` counts are regenerated through
  `scripts/refresh_counts.py` only if test collection changes; this design
  stage adds no tests, so current counts are unchanged.
- No schema page, migration page, manifest reference or public limiter page
  needs a semantic change beyond clarifying batch best-effort text if the
  implementation lands; no new schema version is documented.

Out of scope list:

- New locator kinds, TensorBoard/media objects, scalar/string/histogram/image/
  audio/tensor/TF2 kinds, media decoding, and future schema kinds.
- Schema 0.12, any schema/model change, manifest fields, migrations, SQLite
  authority/cache changes or workspace batch changes.
- Source execution, checkpoint loading, network access, automatic value
  capture, automatic claim rewrite, automatic rehash or source file writes.
- CSV dialect autodetection, delimiter sniffing, header guessing, Excel import,
  multi-file tables, relaxing the strict CSV profile or changing core encoding.
- Changing existing JSON-pointer batch behaviour, comparator, messages,
  ordering, dry-run/no-op output or backups; changing `validate`, `assurance`,
  `claim-review`, `rehash` or adapter outputs; new dependencies.

Failure discipline:

- Record the baseline, exact commands, exits, expected/observed output, hashes
  and panel verdicts for Q14 and for each implementation gate.
- If the design panel rejects this RFC, give it at most two bounded redesign
  attempts with recorded findings, then mark Q14 blocked with evidence and move
  on. No implementation starts before unanimous design acceptance.
- Any observed false clean, redaction leak, path safety gap or compatibility
  break is a blocker; fix under the same security-adjacent panel and do not
  weaken tests or checks to obtain green. Do not claim success from an
  incomplete run, a skipped test or a single unrepresentative benchmark.

Compatibility and security classification:

- No schema, DB, adapter, source execution or existing command output change.
  Existing JSON-pointer batch manifest bytes, ordering, idempotence and
  success/refusal bytes remain unchanged; structured support is additive only
  on schema 0.3+ for JSONL and 0.4+ for CSV-cell. Existing single-result
  `result add` and core validate behavior are reused, not reinterpreted.
- This is a design gate and security-adjacent unit because it parses untrusted
  batch JSON, reads source files through the protected reader and writes a
  manifest transactionally. Eligible panel remains Opus direct route, Sol and
  DeepSeek only, unanimous ACCEPT required; Neon, Gemini and hosted fallback
  routes are excluded. Implementation Q15/Q16 require their own review under
  the same eligibility.

## 9. Open design questions for the panel

1. **Canonical structured locator key order.** This RFC proposes normalising
   new `jsonl` and `csv-cell` objects with the existing batch nested-key sort
   (`kind, line, pointer` and `column, header, kind, row`). Is sorted-key
   canonical output preferred over model field order
   (`kind, line, pointer` and `kind, row, column, header`)? Either is
   deterministic; sorted keys reuse `_sort_nested` exactly.
2. **Shared helper seam versus smaller batch-only calls.** This RFC proposes
   factoring small selection helpers in `checks/results.py` so validate and
   batch use one selection/type verifier. Is that refactor acceptable under
   existing output-parity tests, or should Q15 call existing functions more
   directly and accept more local code in `batch_authoring.py`?
3. **Volatile existing artifacts.** This RFC proposes refusing a structured
   locator on an existing volatile artifact before write, so batch never writes
   a result that `validate` would immediately mark `locator-unverified`. The
   existing JSON-pointer path remains unchanged. Confirm this stricter policy
   for the new paths.
4. **Pre-write manifest csv-cell cap check.** This RFC proposes refusing a
   batch whose final candidate would exceed 10,000 eligible csv-cell entries or
   16 MiB of header metadata. Is that preferred over writing and letting
   `validate` report the cap finding later? The proposed behavior preserves
   the no-false-clean principle and adds no new finding code.
5. **Scope of new refusal messages versus path parity.** This RFC keeps all
   existing JSON-pointer refusal messages byte-identical, including their
   current path/value expressions, and uses safe IDs with no path or value
   expressions for new structured-locator refusals. Confirm that split, or
   specify whether Q15/Q16 should align pointer messages in a later separately
   approved change (not in Q14).
