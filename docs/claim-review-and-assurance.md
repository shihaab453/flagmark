# Claim review and provenance assurance

`claim-review`, `assurance` and `assurance-gate` are read-only reports over one recorded
manifest. None of them edits `runevidence.json`, rewrites claim prose, fetches URLs, executes
referenced files, or declares a claim scientifically valid. The separate opt-in
`claim-correct` command previews by default and, with explicit `--apply`, replaces exactly one
human-supplied claim text after checking an expected manifest digest. For a worked example,
see the [Celeste-RL tutorial](tutorial-celeste-rl.md).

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
