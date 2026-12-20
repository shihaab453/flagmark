# Deliberate claim-text correction RFC (Q12)

Status: design proposal, documentation only. Amendment 1, 20 December 2026,
folds design-review clarifications into the proposal as recorded in section 7;
it approves nothing. Nothing in this document changes source, tests, schemas,
adapters, database, release or authority by itself. It is written against
`main` at `e9c50f70121c3f013e666091ab0198610dedf6e0`, which includes the merged
Q01, Q02, Q04, Q05 and Q28 work. The prototype used a disposable clone outside
the repository at that base and added no tracked code.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. The unit adds an opt-in
manifest writer with its own input envelope, protected writer admission,
stale-base checks, backup generation, atomic replacement and redacted refusal
messages. It therefore uses only the restricted three-seat security-adjacent
panel: Opus on the direct route, Sol and DeepSeek. Neon/Gemini and any hosted
fallback are excluded for this unit, including its implementation and security
review; the ordinary four-seat panel is not eligible. An unavailable seat is
recorded as unavailable, never as an acceptance, and no other seat is
substituted. No implementation is authorised until all three eligible seats
accept this RFC unanimously. Design acceptance is not implementation
acceptance.

## 1. Summary and decision

A source metric change can be accepted with `rehash`, which updates the
recorded digest and result value but does not rewrite claim prose. The
existing `claim-review --before` report then names the impacted claim and its
old and new values, but there is no standard way to apply a deliberate, exact,
human-supplied correction to the claim text with a preview, an expected old
manifest byte digest, stale-state refusal, and an auditable backup.

The proposed narrow capability is one opt-in experiment command:

```text
flagmark experiment claim-correct PATH --plan PLAN.json [--apply] [--json]
runevidence claim-correct PATH --plan PLAN.json [--apply] [--json]
```

The plan is one small JSON object containing a fixed format identifier, one
claim ID, the SHA-256 of the exact manifest bytes the human reviewed, and the
complete replacement claim text. Without `--apply` the command previews only:
it takes no lock, writes nothing, creates no backup and returns exit `0` or a
refusal exit `2`. With `--apply` it holds the existing protected writer
admission lock, verifies the expected manifest digest, locates exactly one
claim, applies the existing evidence-edit validation to the claim text,
creates or reuses the next manifest backup generation, and performs one staged
atomic replacement. It never invents, substitutes or generates claim prose,
never changes numeric result values, never verifies scientific truth and never
marks a claim authenticated or its science evaluated.

The command is new and opt-in rather than an extension of `claim-review`, which
stays strictly read-only, or `evidence edit`, which keeps its existing general
patch semantics and byte output. One invocation corrects one claim text. No
manifest schema version, field or referenced-claim format changes, and no
existing command's default output, bytes or exit codes change.

## 2. Current-code and contract inventory

### 2.1 Read-only claim review

`cmd_claim_review` at `src/runevidence/cli.py:1120` loads the current manifest
through `_load_or_report`, optionally loads a `--before` snapshot, and calls
`claim_review` at `src/runevidence/run_claim_review.py:422`. It prints
`runevidence-claim-review-v1` JSON with `--json` or the text formatter
`format_claim_review` at `src/runevidence/run_claim_review.py:471`. It takes no
writer lock, makes no backup and never edits `runevidence.json` or any source
artifact.

- With `--before`, `_before_after_review` at
  `src/runevidence/run_claim_review.py:255` compares recorded manifest objects
  through the existing impact-diff logic. For each impacted claim it reports
  the exact claim ID, text and source; changed result old/new values, locator
  and artifact path; changed artifact old/new SHA-256 and size; and heuristic
  old/new literal presence from `_heuristic_for_changes` at
  `src/runevidence/run_claim_review.py:223`. Reasons include `claim_added`,
  `claim_removed`, `claim_changed`, `dependency_changed` and
  `review_candidate`. A corrected claim remains in the `--before` diff against
  the old snapshot until the caller saves a new baseline.
- Without `--before`, `_current_heuristic_review` at
  `src/runevidence/run_claim_review.py:321` runs the normal integrity checks
  and marks a claim when an integrity finding names it or when a numeric
  literal in its text matches no directly supporting numeric result and is
  within `max(0.01, abs(value) * 0.01)` of one. It is explicitly labelled a
  heuristic that may miss or misidentify text.
- `--gate` exits `1` when any claim needs review or artifact integrity failed;
  otherwise it exits `0`. Loading, usage or review-build failures exit `2`.
  The report always states `scientific_validity: "not_evaluated"` and its note
  says that claim prose is not semantically validated and no prose was
  rewritten.

The heuristic limit is concrete in the Celeste-RL stale-prose case. Once the
recorded PPO median has moved from `0.8709` to `0.75` and `rehash` has recorded
`0.75`, the old claim literal `0.8709` is `0.1209` away from the new value, far
beyond the one-percent threshold. Current-manifest heuristic review therefore
reports `0` outstanding even though the claim text still says `0.8709`. The
authoritative `--before` review against the pre-change snapshot reports `1`
outstanding and names the claim with `0.8709 -> 0.75`. The command RFC here
does not change that heuristic or present a clean heuristic result as proof
that prose is current.

### 2.2 Evidence edit and authoring validation

`cmd_evidence` at `src/runevidence/cli.py:1437` implements `evidence
add|edit|remove`. For `edit`, it reads one JSON object from `--file`, requires
a non-empty `id`, and calls `_author_manifest` at
`src/runevidence/cli.py:1223` with `edit_evidence`. The edit helper at
`src/runevidence/authoring.py:437` locates the first matching evidence ID via
`_find` at `src/runevidence/authoring.py:56`, merges every supplied field
except `id`, requires a non-blank `claim`, validates `supports` and
`contradicts` targets through `_check_refs` at
`src/runevidence/authoring.py:170`, and runs full schema and link validation
through `_validate` at `src/runevidence/authoring.py:154`. Any refusal raises
before a write and the command exits `2`.

`_author_manifest` uses `_writer_lock` for a real write and disables it for
`--dry-run`. It loads the manifest snapshot, mutates the raw JSON, and calls
`save_raw` at `src/runevidence/cli.py:1252` with the loaded snapshot bytes.
`--dry-run` takes no lock, creates no backup and writes nothing, printing the
planned change or a `runevidence-authoring-v1` JSON document with
`dry_run: true`, `written: false` and `backup` absent. A real edit prints JSON
with `dry_run: false`, `written: true` and no backup field, or text ending
`Wrote PATH` and `Next: runevidence validate PATH`. The command creates no
backup generation and has no expected-old-manifest-digest option. Its only
stale-byte protection is the check inside `save_raw` between load and replace
during that one invocation. An edit previewed now can still apply after an
unrelated intervening edit changes the manifest.

The raw JSON round trip is deliberate: `load_raw` parses the loaded snapshot
bytes, `edit_evidence` changes only supplied fields in that parsed object, and
`dump_raw` at `src/runevidence/manifest.py:539` writes indented UTF-8 JSON with
`ensure_ascii=False` and a trailing newline. On a FlagMark-formatted manifest
only the edited value bytes differ; on a hand-formatted manifest, whitespace
is normalized exactly as existing authoring edits already do. No character
encoding conversion, numeric substitution or automatic prose generation occurs.

### 2.3 Manifest digest, schema version and claim identity

Manifests are schema-versioned frozen formats `0.1` through `0.11`; the base
model uses `SCHEMA_VERSION` at `src/runevidence/models.py:40`, and
`validate_manifest` at `src/runevidence/manifest.py:337` dispatches the 0.4 and
later models. `load_manifest` at `src/runevidence/manifest.py:389` obtains the
exact file bytes and `parse_manifest_source` at
`src/runevidence/manifest.py:441` rejects duplicate JSON object keys through
`_unique_object` at `src/runevidence/manifest.py:224`, restricts non-finite
constants to recorded result values, decodes UTF-8 and validates the schema.
`LoadedManifest` carries `source_bytes` at `src/runevidence/manifest.py:209`,
the exact snapshot that validation used. The loader resolves the path,
requires an existing file, reads the complete file bytes (its optional
`max_bytes` defaults to `None`, so this route has no size cap), and raises
`ManifestLoadError` with path-bearing findings on resolution, readability,
UTF-8, duplicate-key, non-finite, JSON or schema failure. `_load_or_report` at
`src/runevidence/cli.py:155` prints those findings or a report document, so the
new command must call `load_manifest` directly and discard the findings to keep
its fixed redacted refusal envelope. The manifest stores no digest of its own
file bytes and no monotonic revision counter. A manifest query such as
`fingerprint` hashes normalized recorded assertions, not exact file bytes.

A stable base token is therefore the SHA-256 of the exact manifest file bytes
computed by the caller before preparing the plan. The plan binds one exact
byte spelling and therefore also fixes its schema version, recorded values,
claims and formatting. Reading the manifest again under the writer lock and
comparing its bytes' SHA-256 to that token refuses any intervening edit,
including a second claim edit, a rehash, a whitespace change or a version
migration. This is the same byte identity `save_raw` already checks, extended
across the preview-to-apply interval.

Claim entries are `EvidenceReference` objects at
`src/runevidence/models.py:2198` with an `Id` matching `ID_PATTERN` at
`src/runevidence/models.py:142`, a non-empty `claim` at line 2200, ID lists
`supports` and `contradicts` at line 2202, optional `source`, and `metadata`.
The model does not enforce global uniqueness of evidence IDs: duplicate IDs
can load, and `_find` selects the first one. The proposed command therefore
requires exactly one matching entry and refuses zero or multiple matches
instead of silently picking one.

### 2.4 Rehash and the Celeste-RL stale-prose case

`plan_rehash` at `src/runevidence/edit.py:262` accepts changed artifact bytes
and its `_reread_values` at `src/runevidence/edit.py:996` updates recorded
result values from changed JSON-pointer sources. `_rehash_under_lock` prints
the affected claim IDs as a reminder to re-read claims, then `_finish_edit` at
`src/runevidence/cli.py:3302` replaces the manifest through the same
`save_raw` path with no backup. It does not edit claim prose.

The Celeste-RL dogfood recorded two related stale-prose facts:

1. The intended-change branch changed the clone median from `0.7772` to
   `0.7773`, accepted it with `rehash`, and left the claim sentence at
   `0.7772` until a separate `evidence edit` updated it.
2. A deliberate PPO median drift from `0.8709` to `0.75` made `validate
   --strict` exit `1` with hash mismatch, result-value mismatch and
   `claim-at-risk`, then was restored. The prototype here reproduces the same
   PPO path by changing the copied PPO median to `0.75`, accepting it with
   `rehash`, and leaving the claim sentence saying `0.8709`.

Both paths share the same product gap: acceptance of evidence bytes and
recorded values does not update free-text prose. A human must notice the
warning, decide the replacement sentence, and perform a separate edit without
losing the review context.

### 2.5 Protected writer admission, stale bytes, backup and replacement

The existing writer seams are reused unchanged:

- `_directory_flock_available` at `src/runevidence/cli.py:213` enables the
  admission lock only on POSIX hosts with `O_DIRECTORY` and `fcntl.flock`.
  `_writer_lock` at `src/runevidence/cli.py:251` resolves the target before
  load, locks the containing folder, rechecks resolution after acquisition,
  and keeps the lock through save. `builtin_writer_admission_lock` at
  `src/runevidence/directory_publication.py:378` is the shared implementation;
  it follows an existing manifest symlink for load/save writers and writes the
  resolved target in the locked folder. A retarget or resolution churn fails
  closed rather than proceeding under a stale lock.
- A cooperating writer that sees the folder lock held exits `2` with the fixed
  value-free `BUSY` text. A lock that cannot be taken exits `2` with the fixed
  `LOCK_UNAVAILABLE` text. Hosts without POSIX directory flock, including
  Windows, keep the legacy unlocked writer behavior and are outside that
  admission guarantee. No Windows parity is claimed.
- `save_raw` at `src/runevidence/manifest.py:579` stages the complete new text
  beside the manifest, flushes and fsyncs it, preserves the POSIX mode, reads
  the current manifest bytes and compares them with the loaded snapshot at
  `src/runevidence/manifest.py:601`, then calls `os.replace` at
  `src/runevidence/manifest.py:603`. A stale byte read refuses before replace.
  This comparison is not an atomic compare-and-swap; a non-cooperating writer
  can still race between the check and replacement. Staged temp cleanup after a
  committed replace cannot turn success into a reported failure.
- Backup generation exists for `author-batch` and some migration/init paths,
  but not for `evidence edit` or `rehash`. `_write_backup_generation` at
  `src/runevidence/cli.py:4122` writes the next `runevidence.json.bak`,
  `.bak.2`, and so on. It returns the newest existing generation unchanged (so
  no new file is created) only when that file is a regular non-alias file
  holding exactly the current bytes; `_backup_existing` at
  `src/runevidence/cli.py:4140` reports that reused case as "already saved in".
  Earlier backups are never overwritten or deleted. `cmd_author_batch` at
  `src/runevidence/cli.py:1314` rereads current manifest bytes and compares
  them with the loaded snapshot before calling `_write_backup_generation`,
  creates or reuses that backup before `save_raw`, and names the backup in its
  failure JSON if replacement fails.

The proposal reuses the existing writer admission lock, stale-byte check,
staged replacement and backup-generation helper (including honest reporting of
new versus reused backup generations) for the new command. It does not add
backup generation to `evidence edit`, `rehash` or any other existing command.

### 2.6 Unchanged manual workflow and operator burden

The existing manual route remains valid and documented in
`docs/tutorial-celeste-rl.md`:

1. Save an old manifest copy before accepting the evidence change.
2. Change the copied source and run `rehash` to accept the intended bytes and
   value.
3. Run `claim-review PATH --before OLD.json` to see the impacted claim and old
   and new values.
4. Have a human write a one-object edit JSON file containing the claim ID and
   full replacement text.
5. Run `evidence edit PATH --file EDIT.json --dry-run`, then `evidence edit
   PATH --file EDIT.json`.
6. Run `validate --strict` and `claim-review` again; if a saved baseline no
   longer describes the accepted state, refresh it.

That route still works byte-for-byte. Its avoidable burden is not the human
wording decision; it is the surrounding bookkeeping and missing guardrails:
the user must construct a general authoring payload, has no preview that binds
the old and new claim text to exact manifest byte identities, has no standard
refusal if another edit lands between preview and apply, gets no manifest
backup generation, and must remember separate validation and review commands.
A prototype comparison on a copied fixture confirmed that existing `evidence
edit --dry-run` followed by an unrelated edit and then real `evidence edit`
still succeeds on top of the intervening change and creates no backup. The
proposed plan binds the reviewed manifest digest and refuses that stale base
with no write and no backup.

The new command modestly reduces this surrounding bookkeeping: no general
evidence patch file, expected manifest digest checked under the writer lock,
one preview with exact old/new text and exact current and prospective manifest
digests, explicit `--apply`, automatic next backup generation (or reuse of the
newest identical one) on a changed apply, and fixed refusal codes that do not
leak paths or raw input. It does not remove the human decisions about what the
prose should say or whether the research claim is justified, and the command
does not judge scientific truth.

The expected digest is an ordinary hash of the exact manifest file. On Linux,
`sha256sum experiment/runevidence.json` prints the lowercase digest. In Windows
PowerShell, `Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json`
prints the same digest in uppercase; the plan accepts either hex case and
normalizes to lowercase. Any manifest edit or `rehash` changes the digest, so
the human recomputes it before preparing a new plan.

## 3. Proposed design

### 3.1 Command surface and scope decision

A new narrow experiment subcommand, `claim-correct`, is preferred over
extending `claim-review` or `evidence edit`:

- Extending `claim-review` would put a writer behind a command documented as
  read-only, risking a false expectation that default review can mutate a
  manifest and complicating byte/exit parity for existing invocations.
- Extending `evidence edit` would overload its general field patch semantics,
  its `runevidence-authoring-v1` envelope and its existing file shape. The new
  plan needs an expected-manifest-digest field that is not an evidence field.
- A separately named opt-in command keeps all existing routes untouched and
  makes the trust boundary explicit. The legacy `runevidence claim-correct`
  spelling follows the same CLI dispatch as every existing experiment route;
  `flagmark experiment` delegates unchanged. Implementation is additive and
  must not alter existing parser defaults, outputs, bytes or exit codes.

Scope is exactly one claim text replacement per plan and invocation. The
command cannot add, remove or rename a claim, cannot change `supports`,
`contradicts`, `source` or `metadata`, cannot edit results, artifacts, runs
or relationships, and has no bulk or multi-claim list form. Those edits stay
with `evidence edit` and `author-batch`.

### 3.2 Exact plan JSON

The plan file must be one UTF-8 JSON object, at most 65,536 bytes. It is opened
read-only with non-blocking and close-on-exec flags where the platform
provides them, checked with `fstat` on the opened descriptor to require a
regular file, and read through that descriptor in bounded chunks. A symlink
whose target is a regular file is accepted because `fstat` on the opened
descriptor reports a regular file; a symlink to a directory, FIFO, device or
other non-regular file, a dangling or looping symlink, and any open, `fstat`
or mid-read `OSError` are refused with `INVALID_PLAN`, exit `2` and no
traceback. Duplicate object keys and non-finite constants are refused. The
plan must contain exactly these four keys and no others:

```json
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-control-ppo-loss",
  "expected_manifest_sha256": "b99e510df21a8f580e56d027dea86eb12fd02c0205cc68dc42edd97ba5088ef6",
  "claim": "The complete replacement claim sentence, supplied by a human."
}
```

Field rules:

- `format` must equal `runevidence-claim-text-correction-plan-v1`.
- `claim_id` must be a string containing at least one non-whitespace
  character; a whitespace-only string is refused as `INVALID_PLAN`. It is used
  literally without trimming and must match exactly one claim ID in the loaded
  manifest. It is not a pattern, glob or list.
- `expected_manifest_sha256` must be a 64-hex-character string, accepted in
  either case and normalized to lowercase for comparison. It is the SHA-256
  of the exact `runevidence.json` bytes reviewed by the human, not a
  fingerprint digest, schema version, artifact digest or shortened token.
- `claim` must be a string containing at least one non-whitespace character;
  it is the full replacement text, compared and written literally.

The caller obtains the manifest digest with an ordinary local hashing tool
before writing the plan (`sha256sum experiment/runevidence.json` on Linux or
`Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json` in
Windows PowerShell; the field accepts either hex case). The new command itself
does not generate digest commands, substitute values, parse numeric literals
or compare claim meaning. A plan is refused before any manifest read with
`INVALID_PLAN` and exit `2` if it is malformed, missing or extra keys,
duplicate-key JSON, wrong type, bad hex digest, blank or whitespace-only
`claim_id` or `claim`, non-UTF-8, a non-regular target after following a
symlink, unreadable, encounters an open/fstat/read error or exceeds 65,536
bytes.

### 3.3 Preview and apply semantics

Preview is the default. `--dry-run` is an explicit synonym for preview.
`--apply` is the only way to permit a write; combining `--apply` and `--dry-run`
is a command grammar error handled by the parser with exit `2`, no manifest
read and no write. Both modes parse and validate the plan,
load the manifest through the existing loader, compare the exact bytes digest,
require exactly one claim and run the existing authoring edit validation on an
in-memory raw copy. Preview takes no writer lock, creates no backup, leaves
the manifest bytes untouched and reports the exact old and new claim text plus
the current and prospective manifest SHA-256 values. If the planned text
equals the current claim text, it reports a no-op with `changed: false`,
`written: false`, `backup: null`, `backup_created: false` and exit `0`; no
write or backup occurs. A plan whose expected digest does not match the
current manifest bytes, including reusing an already-applied plan without
refreshing `expected_manifest_sha256`, refuses `STALE_MANIFEST` before any
no-op check. A no-op apply therefore also requires the refreshed expected
digest to match the current bytes.

Apply performs one locked operation in this order:

1. Parse and validate the plan.
2. Acquire `_writer_lock` for the manifest path before loading it. `BUSY` and
   `LOCK_UNAVAILABLE` refusals occur before any manifest read or write.
3. Load and validate the manifest through the existing loader
   (`load_manifest`, called directly rather than through `_load_or_report`). A
   missing, unreadable, non-finite, duplicate-key, invalid-JSON, invalid-UTF-8
   or schema-invalid manifest refuses with `MANIFEST_INVALID`, exit `2`, no
   write and no backup.
4. Compute SHA-256 of the loaded snapshot bytes and compare it in constant
   time with the plan's expected digest. A mismatch refuses with
   `STALE_MANIFEST`, exit `2`, no write and no backup. This catches a second
   intervening edit, rehash, migration or any other manifest byte change,
   including reuse of an already-applied plan without a refreshed digest.
5. Require exactly one claim with the planned ID in the loaded manifest. Zero
   matches refuse `CLAIM_NOT_FOUND`; multiple matches refuse
   `AMBIGUOUS_CLAIM`. Both exit `2` with no write and no backup.
6. Take the raw parsed manifest from the loaded snapshot, call the existing
   `edit_evidence(raw, claim_id, {"claim": plan_claim})`, and let its
   `_find`, `_text`, `_check_refs` and `_validate` logic run unchanged. It
   preserves every other claim field, every other evidence entry and all
   other manifest sections in raw key order. Any authoring or validation
   error refuses `INVALID_EDIT`, exit `2`, no write and no backup.
7. If the new text equals the existing text, report a no-op, exit `0`, no
   write and no backup.
8. Serialize the result with `dump_raw`. The result digest is SHA-256 of those
   exact encoded bytes; preview reports it as the prospective digest and apply
   reports it as the saved manifest digest.
9. On apply, reread the current manifest file bytes immediately before backup
   creation and compare them with the loaded snapshot, mirroring
   `cmd_author_batch`. A read error or byte mismatch refuses `STALE_MANIFEST`,
   exit `2`, no write and no backup. Then call `_write_backup_generation` with
   the loaded snapshot bytes. The helper either writes the next generation or
   reuses the newest existing generation when it is a regular non-alias file
   holding exactly those bytes. A backup failure refuses `BACKUP_FAILED`,
   exit `2`, leaves the manifest not replaced, and never modifies or deletes
   an earlier backup. The success envelope sets `backup_created: true` for a
   newly written generation and `backup_created: false` when an existing
   generation was reused, with `backup` naming the file either way.
10. Call `save_raw` with the loaded snapshot bytes as `expected_bytes`. Every
    `OSError` from `save_raw`, including its internal stale-byte check
    (`Manifest changed since it was loaded...`) that can still fire after the
    pre-backup recheck, maps to `SAVE_FAILED`, exit `2`; the manifest is not
    replaced by `claim-correct`, and if a backup was created or reused it
    remains and is named by filename in the refusal JSON and text. A
    successful replace returns exit `0` with `written: true`, `changed: true`,
    the backup filename and `backup_created` as in step 9.

The manifest path handling, symlink resolution, containment checks, POSIX
folder admission lock and stale-byte behavior are inherited from the existing
writer seams. Source artifacts are never opened, hashed, rewritten or
referenced by this command. A corrupt or changed source remains a finding for
`validate` and `claim-review`; the command does not silently clear it. On
hosts without POSIX directory flock the existing legacy unlocked writer path
applies, with the existing documented limitation that concurrent non-cooperating
writers are not serialized and that `save_raw` is not an atomic
compare-and-swap.

### 3.4 Output envelopes and exit codes

Success uses one stable JSON document with `format:
"runevidence-claim-correct-v1"`:

```json
{
  "format": "runevidence-claim-correct-v1",
  "ok": true,
  "dry_run": true,
  "written": false,
  "changed": true,
  "claim_id": "claim-control-ppo-loss",
  "old_claim": "The old exact claim text.",
  "new_claim": "The exact replacement claim text.",
  "expected_manifest_sha256": "b99e510df21a8f580e56d027dea86eb12fd02c0205cc68dc42edd97ba5088ef6",
  "current_manifest_sha256": "b99e510df21a8f580e56d027dea86eb12fd02c0205cc68dc42edd97ba5088ef6",
  "result_manifest_sha256": "243b52eeae6463b294c4cc60a1fe42db4f0255efeb8d3b89b0d406a5d3eaeed0",
  "backup": null,
  "backup_created": false,
  "human_review": "human_supplied_claim_text",
  "evidence_verification": "not_performed",
  "scientific_validity": "not_evaluated",
  "exit_code": 0
}
```

Field values vary only by mode and change state: preview has `dry_run: true`,
`written: false`, `backup: null`, `backup_created: false`; changed apply has
`dry_run: false`, `written: true`, `backup` set to the backup filename,
`backup_created: true` when a new generation was written and `false` when the
newest existing generation was reused; no-op has `changed: false`,
`written: false`, `backup: null`, `backup_created: false` and identical
current and result digests. `claim_id`, `old_claim` and `new_claim` are
JSON-escaped with ASCII escaping and are the only manifest content
intentionally echoed on success. No filesystem path appears in the envelope.

Success JSON bytes are exact: UTF-8 ASCII-only text produced by
`json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2)` followed
by exactly one LF. Keys appear in the insertion order shown above: `format`,
`ok`, `dry_run`, `written`, `changed`, `claim_id`, `old_claim`, `new_claim`,
`expected_manifest_sha256`, `current_manifest_sha256`,
`result_manifest_sha256`, `backup`, `backup_created`, `human_review`,
`evidence_verification`, `scientific_validity`, `exit_code`. There is no
compact JSON form, byte order mark, CR, blank line or trailing whitespace.

Text preview uses the same JSON-escaped string literals and these exact lines,
each ending in LF, with no blank line or trailing spaces:

```text
Claim "claim-control-ppo-loss" text would change:
  old claim: "..."
  new claim: "..."
Manifest sha256: "..." -> "..."
Evidence verification: not performed. Scientific validity: not evaluated.
Dry run: nothing was written. No backup was made.
```

`claim_id`, `old_claim`, `new_claim` and both digests are rendered as JSON
string literals with `json.dumps(value, ensure_ascii=True)`. Text apply uses
`Claim "<claim_id>" text changed.` as the first line, keeps the next three
lines (old claim, new claim, manifest digests), and inserts either `Saved the
previous manifest to <backup>` for a newly written generation or `The
previous manifest is already saved in <backup>` when the existing generation
was reused, immediately before the evidence verification footer. Text no-op
uses `Claim "<claim_id>" already has the requested text.`, `Manifest sha256:
"<current>" (unchanged)`, the evidence verification footer, and then `Dry
run: nothing was written. No backup was made.` for preview or `Nothing was
written. No backup was made.` for apply. The trailing `Next:` legacy hint is
not added, keeping the new command's text path-free.

Refusals use `format: "runevidence-claim-correct-v1"`, `ok: false`, an exact
`code`, the fixed `error` sentence from the table below, `exit_code: 2`, and
optional `backup` filename only when a backup exists after a save failure.
Refusal JSON uses the same `json.dumps(document, ensure_ascii=True,
allow_nan=False, indent=2)` plus one trailing LF, with keys in the exact order
`format`, `ok`, `code`, `error`, `exit_code`, then `backup` last only when
present. The `error` value never contains the `ERROR (CODE): ` wrapper. Text
refusals are exactly one line `ERROR (CODE): <error sentence>` followed by LF:
the formatter adds that single fixed prefix exactly once and never prefixes an
already prefixed string. In particular, `BUSY` and `LOCK_UNAVAILABLE` reuse
the existing fixed value-free sentences without the `ERROR (...)` prefix
already present in `BUSY_TEXT` and `LOCK_UNAVAILABLE_TEXT`, so text carries
exactly one prefix and JSON `error` carries only the sentence. Refusal
messages never include the manifest path, plan path, raw plan bytes, claim
text, claim ID, raw OS error, exception text, traceback or filesystem listing.
The fixed codes, sentences and effects are:

| Code | Trigger | Write and backup effect | Fixed `error` sentence |
| --- | --- | --- | --- |
| `INVALID_PLAN` | Unreadable, non-regular after following a symlink, over-65,536-byte, malformed, duplicate-key, extra/missing-key, wrong-type, bad-digest, blank or whitespace-only `claim_id`/`claim` plan, or open/fstat/read error | No manifest read, no lock, no write, no backup | `The claim correction plan is malformed, unavailable or too large; nothing was written.` |
| `MANIFEST_INVALID` | Missing, unreadable, invalid UTF-8/JSON, duplicate-key, non-finite or schema-invalid manifest | No write, no backup | `The manifest could not be loaded; nothing was written.` |
| `STALE_MANIFEST` | Loaded bytes differ from `expected_manifest_sha256`, or the pre-backup current-byte recheck fails or differs | No write, no backup | `The manifest changed since the plan was prepared; nothing was written. No backup was made.` |
| `CLAIM_NOT_FOUND` | No evidence entry has the planned ID | No write, no backup | `The manifest has no claim with the planned ID; nothing was written.` |
| `AMBIGUOUS_CLAIM` | More than one evidence entry has the planned ID | No write, no backup | `The manifest has more than one claim with the planned ID; nothing was written.` |
| `INVALID_EDIT` | Existing evidence edit validation rejects the in-memory edit | No write, no backup | `The planned claim text is not valid for this manifest; nothing was written.` |
| `BUSY` | Another cooperating writer holds the folder admission lock | No manifest read, no write, no backup | `another RunEvidence writer is updating the manifest. Nothing was written.` |
| `LOCK_UNAVAILABLE` | POSIX writer admission cannot resolve or lock the folder | No write, no backup | `the manifest folder could not be locked. Nothing was written.` |
| `BACKUP_FAILED` | Next backup generation could not be created | Manifest not replaced, no earlier backup touched | `The previous manifest could not be backed up; the manifest was not replaced.` |
| `SAVE_FAILED` | Staged replacement could not complete, including `save_raw` stale-byte `OSError` | Manifest not replaced by this command; a created or reused backup remains and is named | `The manifest could not be replaced. The previous manifest is saved in {backup}.` |

Manifest loading calls `load_manifest` directly, never `_load_or_report`, so
the existing path-bearing findings or report JSON are never emitted. The
existing loader resolves the path, requires a file, reads the complete file
bytes with no command-level size cap (`max_bytes` defaults to `None`, matching
existing authoring commands), and raises `ManifestLoadError` on resolution,
read, UTF-8, JSON, duplicate-key, non-finite or schema failure; every such
error maps to the fixed `MANIFEST_INVALID` sentence. Apply admission failures
before load, including an unresolvable or missing containing folder, map to
`LOCK_UNAVAILABLE` as in existing authoring writers; preview has no lock and
maps the same loader failure to `MANIFEST_INVALID`. Command grammar errors
before plan parsing use the existing CLI's standard exit `2` usage refusal,
are outside the plan JSON envelope and never read the manifest or write. Exit
code `1` is never returned by `claim-correct`; it remains the findings exit for
`validate`, `claim-review --gate` and other checking commands.

### 3.5 Human review versus evidence verification

The command records only a human-supplied claim text correction. Its output
distinguishes three separate claims:

- `human_review: "human_supplied_claim_text"` means a human supplied the exact
  replacement wording for one named claim.
- `evidence_verification: "not_performed"` means this command did not check
  artifact bytes, locators, numeric result values or provenance pins.
- `scientific_validity: "not_evaluated"` means no scientific truth, freshness
  or semantic adequacy was judged.

`claim-correct` has no acknowledgement or resolution state to persist, so it
cannot silently clear claim-review candidates. `claim-review` computes its
report from the manifest and any supplied snapshot each time it runs. A
corrected claim can stop appearing as a current heuristic candidate, while a
`--before` report against the pre-correction snapshot continues to list the
direct claim change until the caller refreshes that snapshot. A clean
`validate` or `claim-review` result after correction still means recorded
consistency only, not scientific validity.

## 4. Design-only prototype evidence

All prototype work used a disposable clone of the base
`e9c50f70121c3f013e666091ab0198610dedf6e0`, a fresh disposable Python
environment and copied fixture material, all outside the tracked repository.
Neither the working repository nor the external Celeste-RL checkout was
modified. The design-only command prototype lives outside the repository; it
imports the base clone's existing loader, authoring, writer-lock, backup and
save helpers. Its untracked logs and fixture copies are local design evidence;
the exact commands, digests and outcomes are recorded below.

### 4.1 Fixture construction and unchanged source boundary

- External Celeste-RL checkout at HEAD
  `750a166dff1cc4fd796c3e328dd26dd77d2e76eb`, matching the pinned commit in
  `scripts/make_celeste_fixture.py` at line 24. The five public file SHA-256
  values before and after the prototype were unchanged:
  - `docs/results/mixed-self-distillation-ppo.json`:
    `6375fe199f1c7206f5aefcdc8f46b41fa05db2d707d815f12d4b90de09f6f552`
  - `docs/results/mixed-self-distillation-clone.json`:
    `5ed82271f9f115f55bc39efd20303a684044f751ab14f6a6a5a768af0c6d122c`
  - `docs/results/ppo-anchor-tiebreak.json`:
    `f905dc89b8807d6ffb138d50a1527f28a2a8b444a25fecb5d431ff13356e8636`
  - `docs/technical-report.md`:
    `69c0d89b6786fb4b39ae997cb4521c424042c3f7c27886db854fae9ae037ac97`
  - `docs/room1-retention-pilot.md`:
    `6b809f19ee4e628f4278824731a3adfb81986d012d33f93cfbc50b33c94fc84e`
- The fixture generator run against the external checkout and an outside
  output path exited `0` and copied the five pinned files into the copied
  experiment fixture without writing to the Celeste-RL checkout.
- `init` exited `0`; `author-batch` exited `0` with 7 runs, 17 results and 3
  evidence claims added and backup `runevidence.json.bak`; `validate --strict`
  exited `0`; clean `claim-review --json` exited `0` with 0 outstanding of 3.

### 4.2 Reproducing the PPO `0.8709` to `0.75` stale-prose case

On a copied variation fixture, the copied PPO JSON had
`/decision/median_drop` changed from `0.8709` to `0.75` without touching the
source checkout. The copied file digest changed from `6375fe19...` to
`2e1676e17d42c0f53b0bd2d53d172d30492c42a9fecbd77fa4562d94f26357dd`;
the pre-rehash manifest was `8fd9a66938d4457b295bc757cd4fcded86d54397592937590e83a9d1ff77b182`.

- `validate --strict` exited `1` with `hash-mismatch`,
  `result-value-mismatch [control-ppo-loss-median]` and `claim-at-risk
  [claim-control-ppo-loss]`.
- `claim-review --before before-rehash.json --json` exited `0` with
  `outstanding: 0` and `claims: []`; it reported failed integrity and
  source-value mismatch findings (`hash-mismatch` and `result-value-mismatch
  [control-ppo-loss-median]`) and no claim ID. The affected claim ID came
  from `validate --strict`'s `claim-at-risk [claim-control-ppo-loss]`
  finding, not from this pre-rehash review.
- `rehash ... id:docs-results-mixed-self-distillation-ppo.json` exited `0`,
  re-recorded the digest and changed the recorded result value `0.8709 ->
  0.75`, naming `claim-control-ppo-loss` for re-reading. The post-rehash
  manifest digest was
  `b99e510df21a8f580e56d027dea86eb12fd02c0205cc68dc42edd97ba5088ef6`.
- `validate --strict` then exited `0` while the claim still read `0.8709`.
- `claim-review --before before-rehash.json` exited `0` and reported `1 of 3`
  outstanding for `claim-control-ppo-loss`, with recorded result
  `0.8709 -> 0.75`; `--gate` exited `1`. The claim text digest was old
  `f016f3e92386e469f9725ab4579442b29a4efe3ca9dfe97450fef0a027032211`.
- Without `--before`, `claim-review --json` reported `0` outstanding because
  `0.8709` is not within the one-percent near-miss threshold of `0.75`; its
  `--gate` exited `0`. This is the documented heuristic limitation, not a
  pass that prose is current.

### 4.3 Proposed plan, preview, refusals and apply

The plan for the correction contained `claim_id` `claim-control-ppo-loss`,
`expected_manifest_sha256` `b99e510d...`, and the full replacement sentence
changing only `(median 0.8709)` to `(median 0.75)`; the new claim text digest
was `b2258e2480f5e01141f2fc548aa26bf91308f2621363d50dd21e6a513d5a6295`.
This replacement is an illustrative human-supplied wording edit for an
already-rehashed recorded value. Neither the prototype nor the command
assesses whether `0.75` is scientifically correct, whether `0.8709` was
scientifically wrong or whether changing the prose is justified; outputs state
`scientific_validity: not_evaluated`.

- Preview (`--json` and text) exited `0` with `dry_run: true`,
  `written: false`, `changed: true`, `backup: null`, current digest `b99e510d...`
  and prospective result digest
  `243b52eeae6463b294c4cc60a1fe42db4f0255efeb8d3b89b0d406a5d3eaeed0`. The
  manifest digest remained `b99e510d...` and no new backup appeared.
- Refusals all exited `2`, wrote nothing and left the manifest at
  `b99e510d...`: malformed JSON, duplicate `claim_id` key, unknown extra key,
  invalid digest string and a 70,000-byte oversized plan returned
  `INVALID_PLAN`; an unknown ID returned `CLAIM_NOT_FOUND`; a wrong expected
  digest returned `STALE_MANIFEST`; a separate fixture with a corrupted
  appended manifest suffix returned `MANIFEST_INVALID`; a separate fixture
  with duplicate evidence IDs returned `AMBIGUOUS_CLAIM`; and a held folder
  writer lock returned `BUSY`. No refusal created a new backup.
- A separate copied stale-case fixture was prepared from the same
  plan digest `b99e510d...`. Preview exited `0`; then existing `flagmark
  experiment evidence edit` changed a different claim and exited `0`, moving
  the manifest to
  `99681251ccac0166299b358da298d120094fd20b054f599324990ac4fe2386a2`. Applying
  the prepared plan then exited `2` with `STALE_MANIFEST`; the manifest stayed
  at `99681251...` and no new backup appeared.
- Apply on the variation fixture exited `0` with `written: true`,
  `changed: true`, `backup: "runevidence.json.bak.2"` and result digest
  `243b52ee...`. The manifest changed from 13,665 bytes at `b99e510d...` to
  13,663 bytes at `243b52ee...`; a unified diff showed only the one `"claim"`
  line changed, from `0.8709` to `0.75`. The target claim's ID, `supports`,
  `contradicts`, `source`, `metadata`, all other claims, and all other
  manifest sections were unchanged. `runevidence.json.bak.2` held exactly the
  pre-apply `b99e510d...` bytes; the earlier `runevidence.json.bak` stayed at
  `6e5117e46f9a44cc2a0a6527bf76ce336c5df12da4576ec0e85ba0b368562707`.
- After apply, `validate --strict` exited `0`; current `claim-review --json`
  reported `0` outstanding and `--gate` exited `0`. `claim-review --before
  before-rehash.json --gate` still exited `1` with `1 of 3` outstanding and
  reasons `claim_changed` and `dependency_changed`; the heuristic check
  reported old literal `0.8709` absent and new literal `0.75` present. No
  review candidate state was cleared by the writer.
- Reusing the original plan against the now-current manifest exited `2` with
  `STALE_MANIFEST`, wrote nothing and created no backup. A refreshed plan
  expecting `243b52ee...` with the same text returned `changed: false`,
  `written: false`, `backup: null` in preview and apply, exit `0`, with
  manifest bytes and backup listing unchanged.
- Follow-up prototype checks confirmed that a symlink whose target is a
  regular plan file was accepted and previewed the no-op, and that a
  whitespace-only `claim_id` was refused with `INVALID_PLAN`.
- On a separate manual copy, existing `evidence edit --dry-run --json` exited
  `0` without writing; an unrelated `evidence edit` then exited `0`; and the
  original manual `evidence edit` still exited `0` on top of that intervening
  change with no backup. This demonstrates the missing preview-to-apply base
  binding that the plan digest adds.

Prototype captures `log-01-fixture.txt` through `log-09-lock-busy.txt`, the
before and after fixture manifests and backups, and the separate stale,
ambiguous and corrupt fixtures were kept as untracked local design evidence
outside the repository. The prototype added no tracked code. Its logs predate
the amended `backup_created` field and the normalized refusal `error` sentence
rule in section 3.4; Q13 implements the amended envelope.

## 5. Q13 verification and test plan

Implementation is only for Q13 after unanimous Q12 design acceptance. It must
add a focused command, one module or small functions following the existing
authoring/CLI seams, focused tests and documentation, without touching legacy
default behavior.

### 5.1 Required functional and byte tests

- Exact bytes on a FlagMark-formatted Celeste-like fixture and a minimal
  schema-0.1 fixture: apply changes only the target claim text, produces
  `dump_raw` bytes with the expected SHA-256, leaves every other claim field,
  claim order, result, artifact, run, relationship and section preserved,
  preserves POSIX mode, leaves no temp file, and writes the previous bytes to
  the next backup generation (or reuses the newest identical generation).
  Pin old/new bytes, backup equality and `backup_created`.
- Preview, explicit `--dry-run`, no-op preview and no-op apply: exit `0`,
  unchanged manifest bytes, no new backup, no lock on preview; verify preview
  works while another process holds the folder lock. Reusing an applied plan
  without a refreshed expected digest refuses `STALE_MANIFEST`; only a plan
  whose expected digest matches the current bytes reaches the no-op result.
- Plan validation matrix: malformed JSON, duplicate keys, missing and extra
  keys, wrong types, invalid hex, empty and whitespace-only `claim` and
  `claim_id`, non-UTF-8, non-finite constants, the 65,536-byte acceptance
  boundary and 65,537-byte refusal, non-regular file, symlink to a regular
  file accepted, symlink to a non-regular target refused without blocking,
  dangling or looping symlink refused, and an injected mid-read `OSError`
  mapped to `INVALID_PLAN`; all refusals exit `2` with no traceback, no write
  and no backup.
- Refusal matrix: missing, unreadable, non-finite, duplicate-key or
  schema-invalid manifest (`MANIFEST_INVALID`), wrong expected digest, second
  intervening edit, reuse of an applied plan, and a changed or unreadable
  manifest at the pre-backup current-byte recheck (`STALE_MANIFEST`), unknown
  ID (`CLAIM_NOT_FOUND`), duplicate IDs (`AMBIGUOUS_CLAIM`), existing
  validation failure such as broken `supports` reference (`INVALID_EDIT`),
  both `--apply` and `--dry-run` usage exit `2`. Every case asserts the
  manifest bytes are unchanged by the command, no write and no new backup.
- Concurrency and crash simulation: two-process contention yields `BUSY` and
  no write; lock unavailable/manipulated admission yields fixed
  `LOCK_UNAVAILABLE`; held lock killed releases on process death; injected
  pre-backup current-byte mismatch or read failure yields `STALE_MANIFEST`
  with no new backup; an injected `save_raw` stale-byte mismatch (including
  the internal `Manifest changed since it was loaded...` `OSError`) yields
  `SAVE_FAILED`, names the existing backup filename and does not let the
  command replace the current manifest; injected `os.replace` failure reports
  `SAVE_FAILED` with the backup filename and manifest not replaced; backup
  creation failure reports `BACKUP_FAILED` without replacing the manifest or
  changing earlier backups; backup reuse when the newest identical regular
  non-alias generation is present creates no new file, sets
  `backup_created: false` and reports "already saved in" in text; injected
  cleanup failure after a committed replace does not report failure;
  retargeted manifest symlink and directory/special-file targets follow
  existing writer admission refusal behavior with no write.
- Reference and integration checks: `validate --strict` green after a
  corrected rehash; `claim-review --before --gate` still reports the changed
  claim until the baseline is refreshed; current-manifest review reflects the
  new text; an independent source mutation still fails `validate`/`claim-review`
  with no false clean; output fields pin `human_review`,
  `evidence_verification: "not_performed"` and `scientific_validity:
  "not_evaluated"`. Confirm the command never reads or writes artifact files
  and does not alter result values or numeric substitution.
- Redaction/security tests: put canary path, canary secret and canary claim
  ID/text in plan and manifest cases and assert refusal text/JSON contains
  none of them, no path-bearing loader finding and no traceback; assert
  `BUSY`/`LOCK_UNAVAILABLE` messages stay value-free and text carries exactly
  one `ERROR (CODE): ` prefix while JSON `error` carries the bare fixed
  sentence; assert success output never includes manifest or plan paths;
  assert JSON pretty/indent/key-order/trailing-LF bytes and text line bytes
  match the pinned formats exactly.
- Platform behavior: run the normal POSIX lock tests and simulate unavailable
  directory flock (and Windows CI legs) to confirm the legacy unlocked path
  still applies without claiming serialization; test stale digest and
  save_raw stale checks on that path. No Windows parity claim is added.
- Regression and full gates: existing `evidence edit`, `rehash`, `add`,
  `author-batch`, `claim-review`, `validate` and assurance output/exit parity;
  parser and docs-contract tests for the new route; `test_authoring.py`,
  `test_batch_authoring.py`, `test_claim_review_assurance.py`,
  `test_cli_writer_admission.py`, `test_manifest_save_raw_cleanup.py`,
  `test_docs_contract.py`, public-text checks and full matrix CI. Refresh
  generated counts if the implementation changes collected counts, and run
  the Q27 writer atomicity review for the new writer.

### 5.2 Documentation impact and out of scope

Documentation updates in Q13 must add both `flagmark experiment claim-correct`
and `runevidence claim-correct` rows to `docs/cli-reference.md`, describe the
plan schema, digest commands, preview/apply workflow, refusal codes, backup
creation and reuse reporting and evidence boundary in
`docs/claim-review-and-assurance.md`, add an optional correction walkthrough
to `docs/tutorial-celeste-rl.md` while keeping the existing manual `evidence
edit` route documented, and note the plan shape in `docs/authoring-files.md`.
The tutorial walkthrough must present any numeric replacement only as an
illustrative human-supplied wording update for an already rehashed recorded
value, not as a correct scientific correction or a finding that the old value
was scientifically wrong. It must show the `scientific_validity:
"not_evaluated"`, `evidence_verification: "not_performed"` and `human_review:
"human_supplied_claim_text"` boundary and state that a human decides whether
the wording and value are justified. The RFC does not change `README.md`
feature claims, schema pages or migration docs unless implementation review
chooses a minimal route row. All relative links and generated counts must pass
docs checks.

Explicitly out of scope: automatic prose generation or numeric substitution,
scientific or semantic adjudication, changing claim prose outside the supplied
plan, bulk or multi-claim edits, editing `supports`/`contradicts`/`source`/
`metadata`, clearing or persisting review candidates, background or automatic
mutation, new manifest fields or schema versions, database or SQLite authority
changes, adapter or artifact behavior changes, network access, release or
publication changes, modifying Celeste-RL, Windows flock parity, and changing
any existing command's default outputs, bytes or exit codes.

### 5.3 Failure discipline, skip conditions and panel

If implementation cannot preserve every existing command's bytes/exits, cannot
guarantee no write and no backup on malformed/stale/lock/content refusals, or
cannot document the Windows legacy writer limitation honestly, stop and record
`NOT JUSTIFIED` or fix only within two bounded redesign attempts before
marking `BLOCKED` with evidence. If design review concludes existing
`claim-review` plus manual `evidence edit --dry-run` and `evidence edit` are
already adequate for the actual user burden, mark Q13 `SKIP: existing CLI
adequate`, publish only the documented manual workflow and open no
implementation. If the prototype does not show a modest but real reduction in
the operator burden beyond a wrapper script, mark `NOT JUSTIFIED` and stop. Any
security-adjacent rejection or unavailable required seat stays recorded as
such; never treat silence as acceptance and never substitute a reviewer.

Implementation remains **[SECURITY-ADJACENT]** because it adds an input
parser, lock-ordered stale-state writer, atomic replacement and backup path;
it must use the same restricted three-seat security-adjacent panel (Opus on
the direct route, Sol and DeepSeek), with Neon/Gemini and any hosted fallback
excluded.

## 6. Open design questions for the panel

The RFC proposes the following defaults and invites the panel to accept or
amend them before implementation:

1. Confirm the command name `claim-correct` and both `flagmark experiment`
   and legacy `runevidence` spellings.
2. Confirm default preview with explicit `--apply`, rather than the older
   authoring convention of writing by default with `--dry-run`.
3. Confirm the 65,536-byte single-plan cap, symlink-to-regular acceptance and
   non-blocking descriptor/`fstat` regular-file rule.
4. Confirm creating or reusing the next backup generation on every changed
   apply while keeping existing `evidence edit` backup behavior unchanged,
   and confirm `backup_created` reporting.
5. Confirm no-op apply returns exit `0` with `changed: false`, `written:
   false`, `backup: null`, `backup_created: false`, and no backup, and requires
   the refreshed expected digest to match.
6. Confirm fixed redacted refusal messages instead of forwarding existing
   authoring validation text, and confirm the proposed code names and the
   single `ERROR (CODE):` text prefix.
7. Confirm the deferred documentation/count refresh and Q27 writer review are
   part of Q13 acceptance rather than this design-only branch.

## 7. Amendment history

- Amendment 1, 20 December 2026: folded design-gate clarifications into the
  proposal. Corrected the pre-rehash `claim-review --before` evidence: it
  reported failed integrity and source-value findings with `outstanding: 0`
  and `claims: []`, while `validate --strict` reported the affected claim and
  post-rehash `claim-review --before` named it. Specified whitespace-only
  `claim_id` refusal; one `ERROR (CODE):` text prefix with bare fixed JSON
  `error` sentences; backup-generation reuse and `backup_created` reporting;
  exact JSON pretty-print, key order, newline and text line formats; plan-file
  symlink, non-blocking open, `fstat` regular check, bounded read and mid-read
  `OSError` rules; `STALE_MANIFEST` for reusing an applied plan without a
  refreshed expected digest; a pre-backup current-byte recheck and
  `SAVE_FAILED` mapping for `save_raw` stale-byte `OSError`; existing
  `load_manifest` behavior without an undefined oversized-manifest cap and no
  `_load_or_report` output; the tutorial's human-supplied wording and
  `not_evaluated` scientific boundary; exact digest commands; removal of
  unnecessary local absolute paths; and accurate security-adjacent panel
  eligibility. This amendment is design-only and approves nothing.
