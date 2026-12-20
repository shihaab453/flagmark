# Authoring error context RFC (Q04)

Status: proposed design gate. Not implemented. Design acceptance is not
implementation acceptance.

The code and test inventory is written against `main` at
`33625ebcf7c6cc7498f8a610e7307869eebd8574`.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. This unit changes
public refusal text and error redaction for manifest validation failures. It
does not change schemas, flags, refusal codes or success output. Eligible panel:
Opus, Sol and DeepSeek only. The ordinary four-seat panel (Opus, Sol, Neon,
DeepSeek) is not eligible for this security-adjacent unit. Neon and Gemini are
excluded because they are Gemini-based reviewers and this unit is about error
redaction and trust-boundary refusal text; the Opus seat must use its direct
route, not a Google-hosted fallback. An unavailable seat is recorded as
unavailable, never as ACCEPT, and is never replaced by Neon or Gemini.

## 1. Problem statement

Q03 exercised the published 0.2.0a2 workflow on a disposable copy of
`examples/dogfood-mlp-sweep`. Four authoring refusals were materially harder to
act on than necessary:

1. `flagmark experiment migrate . 0.3` refused with a fixed line that says the
   command line is invalid but does not show the required `PATH --to VERSION`
   form.
2. `flagmark experiment result add` with a JSONL locator object on a schema 0.1
   manifest printed a raw pydantic `ValidationError` string. That string
   included an `input_value` fragment from the manifest and a pydantic URL. It
   mentioned `schema_version 0.3` only inside the wrapped exception and gave no
   migration command.
3. `flagmark experiment author-batch` refused a structured locator object with
   `results[2] uses an unsupported locator kind ...`, which omits the field name
   `results[2].locator` and offers no safe next step.
4. `flagmark experiment author-batch` refused a claim whose `supports` target
   was not yet present with `claim '...' supports names '...', which is not in
   the manifest`, which names the problem but gives no remediation.

The goal is narrow, reproducible context and safe remediation for these cases.
The JSON envelopes, exit codes, no-write behaviour, and ordinary human output
for successful commands stay unchanged.

## 2. Current code and test inventory

### 2.1 Migrate argument boundary and fixed error catalogue

- `src/runevidence/cli.py`: `_MIGRATE_ERROR_FORMAT` and
  `_MIGRATE_ERROR_TEXT` at `src/runevidence/cli.py:2897`, the fixed text table
  indexed by closed refusal code. Its comment states: "One fixed line per
  closed code. Paths, submitted values, IDs, loader or OS text and tracebacks
  never enter this table or its output."
- `_migrate_failure` at `src/runevidence/cli.py:2948` renders either the closed
  JSON error document or one fixed text line.
- `cmd_migrate` at `src/runevidence/cli.py:2992` handles target validation,
  reads, locking and success output. It does not handle command-line grammar;
  grammar is handled before it.
- `_migrate_main` at `src/runevidence/cli.py:4988` captures parser stderr,
  discards argparse diagnostics, and returns `_migrate_failure("INVALID_ARGUMENTS",
  as_json)` on a parser `SystemExit` with a nonzero code. `--json` is read from
  raw argv so a grammar failure still emits the requested document kind.
- `src/runevidence/flagmark_cli.py` delegates `flagmark experiment ...` to
  `runevidence.cli.main` unchanged (`main` at
  `src/runevidence/flagmark_cli.py:108`). Any change to the shared migrate text
  therefore appears identically on both `flagmark experiment migrate` and
  legacy `runevidence migrate`.

### 2.2 Authoring validation error path

- `src/runevidence/authoring.py`: `_validate` at
  `src/runevidence/authoring.py:89` calls `validate_manifest(raw)`. Its current
  failure branch at line 93 is:

  ```python
  except Exception as exc:
      raise AuthoringError(f"the edited manifest is not valid: {exc}") from None
  ```

  This embeds the full string of any exception, including pydantic's
  `ValidationError` string with `input_value`, `input_type` and the pydantic
  error URL.
- `add_result` at `src/runevidence/authoring.py:117` and `edit_result` at
  `src/runevidence/authoring.py:136` append or patch the result and call
  `_validate(raw)`. The same `_validate` path is used by other authoring
  mutations.
- `_author_manifest` at `src/runevidence/cli.py:1223` catches
  `AuthoringError` and prints the text form as `ERROR: {exc}` followed by
  `Nothing was written.`, or the JSON form
  `{"format": "runevidence-authoring-v1", "ok": false, "error": str(exc),
  "exit_code": 2}`. It returns exit code 2 before any save.
- `src/runevidence/models.py`: `_version_specific_shape` at
  `src/runevidence/models.py:2263` is the base 0.1 to 0.3 dispatcher on
  `Manifest`. There is
  no separate `Manifest03` class at this base; the base `Manifest` class covers
  schema 0.1, 0.2 and 0.3. Its final `else` branch at line 2505 raises
  `ValueError("object locators require schema_version 0.3")` when a result
  contains a `JsonlLocator` object under a schema 0.1 or 0.2 declaration.
  `Manifest04` and later subclasses carry the 0.4 and later locator unions.
- `src/runevidence/manifest.py`: `validate_manifest` at
  `src/runevidence/manifest.py:337` dispatches schema 0.4 and later to their
  version models and sends schema 0.1, 0.2 and 0.3 to `Manifest.model_validate`.

### 2.3 Batch authoring validation paths

- `src/runevidence/batch_authoring.py`: `_normalise_result` at
  `src/runevidence/batch_authoring.py:287` normalises one result entry. It
  rejects a non-string, non-null locator at line 305 with
  `f"{where} uses an unsupported locator kind; batch authoring accepts only a
  JSON-pointer string locator or null"`. `where` is `results[N]` from
  `_plan_batch`, so the field name `.locator` is missing.
- `_normalise_result` also checks a string pointer starts with `/` at line 308.
- `_plan_batch` at `src/runevidence/batch_authoring.py:554` validates sections,
  duplicate IDs, artifacts, locators, cross references and the final manifest.
  Its claim reference loop at line 879 rejects `supports` and `contradicts`
  targets with `claim {ident!r} {key} names {target!r}, which is not in the
  manifest` at line 883, without a remediation sentence.
- `_plan_batch` also keeps existing refusals for duplicate IDs at line 621,
  a locator on an existing artifact with no recorded digest at line 485, a
  locator with no `artifact_id` at lines 785 and 812, and missing pointer
  values in `_validate_locator` at line 430.
- `_batch_failure` at `src/runevidence/cli.py:1294` emits either the indented
  JSON document with `format`, `ok`, `error`, `exit_code` (and optional `code`
  only for BUSY/LOCK_UNAVAILABLE) or the text form `ERROR: {message}` followed
  by `Nothing was written.`. `cmd_author_batch` at
  `src/runevidence/cli.py:1314` calls it for read and plan refusals and returns
  exit code 2 before writing a backup or replacing the manifest.

### 2.4 Existing contracts that constrain this change

These contracts are enforced by existing tests and documentation and must be
preserved:

- `tests/test_cli_migrate.py` header: "Every refused invocation must emit
  exactly one fixed document with a closed code, exit 2, and no submitted
  token, path, ID, value or hash. JSON success never contains a path; text
  success may show only the resolved manifest and resolved backup."
- Migrate error JSON keys are exactly `{"format", "ok", "exit_code", "error"}`
  with `"format": "runevidence-migrate-error-v1"`, `"ok": false`,
  `"exit_code": 2` and `"error": {"code": CODE}`. Success JSON keys are exactly
  `{"format", "ok", "from", "to", "changed", "dry_run", "backup"}`.
- `test_grammar_failures_are_sanitized_invalid_arguments` at
  `tests/test_cli_migrate.py:342`, parametrized over
  `INVALID_ARGUMENT_ARGV` at `tests/test_cli_migrate.py:331`, asserts exit 2,
  empty stderr, a closed error document for `--json`, no path or canary token
  in output, `"usage:" not in out`, no unexpected `"error:"` text after
  excluding the `ERROR (` prefix, unchanged manifest bytes, and only the
  manifest in the folder (no backup).
- `test_migrate_help_exits_zero_without_dispatch` at
  `tests/test_cli_migrate.py:582` pins normal help output containing
  `usage: runevidence migrate`, `--to VERSION`, `--dry-run` and `--json`.
- Authoring JSON error documents use
  `{"format": "runevidence-authoring-v1", "ok": false, "error": "...",
  "exit_code": 2}`. Batch JSON error documents use
  `{"format": "runevidence-author-batch-v1", "ok": false, "error": "...",
  "exit_code": 2}`. The text forms are `ERROR: MESSAGE` and
  `Nothing was written.` on the next line.
- `docs/authoring-files.md` documents that a batch refusal before replacement
  emits `{"format": "runevidence-author-batch-v1", "ok": false, "error": "...",
  "exit_code": 2}` and writes nothing. It also documents the early/no-write
  rules for authoring JSON files and for failed batch validation.
- `test_batch_value_mismatch_and_unsupported_locator_are_refused` at
  `tests/test_batch_authoring.py:195` asserts the existing phrase
  `"unsupported locator kind"` and unchanged manifest bytes.
- `test_batch_refuses_duplicate_ids_missing_refs_and_ownership_mismatch` at
  `tests/test_batch_authoring.py:211` exercises duplicate IDs, missing
  references, ownership conflicts, no-write and no-backup behavior.
- `test_batch_refuses_project_and_cross_section_id_clashes` at
  `tests/test_batch_authoring.py:508`, `test_batch_late_invalid_item_writes_nothing`
  at `tests/test_batch_authoring.py:175` and
  `test_batch_refuses_locator_on_artifact_without_digest_schema_0_3` at
  `tests/test_batch_authoring.py:545` cover additional duplicate-ID and
  missing-locator/digest cases.
- `test_duplicate_id_is_refused` at `tests/test_authoring.py:69`,
  `test_result_add_edit_remove` at `tests/test_authoring.py:33` and
  `test_a_malformed_file_is_refused_without_a_traceback` at
  `tests/test_authoring.py:85` cover single-entry authoring refusal and
  no-write behavior.
- `test_flagmark_experiment_delegates_equivalently` at
  `tests/test_flagmark_cli.py:220` pins byte-identical output and state between
  the legacy `runevidence` entry point and the `flagmark experiment` wrapper.
  Shared fixes must keep this equivalence without a separate FlagMark branch.
- `test_public_markdown_relative_links_and_anchors_resolve` at
  `tests/test_docs_contract.py:397` and
  `test_doc_citations_resolve_at_declared_base` at
  `tests/test_docs_contract.py:618` constrain documentation links, anchors and
  `token` at `path:line` citations.

## 3. Observed failures from Q03 and reproduction on the base

The Q03 record documents these failures on the published 0.2.0a2 package. Each
was reproduced on the base commit with Python 3.12 and Pydantic 2.14.3 using a
disposable fixture under `/tmp/opencode/q04-scratch`. The exact pydantic URL
suffix can vary across Pydantic releases; the leak shape does not.

### 3.1 Wrong positional migrate form (observed Q03 friction 2)

Command attempted in Q03: `flagmark experiment migrate . 0.3`.

Reproduced command: `python -m runevidence migrate . 0.3` (same shared text as
`flagmark experiment migrate . 0.3`). Exit 2, stderr empty:

```text
ERROR (INVALID_ARGUMENTS): the migrate command line is invalid. Nothing was written.
```

The correct form is `flagmark experiment migrate PATH --to VERSION` (for
example `flagmark experiment migrate . --to 0.3`). The refusal says only that
the line is invalid.

With `--json` the same refusal emits the closed document and no text message:

```json
{
  "format": "runevidence-migrate-error-v1",
  "ok": false,
  "exit_code": 2,
  "error": {
    "code": "INVALID_ARGUMENTS"
  }
}
```

### 3.2 Raw pydantic error for a structured locator on schema 0.1 (observed Q03 friction 5)

Fixture: schema 0.1 manifest with a run and a `.jsonl` artifact; result JSON:

```json
{
  "id": "loss",
  "run_id": "run-a",
  "name": "loss",
  "value": 1.0,
  "artifact_id": "hist",
  "locator": {"kind": "jsonl", "line": 1, "pointer": "/x"}
}
```

Command: `python -m runevidence result add . --file /tmp/opencode/q04-scratch/result.json`.
Exit 2:

```text
ERROR: the edited manifest is not valid: 1 validation error for Manifest
  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/value_error
Nothing was written.
```

With `--json` the same message is embedded in the single-line authoring error
document:

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "the edited manifest is not valid: 1 validation error for Manifest\n  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/value_error", "exit_code": 2}
```

Problems: the exception prints a manifest `input_value` fragment, a pydantic
type/version URL, and no actionable migration command. The shell command used
in Q03 was on a schema 0.1 manifest before running `migrate --to 0.3`.

### 3.3 Batch structured locator refusal (observed Q03 friction 3)

Batch with a structured locator at `results[2]`. Command:
`python -m runevidence author-batch . --file /tmp/opencode/q04-scratch/exp/batch.json`.
Exit 2:

```text
ERROR: results[2] uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null
Nothing was written.
```

With `--json`:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "results[2] uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null",
  "exit_code": 2
}
```

Problems: it names `results[2]` but not the field `results[2].locator`, and it
does not say how to author the structured locator with current commands.

### 3.4 Batch claim referencing a target not yet present (observed Q03 friction 4/5)

Batch with one claim whose `supports` target is not in the manifest or batch.
Command:
`python -m runevidence author-batch . --file /tmp/opencode/q04-scratch/exp/claims.json`.
Exit 2:

```text
ERROR: claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest
Nothing was written.
```

With `--json`:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest",
  "exit_code": 2
}
```

Problems: the identifiers are clear, but the refusal does not say that the
missing target can be added in the same batch or that the claim needs to be
retried after the target exists.

### 3.5 Current duplicate-ID and missing-locator baselines

These are not proposed for message changes, but are documented so the
regression tests pin them explicitly:

- Duplicate ID in a batch currently refuses with
  `duplicate ID 'run-a' in batch (results and results)`, exit 2, no write, no
  backup.
- A batch result with a locator and no `artifact_id` currently refuses with
  `result 'noloc' has a locator but no artifact_id`, exit 2, no write, no
  backup.
- A batch locator string whose pointer is missing from the artifact currently
  refuses with `result 'late-bad' locator '/metrics/missing' was not found ...`,
  exit 2, no write, no backup.
- A single-entry authoring result with an ID that already exists currently
  refuses with `ID 'run' is already used`, exit 2, no write.

## 4. Proposed narrow changes

Only the four messages below change. No parser grammar, schema model, refusal
code, exit code, success output, backup rule or JSON field name changes.

### 4.1 Migrate grammar text names the required form

Change `_MIGRATE_ERROR_TEXT["INVALID_ARGUMENTS"]` in
`src/runevidence/cli.py`. The JSON error document stays byte-identical.

Before text (single line, stdout, followed by newline):

```text
ERROR (INVALID_ARGUMENTS): the migrate command line is invalid. Nothing was written.
```

After text (single line, stdout, followed by newline):

```text
ERROR (INVALID_ARGUMENTS): the migrate command line is invalid. Use: migrate PATH --to VERSION (for example, migrate . --to 0.3). Nothing was written.
```

The hint is route-neutral so `flagmark experiment migrate` and legacy
`runevidence migrate` print the same shared line. It does not add `usage:` or a
second `error:` prefix, does not echo the submitted path or token, and keeps
the fixed `Nothing was written.` sentence. JSON stays:

```json
{
  "format": "runevidence-migrate-error-v1",
  "ok": false,
  "exit_code": 2,
  "error": {
    "code": "INVALID_ARGUMENTS"
  }
}
```

How a researcher fixes it: run `flagmark experiment migrate PATH --to 0.3`
(or the legacy `runevidence migrate PATH --to 0.3`) with the manifest folder or
file as `PATH`; add `--dry-run` to preview or `--json` for the closed document.
For the Q03 case: `flagmark experiment migrate . --to 0.3`.

### 4.2 Authoring manifest validation refuses with safe fixed text

Change `authoring._validate` and add a small private helper that chooses a
fixed message from the candidate manifest without interpolating the caught
exception. The helper reads only the declared schema version (validated against
the fixed known schema labels) and result locator kinds, and emits only fixed
strings plus an allowlisted schema label.

Proposed replacement behavior in `src/runevidence/authoring.py`:

```python
def _manifest_validation_message(raw: dict) -> str:
    version = raw.get("schema_version", "0.1")
    if not isinstance(version, str) or version not in _KNOWN_SCHEMA_VERSIONS:
        version = "0.1"
    results = raw.get("results", ())
    if not isinstance(results, list):
        results = ()
    for result in results:
        if not isinstance(result, dict):
            continue
        locator = result.get("locator")
        if not isinstance(locator, dict):
            continue
        kind = locator.get("kind")
        if kind == "jsonl" and version in ("0.1", "0.2"):
            return (
                "a jsonl locator object requires schema_version 0.3 or later; "
                f"this manifest declares schema {version}. "
                "Run 'flagmark experiment migrate PATH --to 0.3' and retry."
            )
        if kind == "csv-cell" and version in ("0.1", "0.2", "0.3"):
            return (
                "a csv-cell locator object requires schema_version 0.4 or later; "
                f"this manifest declares schema {version}. "
                "Run 'flagmark experiment migrate PATH --to 0.4' and retry."
            )
    return "the edited manifest is not valid"


def _validate(raw: dict) -> None:
    try:
        manifest = validate_manifest(raw)
    except Exception:
        raise AuthoringError(_manifest_validation_message(raw)) from None
    _check_link_types(manifest)
```

`_KNOWN_SCHEMA_VERSIONS` is the fixed tuple of schema labels already used by
the manifest dispatcher, `"0.1"` through `"0.11"`. The helper does not echo
manifest contents, result IDs, paths, exception strings, pydantic types or
pydantic URLs. The fallback fixed message is used for any other manifest
validation failure in this authoring path so raw pydantic text cannot leak
through the same catch block.

Before text, observed JSONL-on-0.1 case:

```text
ERROR: the edited manifest is not valid: 1 validation error for Manifest
  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/value_error
Nothing was written.
```

After text, JSONL-on-0.1 case:

```text
ERROR: a jsonl locator object requires schema_version 0.3 or later; this manifest declares schema 0.1. Run 'flagmark experiment migrate PATH --to 0.3' and retry.
Nothing was written.
```

After text, CSV-cell-on-0.3 case (same shape as the 0.1 case):

```text
ERROR: a csv-cell locator object requires schema_version 0.4 or later; this manifest declares schema 0.3. Run 'flagmark experiment migrate PATH --to 0.4' and retry.
Nothing was written.
```

Before JSON for the observed JSONL-on-0.1 case:

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "the edited manifest is not valid: 1 validation error for Manifest\n  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/value_error", "exit_code": 2}
```

After JSON for the observed JSONL-on-0.1 case (same keys, no new fields; the
`error` string carries the same safe message as the text prefix):

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "a jsonl locator object requires schema_version 0.3 or later; this manifest declares schema 0.1. Run 'flagmark experiment migrate PATH --to 0.3' and retry.", "exit_code": 2}
```

After JSON fallback example for another invalid manifest edit (no new fields):

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "the edited manifest is not valid", "exit_code": 2}
```

Eligibility matrix for structured locators through `result add`:

| Manifest schema | `jsonl` object locator | `csv-cell` object locator |
| --- | --- | --- |
| 0.1 or omitted | refused with fixed hint to `migrate --to 0.3` | refused with fixed hint to `migrate --to 0.4` |
| 0.2 | refused with fixed hint to `migrate --to 0.3` | refused with fixed hint to `migrate --to 0.4` |
| 0.3 | accepted | refused with fixed hint to `migrate --to 0.4` |
| 0.4 | accepted | accepted |
| 0.5 through 0.11 | accepted | accepted |

How a researcher fixes it: if the result uses a `jsonl` object on schema 0.1
or 0.2, run `flagmark experiment migrate PATH --to 0.3` (or a later supported
version) and retry the same `flagmark experiment result add PATH --file
RESULT.json` command. If it uses a `csv-cell` object on schema 0.3 or earlier,
run `flagmark experiment migrate PATH --to 0.4` (or later) and retry. For the
Q03 case, `flagmark experiment migrate . --to 0.3` was followed by individual
`result add` commands. Alternatively keep the manifest at its current schema
and use a JSON Pointer string locator into a `.json` artifact, or summary-only
metadata, as appropriate.

### 4.3 Batch structured locator refusal names the field and safe remediation

Change the message in `batch_authoring._normalise_result` at line 305. Keep the
existing phrase `uses an unsupported locator kind` and the existing `where`
index.

Before text:

```text
ERROR: results[2] uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null
Nothing was written.
```

After text:

```text
ERROR: results[2].locator uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null. Use a JSON-pointer string locator, or add this result separately with 'flagmark experiment result add' after migrating to the schema version that supports the locator kind (0.3 for jsonl, 0.4 for csv-cell).
Nothing was written.
```

Before JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "results[2] uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null",
  "exit_code": 2
}
```

After JSON (same keys and fields; the `error` string carries the same safe
message):

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "results[2].locator uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null. Use a JSON-pointer string locator, or add this result separately with 'flagmark experiment result add' after migrating to the schema version that supports the locator kind (0.3 for jsonl, 0.4 for csv-cell).",
  "exit_code": 2
}
```

The new context is limited to the fixed field name `.locator` and the existing
bounded batch list index. No submitted locator value, path, ID or section
content is added. The index comes from `enumerate` over a batch list already
capped by `MAX_BATCH_ENTRIES` (10,000).

How a researcher fixes it: for a batch that stays JSON-only, replace the
object with a JSON Pointer string such as `"/metrics/accuracy"` and include
`artifact_id` naming the `.json` artifact, or set `locator` to `null`. To keep
the structured object, migrate first (`flagmark experiment migrate PATH --to
0.3` for `jsonl`, or `--to 0.4` for `csv-cell`), extract that result into a
single result JSON file, run `flagmark experiment result add PATH --file
RESULT.json` for each structured result, then rerun the batch for the remaining
runs, artifacts, claims and relationships. Structure locator support in batch
authoring remains Q14 to Q16 work and is not added by this RFC.

### 4.4 Batch missing claim reference names safe remediation

Change the error raised in `_plan_batch` at line 883 for both `supports` and
`contradicts`. Keep the existing identifiers and the existing wording up to
`which is not in the manifest`, then add one fixed sentence.

Before text:

```text
ERROR: claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest
Nothing was written.
```

After text:

```text
ERROR: claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.
Nothing was written.
```

Before JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest",
  "exit_code": 2
}
```

After JSON (same keys and fields; the `error` string carries the same safe
message):

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.",
  "exit_code": 2
}
```

The appended text is fixed, bounded and contains no path or new user-controlled
content. It reuses the existing claim ID and target ID rendering that Q03
called clear.

How a researcher fixes it: add the missing run, artifact, result or claim
entry to the same batch file so the target exists in the final manifest, or add
and apply the missing entry first and then rerun the claims batch. For the Q03
case, add both JSONL results individually with `flagmark experiment result add`
before running the claims batch, or include all six results and two claims in
one batch once structured locators are supported by Q14 to Q16. See also the
remediation commands in section 4.2 for migrating a schema 0.1 manifest before
adding JSONL locators.

### 4.5 Shared contracts for all four changes

- Exit status remains 2 for every refusal and failure described here.
- No manifest bytes change on refusal; no backup generation and no temporary
  staging file appears. Existing success, dry-run, no-op, lock and stale-check
  rules are untouched.
- Existing JSON field names and document shapes stay the same. No new keys are
  added. Migrate error JSON remains the closed code-only document. For
  authoring and batch errors, the existing `error` string carries the safe
  human message, exactly matching the text message after stripping the
  `ERROR: ` prefix and the `Nothing was written.` line.
- No proposed message includes a manifest path, input file path, absolute or
  private path, traceback, raw manifest `input_value`, pydantic URL or version,
  OS error text or submitted CLI token.
- The only dynamic values in new messages are an allowlisted schema label
  (`0.1` through `0.11`) and an existing bounded batch result index. Existing
  identifier rendering in the claim reference message is unchanged.
- Both `flagmark experiment ...` and legacy `runevidence ...` routes execute
  the same core functions, so text and JSON outputs stay byte-identical across
  the wrapper and legacy entry points.

## 5. Verification and acceptance plan

Implementation is not authorized until this RFC receives unanimous ACCEPT from
the eligible panel and a separate implementation PR is opened.

### 5.1 Failing-before and passing-after tests

Each test below must fail on base `33625ebcf7c6cc7498f8a610e7307869eebd8574`
and pass after implementation.

1. `tests/test_cli_migrate.py`:
   - New `test_migrate_grammar_text_names_to_form_and_stays_sanitized`:
     invoke `migrate` with the wrong positional form such as
     `["migrate", str(folder), "0.3"]` and with a canary option token; assert
     exact new fixed text line, exit 2, empty stderr, no `"usage:"`, no
     unexpected `"error:"`, no folder/path/token/canary text, unchanged manifest
     bytes, no backup and no temp files.
   - Extend or add a JSON assertion: closed `runevidence-migrate-error-v1`
     document is byte-identical to the pre-change closed document with keys
     `format`, `ok`, `exit_code`, `error` and `error == {"code":
     "INVALID_ARGUMENTS"}`.
   - Add a wrapper parity test (here or in `tests/test_flagmark_cli.py`) that
     compares `runevidence.cli.main` and `flagmark_cli.main(["experiment", ...])`
     output bytes, exit code and folder tree state for the grammar refusal and
     a successful migration.
2. `tests/test_authoring.py`:
   - New `test_result_add_object_locator_schema_hint_is_sanitized`: for schema
     0.1 and 0.2 manifests with a `jsonl` locator object, assert exit 2, exact
     fixed text message, no manifest `input_value`, no result metadata canary,
     no folder path, no `pydantic.dev`, no `Traceback`, unchanged manifest bytes
     and no backup file.
   - Same parametrization for `csv-cell` object locators on schema 0.1, 0.2 and
     0.3, asserting the fixed `migrate PATH --to 0.4` hint.
   - New `test_result_add_accepts_eligible_structured_locators`: schema 0.3
     accepts a `jsonl` object and schema 0.4 accepts both `jsonl` and `csv-cell`
     objects, exit 0, and the written manifest retains the expected locator.
   - New `test_authoring_invalid_manifest_fallback_is_sanitized`: force an
     invalid manifest edit (for example an unknown result key containing a
     canary value) and assert the fixed fallback message, exit 2, no canary,
     no pydantic text and unchanged manifest bytes.
   - New text/JSON parity helper on each refusal: text equals
     `f"ERROR: {document['error']}\nNothing was written.\n"` and JSON keys are
     exactly `format`, `ok`, `error`, `exit_code`.
3. `tests/test_batch_authoring.py`:
   - New `test_batch_structured_locator_refusal_names_locator_and_remediation`:
     a batch whose `results[2]` has an object locator returns exit 2, exact new
     text, `results[2].locator`, the `result add` remediation, `0.3 for jsonl`
     and `0.4 for csv-cell` context, unchanged manifest bytes, no backup, no
     canary/path in output, and JSON `error` equal to the text message.
   - New `test_batch_missing_claim_reference_adds_remediation`: parametrize
     `supports` and `contradicts`; assert exact new message containing existing
     claim ID, field name and missing target, appended remediation sentence,
     exit 2, no write and no backup, JSON/text parity and no path canary.
   - New regression coverage for duplicate IDs and missing locator cases:
     batch duplicate ID across entries and across sections still refuses with
     exit 2, `duplicate ID` text, no write and no backup; a result with a
     locator and no `artifact_id` still refuses with `has a locator but no
     artifact_id`, no write and no backup; a missing pointer value still refuses
     with `locator ... was not found`, no write and no backup. Existing tests
     `test_batch_refuses_duplicate_ids_missing_refs_and_ownership_mismatch`,
     `test_batch_refuses_project_and_cross_section_id_clashes`,
     `test_batch_late_invalid_item_writes_nothing` and
     `test_batch_refuses_locator_on_artifact_without_digest_schema_0_3` must
     also remain green.
4. Cross-entry parity and non-mutation helper: invoke every changed refusal
   through both `runevidence.cli.main` and
   `flagmark_cli.main(["experiment", ...])`, assert equal exit code, stdout,
   stderr and identical manifest/backup/temp file state. Keep
   `tests/test_flagmark_cli.py` equivalence tests green.

### 5.2 Exact command list

For the implementation PR (run with the repository virtual environment; if its
editable install points at another checkout, set `PYTHONPATH=src` from the
worktree root):

```bash
/home/user/projects/rungraph/.venv/bin/python -m pytest \
  tests/test_cli_migrate.py \
  tests/test_authoring.py \
  tests/test_batch_authoring.py \
  tests/test_flagmark_cli.py \
  tests/test_migrate_core.py \
  tests/test_migrate_0_3.py \
  tests/test_migrate_0_4.py \
  tests/test_migrate_0_5.py \
  tests/test_cli_writer_admission.py \
  tests/test_docs_contract.py
```

Also run focused named tests if needed while developing:

```bash
/home/user/projects/rungraph/.venv/bin/python -m pytest \
  tests/test_cli_migrate.py::test_grammar_failures_are_sanitized_invalid_arguments \
  tests/test_cli_migrate.py::test_migrate_help_exits_zero_without_dispatch \
  tests/test_authoring.py::test_result_add_edit_remove \
  tests/test_authoring.py::test_duplicate_id_is_refused \
  tests/test_batch_authoring.py::test_batch_value_mismatch_and_unsupported_locator_are_refused \
  tests/test_batch_authoring.py::test_batch_refuses_duplicate_ids_missing_refs_and_ownership_mismatch \
  tests/test_flagmark_cli.py::test_flagmark_experiment_delegates_equivalently
```

Public text and docs checks for changed files:

```bash
python scripts/check_public_text.py docs/authoring-error-context-rfc.md docs/authoring-files.md docs/cli-reference.md
/home/user/projects/rungraph/.venv/bin/python -m pytest tests/test_docs_contract.py tests/test_public_text.py
```

Manual transcript check in a disposable fixture under `/tmp/opencode`:

```bash
python -m runevidence migrate . 0.3
python -m runevidence migrate . 0.3 --json
python -m runevidence result add . --file result.json
python -m runevidence result add . --file result.json --json
python -m runevidence author-batch . --file batch.json
python -m runevidence author-batch . --file batch.json --json
python -m runevidence author-batch . --file claims.json
python -m runevidence author-batch . --file claims.json --json
```

Verify the manifest bytes and folder listing before and after every refusal:
only the manifest exists, no `.bak` generation and no temp file appears, and
exit status is 2.

### 5.3 Documentation and compatibility checks

- No schema version, JSON Schema file, CLI option, refusal code or envelope
  field changes. `tests/test_docs_contract.py` schema, migrate-target and flag
  checks must remain green.
- In the implementation PR, update `docs/authoring-files.md` with a short note
  next to the result locator schema rules that a structured locator object
  requires the matching schema version and that older manifests name the
  `migrate --to` command in the refusal. Update the batch refusal examples only
  if the exact error text is quoted there (it is not quoted today). Optionally
  mention the `migrate PATH --to VERSION` grammar reminder in
  `docs/cli-reference.md` if the new text is documented there. Do not modify
  frozen historical RFCs such as `docs/comparability-stage3d-authoring-rfc.md`.
- No em dash is allowed in changed files. No authorship attribution,
  co-author trailer, or tool/model naming may be added to documentation or
  commit metadata. `scripts/check_public_text.py` and its tests cover the
  objective text rules.

### 5.4 Security classification and panel eligibility

- Classification: design gate and security-adjacent because it changes error
  redaction, prevents raw manifest `input_value` and pydantic URLs from
  reaching stdout/JSON, and touches refusal text on an untrusted-input
  authoring boundary.
- Eligible review panel: Opus, Sol and DeepSeek only, with unanimous ACCEPT
  required. All four ordinary seats are not eligible for this unit.
- Neon and Gemini are excluded for this unit because they are Gemini-based
  reviewers and this security-adjacent work must not be sent to them. Do not
  use a Google-hosted fallback for the Opus seat. If a required eligible seat is
  unavailable (for example a rate-limit error), record that seat as unavailable
  rather than substituting Neon or Gemini or treating silence as ACCEPT.
- Design acceptance does not authorize implementation. A separate implementation
  PR must pass focused tests and live required checks after this RFC is
  accepted.

## 6. Out of scope

- Rewriting argparse grammar, adding a migrate subparser alias, changing
  `--to` validation, or changing any success message or path display.
- Adding structured locator support (`jsonl`, `csv-cell`, TensorBoard) to
  `author-batch`; that remains Q14 to Q16 under separate design gates.
- Changing duplicate-ID messages, ownership mismatch messages, artifact path
  refusal messages, pointer-not-found messages, missing `artifact_id` messages
  or any other batch refusal not listed in section 4.
- Broad redaction sweep of unrelated CLI errors, for example existing
  `read_json_file` / `read_batch_file` file-read diagnostic paths or artifact
  path text in batch authoring, and the existing `capture.py` validation wrapper.
  These are not part of the Q03 observed cases and may need a separate
  security follow-up if the panel wants them covered.
- Changing `flagmark_cli.py` dispatch, legacy `runevidence` routes,
  `rungraph` workspace authoring, workspace JSON formats, SQLite behavior or
  schema files.
- Changing `docs/authoring-files.md` or `docs/cli-reference.md` in this
  design-only RFC PR. Documentation updates are scoped to the implementation
  PR.

## 7. Decisions requested from the panel

1. Accept the four exact messages and JSON payloads in section 4, including
   keeping the migrate JSON envelope closed and allowing authoring/batch JSON
   `error` strings to carry the same safe human message.
2. Accept that `authoring._validate` uses a fixed generic fallback
   (`the edited manifest is not valid`) for any other manifest validation
   failure in that path, rather than trying to retain selected pydantic fields.
3. Confirm the scope boundary that unrelated existing diagnostics (including
   `capture.py` and path text in unrelated batch/read refusals) stay out of
   Q04 and are left for a separate security follow-up if desired.
