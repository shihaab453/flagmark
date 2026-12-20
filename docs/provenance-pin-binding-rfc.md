# Explicit local provenance-pin binding RFC (Q20)

Status: design proposal, documentation only, 20 December 2026. This RFC
recommends **JUSTIFIED for Q21 implementation** and authorises nothing until
the eligible panel unanimously accepts it. Design acceptance is not
implementation acceptance; Q21 remains a separate reviewed implementation PR.
Nothing in this document changes source, tests, schemas, fixtures, adapters,
CLI output, workflow or authority behaviour.

The design was written against `main` at
`837d101efd00d69cf98ddc8bfdccd61b20ee5b77`, the merged Q19 PR #367 head that
includes the Q25 CLI-hints RFC. Prototype work ran in an independent disposable
clone and fixtures outside the repository; no tracked code or fixture was
added there.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. The proposed command is
an opt-in manifest writer with a bounded plan input, strict artifact-byte
verification, a protected writer lock, stale-base checks, backup generation,
atomic replacement and redacted refusals. Only the restricted three-seat
security-adjacent panel is eligible (direct routes only). Hosting-based or
hosting-fallback reviewer seats are excluded, and an unavailable seat is not
an ACCEPT.

## 1. Summary and decision

`flagmark experiment assurance` already distinguishes a declared provenance pin
(`metadata.provenance_pins` in run metadata) from a present artifact whose
bytes match that declaration. It never creates, edits or resolves the pin.
Today a researcher upgrades a declared pin to a verified present artifact in
two manual stages:

1. add the local file as an artifact through `author-batch`, then
2. rewrite the run's entire `metadata` field with `run --edit` so one pin
   object gains an `artifact_id`.

The second stage is the burden. `run --edit` replaces the whole top-level
`metadata` value instead of merging nested metadata. Q19's tutorial therefore
ships a 20-line Python helper to copy all metadata out of the manifest, change
one pin key and write a 1,386-byte generated edit payload. A simpler partial
metadata payload is accepted by `run --edit` and can silently delete unrelated
metadata keys and the other pins while `validate --strict` still exits `0`.
Our prototype confirmed this loss.

One narrow, explicit, opt-in command removes that manual whole-object rewrite:

```text
flagmark experiment pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]
runevidence pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]
```

The plan is one small JSON object naming one existing run, one existing pin
name, one existing recorded artifact ID and the SHA-256 of the exact manifest
bytes reviewed. Without `--apply` the command previews only: it takes no
writer lock, writes nothing, creates no backup and exits `0` or a refusal exit
`2`, just as `claim-correct` does. With `--apply` it takes the existing
protected writer admission lock, verifies the reviewed manifest digest, finds
exactly one matching run and pin, reuses the existing artifact-byte check and
caps, requires the present bytes to match both the recorded artifact digest
and the declared pin digest, updates only that pin's `artifact_id`, validates
the candidate manifest, creates or reuses the next backup generation, and
performs one staged atomic replacement. It never fetches a URL, rewrites a
declared digest, matches files by filename, promotes hash agreement to
scientific truth or adds a schema field.

Settled decisions for Q21:

- New subcommand `pin-bind`, not an extension of `run --edit`. Existing
  `run --edit`, `author-batch`, `artifact edit`, `assurance` and `validate`
  outputs, bytes and exits remain unchanged. A nested metadata merge inside
  `run --edit` would change an existing command's semantics and still need
  digest and writer guarantees that command does not have.
- A reviewed plan JSON bound to `expected_manifest_sha256`, matching the
  existing `claim-correct` pattern. The plan names `run_id`, `pin_name` and
  `artifact_id` with exact literal matching; there is no separate flag
  grammar, glob, selector or automatic derivation.
- Strict local artifact verification: the named artifact must be a recorded,
  present, readable, non-volatile regular file with a recorded digest, its
  present bytes must match the recorded digest and recorded size, and that
  verified digest must equal the declared pin digest. A mismatch, stale digest
  or unavailable file refuses with exit `2` and no write. The command never
  updates the artifact digest.
- Preserve everything else: only `pin["artifact_id"]` changes. The declared
  `sha256`, pin `name`, `notes`, other pins, other metadata keys, run fields,
  manifest section order and every reference remain byte-consistent through
  the existing raw round trip. An absent `artifact_id` is appended as the last
  key of that pin object; an existing key is updated in place.
- Refusal codes and text are fixed and redacted, using the existing
  `claim-correct` bounded-plan and backup/writer seams. The command exits `0`
  or `2` only and always reports `scientific_validity: "not_evaluated"`.

## 2. Measured user problem and existing-facility inventory

### 2.1 Q19 workflow measurement

Q19 (`docs/tutorial-celeste-rl.md` section 5, lines 262 to 613) demonstrates
how to upgrade the `evaluation_plan` pin on run `ppo-control-summary`. It works
and is honest, and it uses only existing commands plus helper code. The burden
is concrete when measured on a copied Celeste-like fixture:

| Step or artifact | Existing Q19 facility | Proposed `pin-bind` |
| --- | --- | --- |
| Add the local artifact | 1 JSON file (3 fields: `id`, `path`, `kind`) and 1 `author-batch` command | Unchanged: same artifact add remains necessary |
| Bind one pin | Hand-write or adapt a 20-line, 707-byte Python helper that reads the manifest and copies every metadata key | Write one 7-line, 267-byte plan object with 5 fixed keys |
| Intermediate file | Helper generates a 38-line, 1,386-byte edit payload containing all run metadata: `analysis_summary`, `celeste_rl_source`, `provenance_pins` (all 3 pins) and `role` | None; the plan is the only input |
| Mutating commands | Run helper, then `run --edit --file bind-pin.json` (2 invocations, 1 write command) | `pin-bind PATH --plan PLAN.json --apply` (1 invocation; preview is a separate explicit call if desired) |
| Stale-base protection | None across prepare and apply: helper reads the manifest, `run --edit` loads it again later and replaces metadata without comparing the reviewed bytes | Plan binds the exact manifest SHA-256; a changed manifest refuses `STALE_MANIFEST` before any no-op or write |
| Backup | `run --edit` creates no backup generation | Same backup-generation policy as `claim-correct`: save or reuse the newest generation under the writer lock |
| Digest guard before mutation | None: `run --edit` accepts any `artifact_id`, and the mismatch is discovered only later by `assurance` | Refuses a stale artifact digest (`ARTIFACT_STALE`) or declared mismatch (`PIN_DIGEST_MISMATCH`) with no write |
| Metadata safety | Payload replaces the whole top-level metadata object | Only `artifact_id` on the one matching pin changes; all unrelated keys, order and references survive |

Q19's real tutorial also carries an 18-line JSON summarizer helper for reading
`assurance --json`; that is presentation, not binding, and is not counted in
the binding burden above.

The footgun is not hypothetical. On a fresh copy of the fixture, adding the
artifact and submitting this partial payload through `run --edit` exited `0`
and `validate --strict` exited `0`, yet the resulting run metadata contained
only the single supplied pin:

```json
{
  "id": "ppo-control-summary",
  "metadata": {
    "provenance_pins": [
      {
        "name": "evaluation_plan",
        "sha256": "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7",
        "artifact_id": "ppo-evaluation-plan"
      }
    ]
  }
}
```

The keys `role`, `analysis_summary`, `celeste_rl_source` and the other two PPO
pins were silently dropped. `validate --strict` cannot catch this because
`metadata` is free-form. The Q19 helper avoids the loss only by requiring a
programmer to copy the whole object, and the helper still has no stale-base
check between reading the manifest and the later `run --edit`.

The same bind on a mismatching local copy is worse under existing facilities:
`run --edit` still exits `0` and records the mismatched `artifact_id`; only a
separate `assurance` report shows `declared_mismatch`. The tutorial is right to
show that honest observation, but an explicit binding operation should refuse a
known digest mismatch cleanly and leave the pin unbound.

### 2.2 Existing-code inventory

- `src/runevidence/batch_authoring.py:922` (`plan_batch`) validates and plans
  additive batches. Runs and artifacts are ordered sections; an existing run or
  artifact with different content is refused at lines 1132 and 1147 rather
  than edited. The artifact path reads bytes through the protected snapshot
  reader and schema validation, so `author-batch` remains the right way to add
  a formerly absent local file. It cannot add an `artifact_id` to an existing
  pin in an existing run.
- `src/runevidence/authoring.py:377` (`edit_run`) merges supplied top-level
  run keys from `_RUN_EDITABLE` at line 342 by assignment. A supplied
  `metadata` value therefore replaces the entire metadata object. `cmd_run` at
  `src/runevidence/cli.py:565` routes `--edit` through `_author_manifest` at
  line 1447. `_author_manifest` validates schema and link types, uses
  `save_raw` at line 1476 with the loaded snapshot bytes, takes the writer lock
  for a real write, and creates no backup generation. Its `--dry-run` reads
  the manifest and validates but takes no lock and writes nothing.
- `src/runevidence/authoring.py:246` (`edit_artifact`) and
  `_ARTIFACT_EDITABLE` at line 236 refuse identity, path, digest and size
  fields. It also cannot touch run metadata pins.
- `src/runevidence/run_assurance.py:295` (`assurance`) is read-only and
  classifies pins in `_provenance_pins` at line 137. A pin is
  `verified_present_bytes` only when the named artifact is byte-verified and
  its verified digest equals the declared digest. `validate --strict` remains
  an integrity check, not a pin policy gate.
- `src/runevidence/claim_correct.py` provides the established narrow-writer
  pattern this RFC reuses: bounded regular-file plan reading at line 103,
  pinned success envelope at line 181, fixed refusal catalogue at line 27, and
  CLI lock/writer handling at `src/runevidence/cli.py:1274`. In particular
  `--apply` holds `_writer_lock`, compares the manifest bytes against the
  plan digest, rechecks current bytes before backup, uses
  `_write_backup_generation` at line 4346 and `_reusable_backup` at line 4412,
  and calls `save_raw` with the expected snapshot bytes. Earlier backup
  generations are never overwritten or deleted.
- `src/runevidence/checks/files.py:1287` (`check_artifact`) and
  `src/runevidence/checks/__init__.py:314` (`run_checks`) own the one
  protected artifact check, path-containment rules, snapshot caps and
  structured-locator rules. `MAX_FILE_BYTES` (50 MiB) and the 128 MiB
  TensorBoard snapshot cap remain the only artifact caps. The new command must
  reuse these checks and must not add a second hashing or path implementation.

No existing command both verifies the recorded artifact against present bytes
and edits one existing pin in one validated, locked, backed-up operation.
`author-batch` cannot edit an existing run; `run --edit` has neither nested
metadata merge nor digest/stale-base protection nor backup; `assurance` is
read-only. The problem is material, the proposed reduction is concrete, and
the recommendation is **JUSTIFIED**, not `NOT JUSTIFIED`.

## 3. Proposed command and plan contract

### 3.1 Command grammar

```text
flagmark experiment pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]
runevidence pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]
```

`PATH` is the existing experiment folder or manifest file accepted by the
current loader. `--plan` is required and names one bounded UTF-8 JSON object.
`--apply` and `--dry-run` are mutually exclusive argparse options: combining
them is a usage error on stderr with exit `2`, no manifest read, no plan parse
and no write. `--dry-run` is an explicit synonym for the default preview.
Without `--apply`, no lock is taken, no temp file or backup is created, and
nothing is written.

The command exits `0` for a preview, successful apply or verified no-op, and
`2` for every refusal or usage failure. It never exits `1`: it is not a
finding gate. No other command's flags, text, JSON or exits change.

### 3.2 Binding plan JSON

The plan has exactly five keys and at most 65,536 bytes:

```json
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c"
}
```

- `format` must equal `runevidence-provenance-pin-binding-plan-v1`.
- `run_id`, `pin_name` and `artifact_id` are exact, literal, non-blank UTF-8
  strings. They are not trimmed, case-folded, interpreted as patterns or
  treated as file paths. The pin name is compared only against the `name`
  field of objects in that run's `metadata.provenance_pins` list; the artifact
  ID is compared only against recorded manifest artifact IDs.
- `expected_manifest_sha256` is 64 hex characters of the exact
  `runevidence.json` bytes reviewed by the caller. Either hex case is accepted
  and normalised to lowercase. It is not a fingerprint, schema version or
  artifact digest. Obtain it with `sha256sum experiment/runevidence.json` on
  POSIX or `Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json`
  in PowerShell, and recompute it after every manifest change.
- The plan reader uses the same safety shape as `claim-correct`: open the file
  read-only with non-blocking, close-on-exec and no-controlling-terminal flags
  where available; `fstat` the opened descriptor and require a regular file;
  read at most 65,536 bytes plus one in bounded chunks; reject duplicate JSON
  object keys, non-finite constants, invalid UTF-8, missing or extra keys,
  wrong format, non-blank failures, bad hex or any open, `fstat` or read
  error. A symlink whose opened target is a regular file is accepted; a FIFO,
  directory, device, dangling/looping symlink or oversize file is refused as
  `INVALID_PLAN` without blocking or a traceback.
- The plan is a review token. Reusing an applied plan without refreshing
  `expected_manifest_sha256` refuses `STALE_MANIFEST`, including when the pin
  is already bound. This matches the existing `claim-correct` contract.

No new manifest schema version, persisted field or JSON schema is introduced.
`metadata.provenance_pins[].artifact_id` already exists in the assurance
contract documented in `docs/claim-review-and-assurance.md` lines 207 to 213.

## 4. Verification rules and decisions

### 4.1 Ordered evaluation

Every preview and apply performs these checks in order against one loaded
manifest snapshot:

1. **Plan validity**: malformed, unavailable or oversize plan is
   `INVALID_PLAN`, before any manifest read or write.
2. **Manifest load**: missing, unreadable, invalid UTF-8/JSON/schema, duplicate
   object keys or invalid links is `MANIFEST_INVALID`. The existing protected
   loader and validation are used; its path-bearing diagnostics are discarded
   from output.
3. **Reviewed bytes**: compare the SHA-256 of the loaded manifest source bytes
   with the plan's expected digest using a constant-time comparison. A
   difference, including any unrelated intervening edit or whitespace change,
   is `STALE_MANIFEST` before any no-op or write.
4. **Exactly one run**: find entries in `runs` whose `id` equals `run_id`.
   Zero is `RUN_NOT_FOUND`; more than one is `AMBIGUOUS_RUN`. Duplicate run IDs
   are refused rather than silently selecting one.
5. **Pin collection and exact name**: run metadata must be an object with a
   `provenance_pins` list. A missing metadata or missing `provenance_pins` is
   `PIN_NOT_FOUND`. A present value that is not a list is `INVALID_PIN`. Find
   list entries that are objects whose `name` equals `pin_name`. Zero is
   `PIN_NOT_FOUND`; more than one is `AMBIGUOUS_PIN`.
6. **Pin shape**: the selected pin must carry a 64-hex string `sha256`
   (normalised to lowercase for comparison). Otherwise `INVALID_PIN`.
7. **Existing binding policy**: an absent or `null` `artifact_id` means
   unbound and may be bound. An existing string `artifact_id` equal to the
   planned ID is treated as a repeat candidate. Any existing string naming a
   different artifact is `ALREADY_BOUND`, and a non-string non-null value is
   `INVALID_PIN`. There is no automatic rebinding in v1.
8. **Exactly one artifact**: find entries in `artifacts` whose `id` equals
   `artifact_id`. Zero is `ARTIFACT_NOT_FOUND`; more than one is
   `AMBIGUOUS_ARTIFACT`.
9. **Verifiable present bytes**: classify the target artifact through the
   existing artifact check rather than a new hasher. It must be a file artifact
   (not directory), non-volatile, with a recorded 64-hex `sha256`, present at
   its recorded relative path through the existing containment rules, readable
   through the existing protected reader and streamed check, and not over its
   applicable existing cap. Missing, unreadable, non-regular, path-refused,
   over-cap, directory, volatile or digest-less artifacts are
   `ARTIFACT_NOT_VERIFIABLE`. If the present bytes fail the recorded digest or
   recorded size (`hash-mismatch` or `size-mismatch`), the result is
   `ARTIFACT_STALE`. Only the named artifact's byte-verification is required:
   unrelated manifest findings are not reclassified by this command, and
   `validate`/`assurance` continue to report them independently.
10. **Three-way digest agreement**: after byte verification, the verified
    present-byte digest equals the recorded artifact digest. If the declared
    pin digest differs from that verified digest, refuse
    `PIN_DIGEST_MISMATCH`. The declared digest is never rewritten to match
    local bytes, and the recorded artifact digest is never rewritten here.
    When all three agree, the binding is eligible.
11. **Repeat/no-op**: if the pin already names the same artifact and all
    checks above pass, return exit `0` with `changed: false`, `written: false`,
    `backup: null` and `backup_created: false`; write nothing and create no
    backup. If the same already-bound pin now fails artifact verification, the
    artifact error is refused rather than reported as a no-op.
12. **Candidate edit**: set only `pin["artifact_id"] = artifact_id`. If the
    key is absent, append it as the last key of that pin object; if present
    (including `null`), update it in place. Then validate the complete candidate
    through existing schema and link-type validation and serialise through the
    existing `dump_raw`. Any validation or serialisation failure is
    `INVALID_EDIT`, with no write. Everything else in the manifest remains
    logically identical in existing key order.

Preview runs this verification and reports the prospective manifest SHA-256
without locking or writing. Apply repeats verification under the writer lock,
so a change between preview and apply is re-evaluated rather than trusted.

### 4.2 Refusal catalogue

All refusals exit `2`, write nothing and create no backup. Messages are fixed,
value-free sentences with no manifest path, plan path, path or artifact
identifiers from the request, digest values, OS error text or traceback. Only
`SAVE_FAILED` adds a `backup` base filename, the same narrow exception as
`claim-correct`.

| Code | Trigger | Fixed `error` sentence |
| --- | --- | --- |
| `INVALID_PLAN` | Unreadable, non-regular, oversize, malformed, duplicate-key, wrong-key, bad-format, bad-hex or blank-field plan | `The provenance-pin binding plan is malformed, unavailable or too large; nothing was written.` |
| `MANIFEST_INVALID` | Missing, unreadable, invalid UTF-8/JSON/schema, duplicate-key or invalid manifest | `The manifest could not be loaded; nothing was written.` |
| `STALE_MANIFEST` | Expected manifest digest differs, or the pre-backup current-byte recheck fails or differs | `The manifest changed since the plan was prepared; nothing was written. No backup was made.` |
| `RUN_NOT_FOUND` | No run has the planned exact ID | `The manifest has no run with the planned ID; nothing was written.` |
| `AMBIGUOUS_RUN` | More than one run has the planned exact ID | `The manifest has more than one run with the planned ID; nothing was written.` |
| `PIN_NOT_FOUND` | Run metadata or pin list absent, or no pin has the planned exact name | `The planned run has no provenance pin with the planned name; nothing was written.` |
| `AMBIGUOUS_PIN` | More than one pin in the run has the planned exact name | `The planned run has more than one provenance pin with the planned name; nothing was written.` |
| `INVALID_PIN` | Pin list not a list, selected pin lacks a 64-hex `sha256`, or existing `artifact_id` is a non-null non-string | `The planned provenance pin or pin list is malformed; nothing was written.` |
| `ALREADY_BOUND` | Pin already names a different artifact ID | `The planned provenance pin already names a different artifact; nothing was written.` |
| `ARTIFACT_NOT_FOUND` | No artifact has the planned exact ID | `The manifest has no artifact with the planned ID; nothing was written.` |
| `AMBIGUOUS_ARTIFACT` | More than one artifact has the planned exact ID | `The manifest has more than one artifact with the planned ID; nothing was written.` |
| `ARTIFACT_NOT_VERIFIABLE` | Directory, volatile, digest-less, missing, unreadable, path-refused or over-cap target artifact | `The planned artifact is not a present, readable, non-volatile regular file with a recorded digest; nothing was written.` |
| `ARTIFACT_STALE` | Present artifact bytes differ from recorded digest or size | `The planned artifact bytes no longer match the recorded artifact digest; nothing was written.` |
| `PIN_DIGEST_MISMATCH` | Verified artifact digest differs from declared pin digest | `The verified artifact digest differs from the declared pin digest; nothing was written.` |
| `INVALID_EDIT` | Existing manifest validation or serialisation rejects the candidate | `The planned pin binding is not valid for this manifest; nothing was written.` |
| `BUSY` | Another cooperating writer holds the folder admission lock | `another RunEvidence writer is updating the manifest. Nothing was written.` |
| `LOCK_UNAVAILABLE` | POSIX admission lock cannot be obtained for a reason other than contention | `the manifest folder could not be locked. Nothing was written.` |
| `BACKUP_FAILED` | Next backup generation cannot be created | `The previous manifest could not be backed up; the manifest was not replaced.` |
| `SAVE_FAILED` | Staged replacement cannot complete, including `save_raw` stale-byte failure | `The manifest could not be replaced. The previous manifest is saved in {backup}.` |

`INVALID_PLAN` and usage failures occur before any manifest read. `BUSY` and
`LOCK_UNAVAILABLE` occur before loading under the admission lock where POSIX
directory `flock` is available. On hosts without it (including Windows), the
existing legacy unlocked writer behavior applies: no serialization parity is
claimed and a non-cooperating writer can still race between the final byte
check and replacement. That is the unchanged writer boundary shared with
`claim-correct`, not a new guarantee.

### 4.3 Apply, lock, backup and atomic replacement

`--apply` reuses the `claim-correct` write sequence without adding a writer:

1. Take `_writer_lock(PATH, enabled=True)` on hosts that support POSIX
   directory admission. Map contention to `BUSY` and other lock failures to
   `LOCK_UNAVAILABLE` before any manifest read.
2. Load under the held lock, verify the reviewed manifest digest and perform
   the ordered checks in section 4.1.
3. For a verified no-op, return success without rechecking bytes for a write
   or creating a backup.
4. Compare the current manifest file bytes with the loaded snapshot. A change
   or read failure is `STALE_MANIFEST` with no backup.
5. Reuse or create the next backup generation exactly as `claim-correct`:
   the newest existing regular non-alias file holding the exact current
   manifest bytes is reused and reports `backup_created: false`; otherwise
   `runevidence.json.bak` or the next `.bak.N` generation is created with
   `backup_created: true`. Earlier generations are never overwritten or
   deleted. A backup failure is `BACKUP_FAILED` before replacement.
6. Call existing `save_raw` with the original `source_bytes` as
   `expected_bytes`, staging a complete UTF-8 manifest text beside the
   manifest and replacing it only after the stale-byte check. A failure after a
   backup was created reports `SAVE_FAILED` and names only the backup base
   filename.

## 5. Output contract

### 5.1 Success JSON

Successful preview, apply and no-op output one JSON document with keys in this
exact order, emitted with `ensure_ascii=True`, `allow_nan=False`, `indent=2`
and one trailing LF:

```json
{
  "format": "runevidence-provenance-pin-bind-v1",
  "ok": true,
  "dry_run": true,
  "written": false,
  "changed": true,
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "declared_sha256": "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7",
  "recorded_artifact_sha256": "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7",
  "verified_artifact_sha256": "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7",
  "expected_manifest_sha256": "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c",
  "current_manifest_sha256": "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c",
  "result_manifest_sha256": "d13f88bbe1add96622407312e2eb52d598dcff2e33c0b2543ba206f3198d238e",
  "backup": null,
  "backup_created": false,
  "local_verification": "artifact_bytes_match_declared_pin_digest",
  "scientific_validity": "not_evaluated",
  "exit_code": 0
}
```

Field meanings:

- `dry_run`, `written`, `changed`: preview has `dry_run: true`,
  `written: false`; apply has `dry_run: false`; `written` is true only when
  the manifest was replaced; `changed` is false only for a verified no-op.
- `run_id`, `pin_name`, `artifact_id`: exact recorded identifiers that matched.
- `declared_sha256`, `recorded_artifact_sha256`, `verified_artifact_sha256`:
  lowercase 64-hex digests. They are equal on success; showing all three
  separates declaration, recorded artifact metadata and present-byte
  verification even in output.
- `expected_manifest_sha256`, `current_manifest_sha256`,
  `result_manifest_sha256`: reviewed digest, loaded digest and prospective or
  resulting digest. On no-op, result equals current. On preview, `backup` is
  `null`; on apply, `backup` is the base filename of the reused or created
  generation and `backup_created` says which.
- `local_verification: "artifact_bytes_match_declared_pin_digest"` and
  `scientific_validity: "not_evaluated"` are constant. No field claims
  scientific validity, commit ancestry, plan execution or remote availability.

### 5.2 Refusal JSON

Refusals emit one `runevidence-provenance-pin-bind-v1` document with
`format`, `ok: false`, `code`, `error`, `exit_code: 2`, and `backup` last only
for `SAVE_FAILED`, using the fixed sentence from section 4.2. No refusal
includes a path, request ID, digest, input excerpt, OS message or traceback.

### 5.3 Text output

Text preview, apply and no-op use fixed line shapes with JSON-escaped literals
(`ensure_ascii=True`) for identifiers and digests, so control characters or
newlines in a recorded pin name cannot forge lines:

```text
Pin "evaluation_plan" on run "ppo-control-summary" would name artifact "ppo-evaluation-plan".
  declared pin sha256: "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7"
  verified artifact sha256: "326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7"
Manifest sha256: "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c" -> "d13f88bbe1add96622407312e2eb52d598dcff2e33c0b2543ba206f3198d238e"
Local verification: artifact bytes matched the declared pin digest. Scientific validity: not evaluated.
Dry run: nothing was written. No backup was made.
```

Apply prints `Pin ... is now bound to artifact ...`, the same digest lines, a
`Saved the previous manifest to <backup>` or
`The previous manifest is already saved in <backup>` line, and the same footer.
No-op prints `Pin ... already names artifact ... with matching verified bytes.`,
`Manifest sha256: <current> (unchanged)`, the footer, and either
`Dry run: nothing was written. No backup was made.` or
`Nothing was written. No backup was made.`. Refusal text is exactly one line:
`ERROR (CODE): <fixed sentence>`. No text output includes the manifest path or
plan path.

## 6. Trust boundary, caps and non-goals

- The operation is local-only. It does not open network sockets, fetch URLs,
  resolve remote paths, search directories for a filename matching a plan,
  load checkpoints, execute artifact contents or deserialise non-JSON data.
  Only the exact recorded artifact ID is checked; a matching filename or
  similarly named path is never selected automatically.
- Present bytes are checked once at command time through the existing
  protected reader and checks. The command does not freeze or rewrite the
  source file; a later byte mutation is reported by `validate` and `assurance`
  exactly as today. The written metadata records the binding that was verified
  at apply time, not a perpetual truth.
- Hash agreement is limited evidence: the command reports
  `local_verification: "artifact_bytes_match_declared_pin_digest"` and
  `scientific_validity: "not_evaluated"`. It does not assert that the artifact
  was used in a run, that the declared digest originated in a trusted chain,
  or that any claim is scientifically true.
- An intentionally unresolved pin stays unbound unless the caller explicitly
  runs `pin-bind`. There is no automatic resolution, no default target and no
  background scan. A pin with no `artifact_id` remains `declared_unverified`
  in `assurance`; leaving the mismatch unbound is safe.
- No new persisted field, schema version, migration, SQLite cache table,
  adapter change, workspace command or global config is added. `config` is
  optional artifact `kind` metadata only; it is not a binding criterion.
- Existing `validate`, `assurance`, `assurance-gate`, `claim-correct`,
  `author-batch`, `run --edit`, `artifact edit` and `run` behavior stays
  byte-identical by default. Only callers invoking the new subcommand see new
  output. There is no new gate or CI policy in this RFC; `assurance-gate`
  remains the policy gate over existing assurance state if teams want one.
- Caps: plan 65,536 bytes; plan chunks 8 KiB; plan opened non-blocking with
  regular-file `fstat`; artifact reads and hashes reuse existing caps and
  path rules (`50 MiB` general, `128 MiB` applicable TensorBoard snapshot,
  existing structured locator limits); manifest loads use the existing loader.
  Success envelopes have a fixed field set whose only variable strings are
  recorded identifiers and digests; no new output cap is needed beyond
  existing manifest size and JSON escaping.

Open design questions for the panel, with proposed defaults already reflected
above:

1. Should a pin already bound to a different artifact be permanently refused
   (`ALREADY_BOUND`, proposed) or later allow an explicit reviewed rebind
   flag? Proposed v1 refuses to keep the operation purely additive to one
   unbound pin.
2. Should artifact verification be target-only (proposed, matching how
   `assurance` classifies that pin and how `run --edit` does not gate on
   unrelated integrity) or require a clean manifest-wide `validate`? A
   manifest-wide precondition would make binding fail on unrelated errors and
   duplicate the `assurance-gate` policy boundary.
3. Should an already-bound pin whose artifact later becomes stale report a
   no-op (proposed: refuse `ARTIFACT_STALE`) so a repeat cannot look clean when
   the bound evidence is no longer verified?

## 7. Conditional Q21 implementation and test plan

If the panel accepts this RFC, Q21 should add one narrow module and CLI entry
without changing existing commands:

- A `pin_bind` module owning plan parsing, fixed refusal/success envelopes and
  text formatting, reusing the `claim_correct` safety pattern and the existing
  `load_manifest`, `load_raw`, `dump_raw`, `save_raw`, `_writer_lock`,
  backup-generation and artifact-check helpers. No second verifier.
- Registration in `src/runevidence/cli.py` as `pin-bind` on the experiment
  command surface, shared by `flagmark experiment` and legacy `runevidence`,
  with the `claim-correct` argument pattern. Add the row to
  `docs/cli-reference.md` and the authoring/assurance documentation only in the
  implementation PR after this design is accepted.
- Tests in a focused new file plus targeted additions to
  `tests/test_claim_review_assurance.py`, writer-admission tests and public
  text checks:
  - Correct Celeste-like fixture (matching declared digest): preview exits
    `0`, `dry_run: true`, `changed: true`, `written: false`, no backup and
    unchanged manifest bytes; apply exits `0`, `written: true`, one backup
    generation and verified pin `verified_present_bytes` in `assurance`;
    unrelated metadata keys, order, pins and references are unchanged.
  - Wrong digest: preview and apply exit `2` `PIN_DIGEST_MISMATCH`; manifest
    bytes and backup set are unchanged; assurance still reports
    `declared_unverified` with no mismatch row because the pin stays unbound.
  - Stale artifact bytes after recording: preview and apply exit `2`
    `ARTIFACT_STALE` with no write and no digest rewrite.
  - Missing, unreadable, non-regular, directory, volatile and digest-less
    artifacts: `ARTIFACT_NOT_VERIFIABLE` with no write.
  - Missing/duplicate run, missing/duplicate pin name, malformed pin list or
    digest, missing/duplicate artifact, and `ALREADY_BOUND` different artifact:
    exact refusal code, text and JSON, no write.
  - Repeat with refreshed expected digest and same binding: exit `0`, no-op
    `changed: false`, `written: false`, no new backup. Old plan after apply:
    `STALE_MANIFEST` exit `2`, no write.
  - Manifest changed between review and apply, and between verification and
    pre-backup recheck: `STALE_MANIFEST`, no write, no backup. Lock contention:
    `BUSY`; unavailable admission lock: `LOCK_UNAVAILABLE`, no manifest read or
    write. Inject backup and save failures: exact backup behavior and
    `SAVE_FAILED` base filename only.
  - Plan limits and redaction: oversize, duplicate-key, non-finite, wrong
    format/key/hex, FIFO/directory/dangling/looping symlink, symlink to regular
    file accepted, no path/ID/input in refusal output, ASCII JSON escaping,
    text parity.
  - Legacy parity: existing authoring, assurance, claim-correct and
    author-batch outputs/exits unchanged; Windows legacy unlocked writer tests
    match the documented boundary; public-text and docs checks clean; full CI.

## 8. Design-only prototype evidence

Recorded in the disposable environment; no tracked implementation:

- Base: `origin/main` `837d101efd00d69cf98ddc8bfdccd61b20ee5b77`
  (`docs: add provenance-pin resolution tutorial scenario`), cloned from
  `https://github.com/shihaab453/flagmark.git` and fetched before branching.
- Fixture: synthetic Celeste-like aggregate fixture in the disposable
  workspace, generated with the committed generator and initialized with the
  7-run, 17-result, 3-claim batch. Plan bytes 63 bytes,
  SHA-256 `326108809e361d9b2a5f47a2d52d276ad4d352af33697205ee13fd0923c45dc7`.
  Matching artifact digest equals that value; mismatching copy adds one LF and
  hashes to
  `348bc9d12a52a0fa09487b2800bdf2e45f81c3948a7b7fa09ca80aaa584d0ac9`.
- Existing Q19 workflow on copied fixtures (`evidence/existing-workflow.log`):
  `author-batch` adding the artifact exits `0` with one changed artifact and
  backup `.bak.2`; the helper runs and `run --edit` exits `0` both for the
  matching and mismatching copies. Matching copy: manifest SHA-256
  `d13f88bbe1add96622407312e2eb52d598dcff2e33c0b2543ba206f3198d238e`,
  `validate --strict` exit `0`, assurance `artifacts_byte_verified: 6`,
  `provenance_pins_verified_present_bytes: 2`,
  `provenance_pins_declared_unverified: 7`,
  `provenance_pins_mismatch: 0`, pin `verified_present_bytes`. Mismatching
  copy: manifest SHA-256
  `ba0326b9afadadf5e6b8dae34e10f7761d2acae34fa23bedcbe02ca15451f88f`,
  `validate --strict` exit `0`, assurance
  `provenance_pins_verified_present_bytes: 1`,
  `provenance_pins_declared_unverified: 8`,
  `provenance_pins_mismatch: 1`, pin `declared_mismatch`. No backup is created
  by `run --edit`; the mismatch was accepted into the manifest.
- Naive partial metadata payload (`evidence/naive-metadata-clobber.log`):
  `run --edit` exit `0`, `validate --strict` exit `0`, metadata reduced to
  `{"provenance_pins": [one pin]}`, dropping the unrelated keys and two pins
  described in section 2.1.
- Proposed prototype (design-only script in the disposable workspace,
  importing existing manifest, check, lock and save seams; workflow log and
  preservation log in the disposable evidence directory):
  - Matching copy after artifact add: manifest SHA-256
    `a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c`.
    Preview exits `0`: `dry_run: true`, `written: false`, `changed: true`,
    `backup: null`, prospective result SHA-256
    `d13f88bbe1add96622407312e2eb52d598dcff2e33c0b2543ba206f3198d238e`;
    manifest bytes and backup set unchanged. Apply exits `0`:
    `written: true`, `changed: true`, `backup: "runevidence.json.bak.3"`,
    `backup_created: true`, same result SHA-256; `validate --strict` exit `0`;
    assurance shows 6 byte-verified artifacts, 2 verified pins, 7 declared
    unverified, 0 mismatch, pin `verified_present_bytes`. Refreshed plan
    repeat exits `0` with `written: false`, `changed: false`, `backup: null`,
    no new backup and unchanged manifest hash; old plan exits `2`
    `STALE_MANIFEST`. Preservation check: excluding the added `artifact_id`,
    pre-apply and post-apply manifest objects are identical; metadata key order
    `analysis_summary`, `celeste_rl_source`, `provenance_pins`, `role` is
    preserved; all other pins and types are preserved; pin key order gains
    `artifact_id` last; declared `sha256` is untouched; backup `.bak.3` bytes
    match the pre-apply hash.
  - Mismatching copy after artifact add: manifest SHA-256
    `cf063b384fb91fa31f6d31d8d99c70a75de98dd929a1432791461d4a4996569f`.
    Preview and apply both exit `2` `PIN_DIGEST_MISMATCH`; manifest SHA-256 is
    unchanged before and after both, no new backup, `validate --strict` remains
    `0`, assurance stays 1 verified / 8 declared unverified / 0 mismatch and
    the pin stays unbound (`artifact_id: null`, `declared_unverified`).
  - Stale copy: artifact recorded from matching bytes then mutated by one LF
    before binding. Preview and apply exit `2` `ARTIFACT_STALE`; manifest
    SHA-256 stays `a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c`;
    no write and no digest rewrite; `validate --strict` reports the changed
    artifact (exit `1`) and assurance keeps the pin unbound.
  - Text prototype check: no-op preview/apply prints unchanged digest line and
    footer, old-plan refusal prints exactly
    `ERROR (STALE_MANIFEST): The manifest changed since the plan was prepared; nothing was written. No backup was made.`

Limits of this prototype: the fixture is synthetic and local; no real
Celeste-RL checkout was copied or modified; the prototype predates tests and
Windows execution; lock contention, injected I/O failures, hostile plan shapes
and full regression coverage remain Q21 obligations. No tracked source, test,
schema or fixture changed in this design stage.

Recommendation: **JUSTIFIED**. Accept this RFC as the Q20 design gate and
authorise Q21 under the same restricted security-adjacent panel and unchanged
owner approval rules.
