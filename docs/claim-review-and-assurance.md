# Claim review and provenance assurance

`claim-review`, `assurance` and `assurance-gate` are read-only reports over one recorded
manifest. None of them edits `runevidence.json`, rewrites claim prose, fetches URLs, executes
referenced files, or declares a claim scientifically valid. The separate opt-in writers
`claim-correct` and `pin-bind` preview by default and, with explicit `--apply`, replace one
reviewed manifest edit after checking an expected manifest digest. For a worked example, see
the [Celeste-RL tutorial](tutorial-celeste-rl.md).

**Availability.** `claim-review` and `assurance` are included in the published `0.2.0a2`
package. `assurance-gate`, `claim-correct` and `pin-bind` are available in the current source
tree (proposed `0.2.0a3`, unpublished; not in published `0.2.0a2`).

## Claim review after evidence changes

`flagmark experiment claim-review PATH [--before BEFORE.json] [--json] [--gate]` (also
`runevidence claim-review`) checks the current manifest's artifact bytes and recorded result
values, then reports claims whose text or recorded evidence may need human review.

With `--before BEFORE.json`, where `BEFORE.json` is an earlier copy of the same manifest, the
report compares recorded assertions authoritatively and lists for each impacted claim:

- the exact claim ID, claim text and recorded source field;
- each changed result with old value, new value, artifact ID/path and JSON-pointer locator;
- each changed artifact's old and new SHA-256 and size;
- whether the old or new numeric value appears literally in the claim text.

A typical intended-change workflow is:

```bash
cp experiment/runevidence.json /tmp/review-before.json
flagmark experiment rehash experiment id:results-summary
flagmark experiment claim-review experiment --before /tmp/review-before.json
flagmark experiment claim-review experiment --before /tmp/review-before.json --gate
```

`--gate` exits `1` when any claim needs human text review or artifact integrity failed; it exits
`0` when no review candidate was detected. Locator-less or otherwise unverified results that do
not also fail an integrity check (for example MLflow adapter metrics) do not change `--gate`; the
report still shows `source_values.passed: false` and lists those results under
`source_values.unverified_results`, and `assurance` is the report to inspect for locator-verified
source values. A recorded value mismatch or other integrity error still fails `--gate` through
artifact integrity. Without `--gate`, the report is informational and exits `0` unless loading or
usage failed (`2`).

Without `--before`, the report runs the integrity checks and uses a labelled heuristic: a
numeric literal in claim text that matches no directly supporting result but is close to one
supporting result value is reported as a possible stale literal. This heuristic may miss or
misidentify text and is never treated as proof that the prose is current. A clean report means
no candidate was detected, not that the claim is scientifically valid.

The report separately states:

- **artifact integrity**: whether the current manifest's file checks passed;
- **source values**: whether recorded result values matched their artifacts and locators; results
  that were not verified (missing or changed source, no locator, unsupported or unverified source)
  are listed with their status and reason under `source_values.unverified_results`;
- **claim review**: how many claims need human text review;
- **scientific validity**: always `not_evaluated`.

Existing `supported` semantics in `claim`, `coverage` and other commands are unchanged.

## Deliberate claim-text correction

`claim-correct` is available in the current source tree (proposed `0.2.0a3`, unpublished; not in
the published `0.2.0a2` package).

`flagmark experiment claim-correct PATH --plan PLAN.json [--apply] [--dry-run] [--json]` (also
`runevidence claim-correct`) is an opt-in writer for one exact, human-supplied claim text
replacement. Default preview and explicit `--dry-run` take no writer lock, create no backup and
write nothing. `--apply` is the only way to permit a write. Combining `--apply` and `--dry-run`
is a command grammar error with exit `2`, no manifest read and no write. The command exits `0`
for success, preview or no-op and `2` for a refusal; it never returns the findings exit `1`.

The plan is one UTF-8 JSON object of at most 65,536 bytes containing exactly these four keys:

```json
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-mixed-copy-retention",
  "expected_manifest_sha256": "b99e510df21a8f580e56d027dea86eb12fd02c0205cc68dc42edd97ba5088ef6",
  "claim": "The complete replacement claim sentence, supplied by a human."
}
```

- `format` must be `runevidence-claim-text-correction-plan-v1`.
- `claim_id` is the exact literal ID of exactly one recorded claim entry. It is not trimmed or
  interpreted as a pattern, and a blank or whitespace-only value is refused.
- `expected_manifest_sha256` is a 64-hex-character SHA-256 of the exact `runevidence.json`
  bytes reviewed by the human. Either hex case is accepted and normalized to lowercase. It is
  not a fingerprint digest, schema version, artifact digest or shortened token.
- `claim` is the complete literal replacement text and must contain at least one
  non-whitespace character. The command never generates prose, substitutes numeric values,
  parses numbers out of the old claim, changes result values or clears review candidates.

Obtain the digest with an ordinary local hashing tool before writing the plan:

```bash
sha256sum experiment/runevidence.json
```

In Windows PowerShell, `Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json`
prints the same digest in uppercase; the plan accepts either case. Any manifest edit or `rehash`
changes this digest, so recompute it before preparing another plan.

The plan file is opened read-only with non-blocking and close-on-exec flags where available,
checked with `fstat` on the opened descriptor for a regular file, and read in bounded chunks. A
symlink whose target is a regular file is accepted; a symlink to a directory, FIFO, device or
other non-regular file, a dangling or looping symlink, and any open, `fstat` or mid-read
`OSError` are refused as `INVALID_PLAN` without blocking or a traceback. Duplicate object keys,
non-finite constants, missing or extra keys, wrong types, bad hex digests and over-65,536-byte
plans are also `INVALID_PLAN`, refused before any manifest read or write.

With `--apply`, the command takes the existing folder admission lock before loading the
manifest, verifies the exact current manifest byte digest against the plan, requires exactly
one matching claim ID, and applies the existing `evidence edit` validation to an in-memory raw
copy. Only the target claim's `claim` text changes; its ID, `supports`, `contradicts`,
`source`, `metadata` and every other manifest section remain unchanged. The command then
rechecks the current manifest bytes, writes or reuses the newest manifest backup generation
(`runevidence.json.bak`, `.bak.2`, and so on) and performs one staged atomic replacement through
the existing `save_raw` path. A newly written generation reports `backup_created: true`; a
newest existing regular non-alias generation holding the exact current bytes is reused without
creating another file, reports `backup_created: false` and prints `already saved in` wording.
Earlier backup generations are never overwritten or deleted.

Preview reports the exact old and new claim text, the current manifest SHA-256 and the
prospective result SHA-256 without writing or creating a backup. A plan whose expected digest no
longer matches the current manifest refuses `STALE_MANIFEST` before any no-op check, including
when an already-applied plan is reused without refreshing `expected_manifest_sha256`. A plan
whose expected digest matches current bytes and whose text already equals the claim returns
exit `0` with `changed: false`, `written: false`, `backup: null` and `backup_created: false`,
writes nothing and creates no backup. If the pre-backup current-byte recheck sees a changed or
unreadable manifest, the command refuses `STALE_MANIFEST` with no backup.

On hosts with POSIX directory flock, `--apply` uses the same cooperative folder admission lock
as existing writers: a held lock refuses `BUSY` and an unavailable lock refuses
`LOCK_UNAVAILABLE` before any manifest read or write. Hosts without directory flock, including
Windows, keep the legacy unlocked writer behavior: no serialization parity is claimed, and
cooperating or non-cooperating writers can still race. The replacement is not an atomic
compare-and-swap, and a non-cooperating writer can still race between the final byte check and
replacement.

Successful `--json` output is one `runevidence-claim-correct-v1` document with keys in this
order: `format`, `ok`, `dry_run`, `written`, `changed`, `claim_id`, `old_claim`, `new_claim`,
`expected_manifest_sha256`, `current_manifest_sha256`, `result_manifest_sha256`, `backup`,
`backup_created`, `human_review`, `evidence_verification`, `scientific_validity`, `exit_code`.
It is ASCII-escaped pretty JSON (`ensure_ascii=True`, `allow_nan=False`, `indent=2`) followed by
one LF. Text preview prints `Claim "<id>" text would change:`, the old and new claim lines, the
current and prospective manifest SHA-256 line, the evidence boundary footer and
`Dry run: nothing was written. No backup was made.`. Text apply reports `text changed.`, the
same old/new and digest lines, the `Saved the previous manifest to <backup>` or
`The previous manifest is already saved in <backup>` line, and the evidence boundary footer. Text
no-op reports `already has the requested text.` and `(unchanged)` with the mode-specific
nothing-written line. No output includes the manifest path, plan path or other filesystem path.

The command echoes only `claim_id`, old and new claim text and digests on success, and distinguishes
three separate claims:

- `human_review: "human_supplied_claim_text"`: a human supplied the exact replacement wording for
  one named claim.
- `evidence_verification: "not_performed"`: the command did not check artifact bytes, locators,
  numeric result values or provenance pins.
- `scientific_validity: "not_evaluated"`: no scientific truth, freshness or semantic adequacy
  was judged. A human decides whether the wording and recorded value are justified.

A corrected claim can stop appearing as a current heuristic `claim-review` candidate, while a
`claim-review --before` report against the pre-correction snapshot continues to list the changed
claim until the caller refreshes that saved baseline. A clean `validate` or `claim-review`
result after correction still means recorded consistency only, not scientific validity. An
independent later source mutation remains a validation and review finding and is never cleared
by `claim-correct`.

Refusals use the same `runevidence-claim-correct-v1` format with `ok: false`, `code`, the fixed
redacted `error` sentence, `exit_code: 2`, and `backup` last only for `SAVE_FAILED`. Text
refusals are exactly one line `ERROR (CODE): <fixed sentence>`. Messages never include the
manifest path, plan path, raw input, claim text, claim ID, OS error, exception text, traceback or
filesystem listing. The fixed codes are:

| Code | Trigger | Write and backup effect | Fixed `error` sentence |
| --- | --- | --- | --- |
| `INVALID_PLAN` | Unreadable, non-regular, over-cap, malformed, duplicate-key, key/type/digest-invalid or whitespace-only plan, or open/fstat/read error | No manifest read, no lock, no write, no backup | `The claim correction plan is malformed, unavailable or too large; nothing was written.` |
| `MANIFEST_INVALID` | Missing, unreadable, invalid UTF-8/JSON, duplicate-key, non-finite or schema-invalid manifest | No write, no backup | `The manifest could not be loaded; nothing was written.` |
| `STALE_MANIFEST` | Expected digest differs from loaded bytes, or the pre-backup current-byte recheck fails or differs | No write, no backup | `The manifest changed since the plan was prepared; nothing was written. No backup was made.` |
| `CLAIM_NOT_FOUND` | No evidence entry has the planned ID | No write, no backup | `The manifest has no claim with the planned ID; nothing was written.` |
| `AMBIGUOUS_CLAIM` | More than one evidence entry has the planned ID | No write, no backup | `The manifest has more than one claim with the planned ID; nothing was written.` |
| `INVALID_EDIT` | Existing evidence edit validation rejects the in-memory edit | No write, no backup | `The planned claim text is not valid for this manifest; nothing was written.` |
| `BUSY` | Another cooperating writer holds the folder admission lock | No manifest read, no write, no backup | `another RunEvidence writer is updating the manifest. Nothing was written.` |
| `LOCK_UNAVAILABLE` | POSIX writer admission cannot resolve or lock the folder | No manifest read, no write, no backup | `the manifest folder could not be locked. Nothing was written.` |
| `BACKUP_FAILED` | Next backup generation could not be created | Manifest not replaced, no earlier backup touched | `The previous manifest could not be backed up; the manifest was not replaced.` |
| `SAVE_FAILED` | Staged replacement could not complete, including `save_raw` stale-byte `OSError` | Manifest not replaced by this command; a created or reused backup remains and is named by base filename | `The manifest could not be replaced. The previous manifest is saved in {backup}.` |

`claim-correct` changes no existing command's output, bytes or exit codes, adds no manifest
schema field or version, and does not change JSON or SQLite authority. It never reads or writes
source artifact files; an artifact mutation remains for `validate` and `claim-review` to report.

## Local provenance-pin binding

`pin-bind` is available in the current source tree (proposed `0.2.0a3`, unpublished; not in the
published `0.2.0a2` package).

`flagmark experiment pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]` (also
`runevidence pin-bind`) is an opt-in local writer that binds one existing recorded artifact to
one declared `metadata.provenance_pins` entry. Preview is the default and writes nothing; only
`--apply` permits the locked metadata update. The command exits `0` for preview, apply or a
verified no-op and `2` for a refusal; it never exits `1`.

The plan is one UTF-8 JSON object of at most 65,536 bytes with exactly these five keys:

```json
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c"
}
```

- `format` must be `runevidence-provenance-pin-binding-plan-v1`.
- `run_id`, `pin_name` and `artifact_id` are exact literal non-blank UTF-8 strings. They are
  not trimmed, case-folded, interpreted as patterns or treated as paths; `pin_name` is compared
  only with the `name` field of metadata pin objects and `artifact_id` only with recorded
  artifact IDs.
- `expected_manifest_sha256` is 64 hex characters of the exact reviewed `runevidence.json`
  bytes. Either hex case is accepted and normalized to lowercase. Compute it with
  `sha256sum experiment/runevidence.json` or
  `Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json`, and recompute it after
  every manifest change.

The plan reader follows the same bounded safety shape as `claim-correct`: open read-only with
non-blocking and close-on-exec flags where available, `fstat` the opened descriptor for a
regular file, and read in bounded chunks. A symlink to a regular file is accepted; a FIFO,
directory, device, dangling or looping symlink, a missing plan, an open/fstat/read error, a
non-UTF-8 file, duplicate object keys, non-finite constants, missing or extra keys, wrong
format, blank identifiers and bad hex are fixed `INVALID_PLAN` refusals with no manifest read
or write.

Preview checks the loaded manifest snapshot and reports the prospective result digest without
taking the writer lock, writing or creating a backup. `--dry-run` is an explicit synonym for
preview; `--apply` and `--dry-run` together are a usage error on stderr with exit `2`. With
`--apply`, the command takes the existing folder admission lock where POSIX directory `flock`
is available, loads the manifest under the lock, compares its bytes against
`expected_manifest_sha256` in constant time, and evaluates in this fixed order:

1. Plan validity, then manifest load through the existing validated loader (`MANIFEST_INVALID`
   with path-bearing loader diagnostics discarded from output).
2. Reviewed manifest digest (`STALE_MANIFEST`, before any no-op or write).
3. Exactly one run with `id` equal to `run_id` (`RUN_NOT_FOUND`, `AMBIGUOUS_RUN`).
4. Run metadata and `provenance_pins` list, then exactly one pin object whose `name` equals
   `pin_name` (`PIN_NOT_FOUND`, `AMBIGUOUS_PIN`, `INVALID_PIN` for a non-list or malformed pin).
5. Pin `sha256` must be a 64-hex string and any existing `artifact_id` must be absent, `null`,
   the planned ID, or a string. A non-string non-null `artifact_id` is `INVALID_PIN`; any
   existing string naming a different artifact, including a dangling or blank string, is
   `ALREADY_BOUND`. There is no automatic rebinding in v1.
6. Exactly one recorded artifact with `id` equal to `artifact_id` (`ARTIFACT_NOT_FOUND`,
   `AMBIGUOUS_ARTIFACT`).
7. Target-artifact-only verification of present bytes. Only the named artifact is checked, and
   it reuses the existing protected snapshot and targeted check path without a manifest-wide
   `check_files` pass or a second hasher. The target must be a non-volatile file artifact with
   a recorded 64-hex digest, present through containment rules, readable through the protected
   reader, and within its applicable existing cap. Directory, volatile, digest-less, missing,
   unreadable, path-refused, non-regular or over-cap targets, and any other error finding
   naming the target artifact from the artifact check or its targeted result checks (including
   `locator-unreadable` cap findings), refuse `ARTIFACT_NOT_VERIFIABLE`. Present bytes that
   fail the recorded digest or recorded size (`hash-mismatch` or `size-mismatch`) refuse
   `ARTIFACT_STALE`. Recorded and declared digests are normalized to lowercase for comparison;
   raw manifest bytes are not normalized or otherwise changed.
8. Three-way digest agreement: the verified present-byte digest must equal the declared pin
   digest. A difference refuses `PIN_DIGEST_MISMATCH`; the declared digest is never rewritten
   and the artifact digest is never re-recorded here.
9. Repeat/no-op: if the pin already names the same artifact and all checks pass, the command
   returns exit `0` with `changed: false`, `written: false`, `backup: null` and
   `backup_created: false`, writes nothing and creates no backup. An already-bound pin whose
   artifact is now stale refuses `ARTIFACT_STALE` instead of a misleading no-op.
10. Candidate edit: only that pin object's `artifact_id` is set. An absent key is appended as
    the last key of that pin object; an existing `null` or matching key is updated in place.
    The complete candidate is validated through the existing manifest schema and link-type
    validation and serialized through `dump_raw`; any validation or serialization failure is
    `INVALID_EDIT` with no write. Every other metadata key, key order, pin, reference and
    manifest section stays logically unchanged.
11. Bounded write: the command rechecks the current manifest bytes, reuses the newest existing
    regular non-alias backup generation holding exactly those bytes or creates the next
    `runevidence.json.bak` / `.bak.N` generation, and performs one staged replacement through
    `save_raw` with the original snapshot as `expected_bytes`. A pre-backup change or read
    failure refuses `STALE_MANIFEST` with no backup; a backup failure refuses `BACKUP_FAILED`
    before replacement; a replacement failure after backup refuses `SAVE_FAILED` and names
    only the backup base filename.

Refusals exit `2`, write nothing and create no backup. Messages are fixed, value-free
sentences with no manifest or plan path, identifier, digest, OS error text or traceback. The
full refusal catalogue is:

| Code | Trigger | Fixed `error` sentence |
| --- | --- | --- |
| `INVALID_PLAN` | Unreadable, non-regular, oversize, malformed, duplicate-key, wrong-key, wrong-format, bad-hex or blank-field plan | `The provenance-pin binding plan is malformed, unavailable or too large; nothing was written.` |
| `MANIFEST_INVALID` | Missing, unreadable, invalid UTF-8/JSON/schema, duplicate-key or invalid manifest | `The manifest could not be loaded; nothing was written.` |
| `STALE_MANIFEST` | Expected manifest digest differs, or the pre-backup current-byte recheck fails or differs | `The manifest changed since the plan was prepared; nothing was written. No backup was made.` |
| `RUN_NOT_FOUND` | No run has the planned exact ID | `The manifest has no run with the planned ID; nothing was written.` |
| `AMBIGUOUS_RUN` | More than one run has the planned exact ID | `The manifest has more than one run with the planned ID; nothing was written.` |
| `PIN_NOT_FOUND` | Run metadata or pin list absent, or no pin has the planned exact name | `The planned run has no provenance pin with the planned name; nothing was written.` |
| `AMBIGUOUS_PIN` | More than one pin in the run has the planned exact name | `The planned run has more than one provenance pin with the planned name; nothing was written.` |
| `INVALID_PIN` | Pin list not a list, selected pin lacks a 64-hex `sha256`, or existing `artifact_id` is a non-null non-string | `The planned provenance pin or pin list is malformed; nothing was written.` |
| `ALREADY_BOUND` | Pin already names a different artifact ID, including a dangling or blank string | `The planned provenance pin already names a different artifact; nothing was written.` |
| `ARTIFACT_NOT_FOUND` | No artifact has the planned exact ID | `The manifest has no artifact with the planned ID; nothing was written.` |
| `AMBIGUOUS_ARTIFACT` | More than one artifact has the planned exact ID | `The manifest has more than one artifact with the planned ID; nothing was written.` |
| `ARTIFACT_NOT_VERIFIABLE` | Directory, volatile, digest-less, missing, unreadable, non-regular, path-refused, over-cap or other target-artifact error finding | `The planned artifact is not a present, readable, non-volatile regular file with a recorded digest; nothing was written.` |
| `ARTIFACT_STALE` | Present artifact bytes differ from recorded digest or recorded size | `The planned artifact bytes no longer match the recorded artifact digest; nothing was written.` |
| `PIN_DIGEST_MISMATCH` | Verified artifact digest differs from declared pin digest | `The verified artifact digest differs from the declared pin digest; nothing was written.` |
| `INVALID_EDIT` | Existing manifest validation or serialization rejects the candidate | `The planned pin binding is not valid for this manifest; nothing was written.` |
| `BUSY` | Another cooperating writer holds the folder admission lock | `another RunEvidence writer is updating the manifest. Nothing was written.` |
| `LOCK_UNAVAILABLE` | POSIX admission lock cannot be obtained for a reason other than contention | `the manifest folder could not be locked. Nothing was written.` |
| `BACKUP_FAILED` | Next backup generation cannot be created | `The previous manifest could not be backed up; the manifest was not replaced.` |
| `SAVE_FAILED` | Staged replacement cannot complete, including `save_raw` stale-byte failure | `The manifest could not be replaced. The previous manifest is saved in {backup}.` |

Successful `--json` output is one `runevidence-provenance-pin-bind-v1` document with keys in
this order: `format`, `ok`, `dry_run`, `written`, `changed`, `run_id`, `pin_name`,
`artifact_id`, `declared_sha256`, `recorded_artifact_sha256`, `verified_artifact_sha256`,
`expected_manifest_sha256`, `current_manifest_sha256`, `result_manifest_sha256`, `backup`,
`backup_created`, `local_verification`, `scientific_validity`, `exit_code`. It is
ASCII-escaped pretty JSON (`ensure_ascii=True`, `allow_nan=False`, `indent=2`) followed by one
LF. `local_verification` is always `"artifact_bytes_match_declared_pin_digest"` and
`scientific_validity` is always `"not_evaluated"`; digest fields are lowercase 64-hex. Text
preview prints `Pin "<pin>" on run "<run>" would name artifact "<artifact>".`, the declared
and verified digest lines, the current and prospective manifest digest line, the local
verification and scientific validity footer, and
`Dry run: nothing was written. No backup was made.`. Text apply prints `is now bound to
artifact`, the same digest lines, the `Saved the previous manifest to <backup>` or
`The previous manifest is already saved in <backup>` line, and the same footer. Text no-op
prints `already names artifact ... with matching verified bytes.`,
`Manifest sha256: "<digest>" (unchanged)`, the footer, and the mode-specific nothing-written
line. Identifiers and digests in text are JSON-escaped with `ensure_ascii=True`, so control
characters or newlines in a recorded pin name cannot forge lines. Refusal JSON adds `backup`
last only for `SAVE_FAILED`; text refusals are exactly one line `ERROR (CODE): <fixed sentence>`.

Limits of this v1 command:

- **Permanent already-bound refusal.** A dangling or blank existing `artifact_id` string is
  `ALREADY_BOUND`; a malformed non-string value or malformed pin/list is `INVALID_PIN`. Repair
  an intentionally bad existing binding with `run --edit` (or regenerate the manifest from a
  fresh scan), then review the updated manifest and prepare a fresh plan. There is no
  automatic rebinding and no rebind flag in v1.
- **Artifact bytes are checked once and are not covered by the writer lock.** Present bytes
  are read and checked through the existing protected path at command time; the writer
  admission lock serializes cooperating manifest writers only, not the artifact source file.
  The binding records what was verified at apply time, not a frozen copy or perpetual truth.
  A later byte mutation remains a `validate` and `assurance` finding, and preview is
  re-evaluated under the lock at apply time rather than trusted.
- **Windows and hosts without POSIX directory flock keep the legacy unlocked writer
  boundary.** The command takes no folder admission lock there, does not claim `BUSY` or
  serialization parity, and a non-cooperating writer can still race between the final byte
  check and replacement. The pre-backup stale-byte recheck and `save_raw` stale-byte check
  still refuse ordinary intervening changes, every backup generation is kept, and no Windows
  parity is newly claimed beyond the existing single-writer save path.
- **Parent-symlink refusal and the parent-component race check are POSIX-only.** The
  protected reader walks parent components through directory descriptors only where
  `os.open`, `os.stat` and `os.readlink` support directory descriptors (POSIX); there a
  parent directory symbolic link is refused as `symlinked-parent`. On Windows and other
  hosts without that support, the leaf keeps the no-follow, non-blocking open, but the
  parent-component race and post-read re-stat are unavailable and a parent directory
  symbolic link is followed instead of refused as `symlinked-parent`. No Windows or macOS
  parity is claimed for parent-symlink detection.
- **No broad resolution.** The command never fetches URLs or remote resources, never searches
  for files by filename, never rewrites declared or recorded digests, never executes artifact
  contents and never claims scientific truth. Hash agreement only records local byte
  agreement with the declared pin at apply time and leaves `scientific_validity` as
  `not_evaluated`.
- **No schema or persisted format change.** Only the existing optional
  `metadata.provenance_pins[].artifact_id` field is written. No new schema version, migration,
  SQLite cache table, adapter change or global config is introduced.

The Q19 tutorial's manual binding route uses a 20-line, 707-byte helper and a 38-line,
1,386-byte whole-metadata edit payload. On the same identifiers and manifest digest, the
five-key pretty-printed binding plan is 7 lines and 267 bytes, distinct from the 10-line,
211-byte artifact-add batch that records the local file first. Those byte counts describe the
example inputs, not a required formatting style; the plan format accepts any valid JSON with
the five keys and at most 65,536 bytes.

## Evidence assurance report

`flagmark experiment assurance PATH [--json]` (also `runevidence assurance`) categorises every
recorded artifact, result, analysis-summary run and declared provenance pin:

- **recorded and byte-verified present artifact**: the artifact is a non-volatile file with a
  recorded digest, the integrity check reports no error for it, and the present bytes were
  hashed and matched.
- **recorded metric value with verified locator**: the result has a recorded locator, the
  integrity check reports no error or unverified warning for the result, and its source artifact
  is byte-verified.
- **declared but unverified provenance pin**: a `metadata.provenance_pins` entry without a named
  present byte-verified artifact, or whose named artifact is absent or failed its check. A pin
  with a present byte-verified artifact whose digest differs is reported as `declared_mismatch`.
- **unsupported or unknown upstream evidence**: results without a locator, locator results on
  unverified or missing sources, directory artifacts not checked by this report, and malformed
  pin records.

`metadata.provenance_pins` on a run is a list of objects with a non-empty `name`, a 64-hex
`sha256`, optional `artifact_id` naming a manifest artifact, and optional `notes`. A pin is
marked `verified_present_bytes` only when the named artifact is present, byte-verified and its
verified digest equals the declared digest. Otherwise it remains declared-only and cannot form
an apparently complete verified chain. The report also displays each
`metadata.role: "analysis-summary"` run with its `source_artifacts`, recorded
`contributing_runs`, notes and summary result locators.

The command never fetches the absent upstream source, never executes scripts or deserialises
checkpoints, and leaves JSON authority and SQLite read-only cache behaviour untouched.

## Assurance policy gate

`assurance-gate` is available in the current source tree (proposed `0.2.0a3`, unpublished; not
in the published `0.2.0a2` package).

`flagmark experiment assurance-gate PATH --policy POLICY [--policy POLICY ...]` (also
`runevidence assurance-gate`) is an opt-in, read-only CI policy gate over the same existing
assurance report. It reuses the existing loader, checks and `assurance()` categories without a
second verifier, writes nothing, takes no lock, uses no database and makes no network access.
Default `validate`, `assurance` and `claim-review` output, exits and semantics are unchanged.
Selectors and policies are explicit; there is no default or inferred policy.

### Policies and results

`--policy` is required and repeatable. Duplicate names are deduplicated. Each value must be an
exact, case-sensitive member of the fixed set:

| Policy | Selected rows | Passing condition | Failing assurance statuses |
| --- | --- | --- | --- |
| `verified-results` | `results` rows | `status` is `value_verified` and `value_verified` is `true` | `no_locator`, `value_not_verified`, `value_unverified`, `source_artifact_not_recorded`, `source_not_verified` |
| `verified-artifacts` | `artifacts` rows | `status` is `byte_verified` and `byte_verified` is `true` | `not_verified`, `existence_only`, `directory_not_checked` |
| `verified-provenance-pins` | `provenance_pins` rows | `status` is `verified_present_bytes` | `declared_unverified`, `declared_mismatch`, `invalid_declared_pin` |

Unknown, wrong-case, whitespace, comma-joined or empty policy names fail with fixed
`INVALID_POLICY` exit `2`; the error lists the valid names and never echoes the submitted value.
The output `gate.policies` list uses canonical order: `verified-results`, `verified-artifacts`,
`verified-provenance-pins`.

`verified-provenance-pins` checks existing recorded pins only and cannot require a manifest to
declare pins. A manifest, run or selection with zero pins is `EMPTY_SCOPE` exit `2`, never a
vacuous pass. Declared-only pin rows fail only when `verified-provenance-pins` is requested;
`verified-results` and `verified-artifacts` do not fail merely because an unselected pin is
declared-only. A locator-less result (for example an MLflow metric) is never counted as
checked and fails `verified-results` with `no_locator` when selected. Directory artifacts are
never scanned by this gate and fail selected `verified-artifacts` with `directory_not_checked`
on every platform. Volatile or digest-less files fail as `existence_only`.

### Selection rules

Selectors are optional exact recorded IDs and may be repeated. At most one family is allowed per
invocation, and the family must be valid for every requested policy:

| Selector | Allowed policies | Selected rows |
| --- | --- | --- |
| none | all | Every row of each policy's category in the manifest (`mode: manifest`, `ids: []`). |
| `--run ID` | all | Rows whose `run_id` is a selected run ID. Artifacts with no `run_id` are not selected by `--run`. |
| `--result ID` | `verified-results` only | Those exact result rows. |
| `--artifact ID` | `verified-artifacts` only | Those exact artifact rows. |
| `--claim ID` | `verified-results` only | Result rows targeted by the claim's direct links: inline `supports` and `contradicts`, plus typed `supports`/`contradicts` relationships whose source is that claim ID. Non-result targets such as artifacts or runs are ignored for row selection and never checked by this gate. |

`--claim` covers only direct claim targets and is rejected with `CONFLICTING_SELECTION` when
combined with `verified-artifacts` or `verified-provenance-pins`; use `--run`, `--artifact` or
`verified-results` as appropriate. Empty selector values are `INVALID_SELECTION`. Mixing
families, including e.g. `--run` with `--result`, and incompatible selector/policy combinations
are `CONFLICTING_SELECTION`. Unknown IDs or an ID of the wrong recorded kind are `UNKNOWN_ID`;
neither error echoes the submitted value. `selection.ids` is sorted and deduplicated.

Empty selection fails closed with `EMPTY_SCOPE` exit `2` and no gate result document. With
multiple IDs, emptiness is fail-closed per selected run and per selected claim: every selected
run must contribute at least one row for every requested policy, and every selected claim must
have at least one direct result target for `verified-results`. Selecting two runs where only one
has results is therefore `EMPTY_SCOPE`, not a pass over the non-empty subset.

### Exit codes, integrity precondition and JSON envelopes

- Exit `0`: every requested policy passes on non-empty selected rows, and the manifest-wide
  integrity precondition reports no errors. This is a limited policy result, not a scientific
  truth verdict.
- Exit `1`: one or more selected rows fail a requested policy, or manifest integrity reports
  errors. The manifest-wide integrity result is a precondition: if it reports errors, the gate
  exits `1` even when the selected rows themselves appear verified, so a selected subset cannot
  hide unrelated manifest errors. Warnings alone do not fail the precondition. A directory
  artifact anywhere produces the existing `not-a-file` manifest error and therefore fails every
  evaluated policy as an integrity precondition even outside the selection; a zero-row
  selection still fails earlier with `EMPTY_SCOPE`. This is documented, not a platform skip.
- Exit `2`: the gate cannot evaluate the request. Semantic failures use fixed codes
  `INVALID_POLICY`, `INVALID_SELECTION`, `CONFLICTING_SELECTION`, `UNKNOWN_ID`, `EMPTY_SCOPE` or
  `ASSURANCE_ERROR`. Missing `PATH`, missing `--policy`, unknown options or missing option values
  are ordinary argparse usage errors on stderr with exit `2` and no gate JSON document. Missing,
  unreadable, corrupt or schema-invalid manifests reuse the existing loader report exactly as
  `assurance` does (text loader findings or validate-shaped JSON with `exit_code: 2`), with no
  gate success document and no policy evaluation. Unexpected report-building errors and a broken
  output pipe map to fixed `ASSURANCE_ERROR` exit `2` rather than a traceback or findings exit
  `1`. A host or platform limitation that prevents the existing read-only load or assurance path
  fails closed with exit `2`; the gate has no platform-specific branch and its support claim is
  the same core read-only surface as `assurance` (Python 3.10+, Linux, Windows and advisory
  macOS).

Successful evaluation with `--json` prints one `runevidence-assurance-gate-v1` document with
top-level keys `format`, `manifest`, `gate`, `assurance`, `scientific_validity` and `note`.
`gate` contains `passed`, `exit_code` (`0` or `1`), `policies`, `selection` (`mode` and `ids`),
`scope_counts`, `failing_count` and `failures`. Each failure entry has `policy`, `kind`, `id`,
`run_id`, `index`, `name`, `status` and `reason` (unused values are `null`); failures are ordered
manifest-integrity first, then requested policies in canonical order, then rows in assurance
report order. The embedded `assurance` value is the complete existing
`runevidence-assurance-v1` report. `scientific_validity` is always `"not_evaluated"`.

Semantic errors with `--json` print one `runevidence-assurance-gate-error-v1` document with
`format`, `ok: false`, `exit_code: 2` and `error` (`code` and fixed `message`). Messages never
include submitted policy names, selector values, IDs, paths, OS errors, exception text or
tracebacks. Without `--json`, semantic errors print one fixed line
`ERROR (<CODE>): <fixed message>` and exit `2`.

Manifest paths and loader diagnostics behave exactly as `assurance` does: there is no hidden
redaction and no gate-specific `--redact-manifest-path` flag. Both the recorded manifest path
and the embedded assurance findings (including paths and parser text where `assurance` shows
them) remain visible. Redaction with a different contract would need its own design.

### Text output and bounds

Without `--json`, the text form prints `Manifest:`, `Gate: PASS|FAIL (exit 0|1)`, `Policies:`,
`Selection:`, `Scope counts:`, `Manifest integrity:` and `Failures:`, followed by up to 50
failure entries and `and N more failures (use --json)` when truncated, then
`Scientific validity: not evaluated` and a fixed read-only explanation and footer. Displayed
values are JSON-escaped with ASCII escapes and bounded per field, so control characters,
newlines, ANSI escapes and HTML-like text cannot forge lines. The whole text document is
bounded to 16,384 characters with an explicit truncation marker pointing to `--json`. Text and
JSON agree on pass/fail, exit, policy names, selection, scope counts, integrity status and
failure count; JSON remains the complete authoritative document.

### Scope boundaries

The gate does not evaluate scientific validity, claim truth, reproducibility, metric
meaningfulness, freshness or comparison fairness, and never rewrites claim prose. There is no
workspace-level policy gate in v1; that remains deferred to a separate design. The Q05 workflow
and Action assurance diagnostic remains non-gating and unchanged; projects that want an
explicit policy can opt into this experiment-scope command separately.
