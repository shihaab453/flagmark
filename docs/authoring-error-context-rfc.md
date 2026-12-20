# Authoring error context RFC (Q04)

Status: accepted design gate, amended after review round 1. Implementation in
progress on the Q04 implementation branch. Design acceptance is not
implementation acceptance.

Amendment history: the first revision added the four Q03 observed cases. Review
round 1 asked for two additional batch validation leak paths to be covered,
bounded ID rendering in the claim reference refusal, a full schema allowlist
built from the existing constants, route-neutral wording, the validation
fallback diagnostics trade-off, and a wider test plan. This amended revision
folds those changes in. The implementation revision folds the design-gate
limitations: it records the remaining out-of-scope ID echoes, corrects the
size-bound wording, labels regression guards in the test plan, and states the
locator-hint precedence rule.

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

Review round 1 also reproduced three related refusal problems on the same base:
two batch validation catch sites interpolate a raw pydantic exception (an
invalid result value and an invalid batch artifact ID), and the claim reference
refusal repeats user-supplied claim and target IDs without a length or pattern
bound.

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
  Other fixed schema-shape messages raised there include
  `conditions requires schema_version 0.2`, `dataset_id requires schema_version
  0.2` and `metric_definition requires schema_version 0.2`.
  `Manifest04` and later subclasses carry the 0.4 and later locator unions.
- `src/runevidence/models.py`: the schema labels exist only as individual
  constants: `SCHEMA_VERSION` at line 40 (`"0.1"`), and `SCHEMA_VERSION_0_2`
  through `SCHEMA_VERSION_0_11` at lines 43 to 69. `SCHEMA_VERSIONS` at line 70
  lists only `SCHEMA_VERSION`, `SCHEMA_VERSION_0_2` and `SCHEMA_VERSION_0_3`.
  There is no `_KNOWN_SCHEMA_VERSIONS` tuple at this base, so the helper in
  section 4.2 must build its full allowlist from these constants.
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
  manifest` at line 883, without a remediation sentence. Neither `ident` nor
  `target` has been checked against `ID_PATTERN` or a length cap at this point;
  `_text` and `_string_list` only require non-empty strings. A 5,000-character
  claim ID or target is interpolated in full, and path-like or invalid IDs are
  shown verbatim with `repr`.
- `_plan_batch` artifact construction at line 683 wraps the `Artifact(...)`
  call in `try` and catches any `Exception` at line 692. Its refusal at line 693
  is `f"artifact {ident!r} is invalid: {exc}"`. Batch normalisation checks that
  `id` is a non-empty string in `_text`, but does not check `ID_PATTERN` before
  constructing `Artifact`. An invalid ID such as `_CANARY_ART_9z` therefore
  raises a pydantic `ValidationError` whose string contains the ID as
  `input_value` and a pydantic.dev URL.
- `src/runevidence/batch_authoring.py`: the final manifest validation in
  `_plan_batch` at lines 892 to 898 calls `validate_manifest(working)` and
  `authoring._check_link_types(manifest)`. An `AuthoringError` is re-raised
  with its existing message at line 896, but any other `Exception` is caught at
  line 897 and re-raised at line 898 as
  `f"the batch would produce an invalid manifest: {exc}"`. A pydantic
  `ValidationError` from `validate_manifest` therefore leaks `input_value`
  fragments and pydantic.dev URLs. For example, a schema 0.1 batch result with
  `value: {"CANARY_SECRET_9f": [1, 2, 3]}` fails the scalar union with four
  branch errors.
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
  no-write behavior. No existing authoring or batch test pins the raw
  `{exc}` text from the validation catch sites or the unbounded rendering of
  claim reference IDs; they pin exit 2, no-write/no-backup, and the specific
  refusal phrases that this RFC preserves.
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

The Q03 record documents four failures on the published 0.2.0a2 package, and
review round 1 reproduced three additional refusal problems. Each was
reproduced on the base commit with Python 3.12 and Pydantic 2.14.3 using a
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

### 3.6 Batch result value pydantic leak (review round 1)

Fixture: schema 0.1 manifest with a run; batch JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "results": [
    {
      "id": "bad",
      "run_id": "run-a",
      "name": "bad",
      "value": {"CANARY_SECRET_9f": [1, 2, 3]}
    }
  ]
}
```

Command: `python -m runevidence author-batch . --file batch.json`. Exit 2:

```text
ERROR: the batch would produce an invalid manifest: 4 validation errors for Manifest
results.0.value.bool
  Input should be a valid boolean [type=bool_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/bool_type
results.0.value.int
  Input should be a valid integer [type=int_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/int_type
results.0.value.float
  Input should be a valid number [type=float_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/float_type
results.0.value.str
  Input should be a valid string [type=string_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/string_type
Nothing was written.
```

With `--json` the same message is in the `error` field:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "the batch would produce an invalid manifest: 4 validation errors for Manifest\nresults.0.value.bool\n  Input should be a valid boolean [type=bool_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/bool_type\nresults.0.value.int\n  Input should be a valid integer [type=int_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/int_type\nresults.0.value.float\n  Input should be a valid number [type=float_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/float_type\nresults.0.value.str\n  Input should be a valid string [type=string_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/string_type",
  "exit_code": 2
}
```

Problems: the submitted canary appears four times as `input_value`, along with
four pydantic.dev URLs; exit 2, no write and no backup still hold.

### 3.7 Batch artifact ID pydantic leak (review round 1)

Fixture: schema 0.1 manifest; a new readable artifact file `docs/other.json`;
batch JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [{"id": "_CANARY_ART_9z", "path": "docs/other.json"}]
}
```

Command: `python -m runevidence author-batch . --file batch.json`. Exit 2:

```text
ERROR: artifact '_CANARY_ART_9z' is invalid: 1 validation error for Artifact
id
  String should match pattern '^[A-Za-z0-9][A-Za-z0-9._:/-]*$' [type=string_pattern_mismatch, input_value='_CANARY_ART_9z', input_type=str]
    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch
Nothing was written.
```

With `--json` the same message is in the `error` field:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "artifact '_CANARY_ART_9z' is invalid: 1 validation error for Artifact\nid\n  String should match pattern '^[A-Za-z0-9][A-Za-z0-9._:/-]*$' [type=string_pattern_mismatch, input_value='_CANARY_ART_9z', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch",
  "exit_code": 2
}
```

Problems: the rejected ID is echoed as `input_value` and a pydantic.dev URL is
printed. The batch refusal text does not disclose the entered ID without
also repeating the validation error. Exit 2, no write and no backup hold.

### 3.8 Unbounded claim reference ID rendering (review round 1)

A batch evidence entry with `id: "claim-job1-final-val-rmse"` and a
`supports` target of 5,000 `a` characters currently emits a 5,110-byte text
refusal (review round 1 observed 5,087 bytes with a shorter claim id). The
target is repeated in full. A 5,000-character claim ID similarly produces a
5,091-byte refusal with the ID repeated. The ID pattern is not checked before
the message at line 883.

Path-like or invalid IDs are also echoed verbatim, for example a claim with
`id: "/etc/Q04-CANARY"` and `supports: ["../Q04-CANARY"]`:

```text
ERROR: claim '/etc/Q04-CANARY' supports names '../Q04-CANARY', which is not in the manifest
Nothing was written.
```

With `--json` the same `error` string is emitted. The IDs are user-supplied
values, not verified identifiers at this point, so the refusal can be made
arbitrarily long and can repeat path-like strings.

## 4. Proposed narrow changes

The messages below change. No parser grammar, schema model, refusal code, exit
code, success output, backup rule or JSON field name changes.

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

Change `authoring._validate` and add small private helpers that choose a fixed
message from the candidate manifest and the fixed schema constants without
interpolating the caught exception. The helper reads only the declared schema
version (validated against the full fixed allowlist of known schema labels) and
result locator kinds, and emits only fixed strings plus an allowlisted schema
label.

The base has no `_KNOWN_SCHEMA_VERSIONS` tuple; define one in
`src/runevidence/authoring.py` from the existing constant values:

```python
from .models import (
    SCHEMA_VERSION,
    SCHEMA_VERSION_0_2,
    SCHEMA_VERSION_0_3,
    SCHEMA_VERSION_0_4,
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
)

_KNOWN_SCHEMA_VERSIONS = (
    SCHEMA_VERSION,
    SCHEMA_VERSION_0_2,
    SCHEMA_VERSION_0_3,
    SCHEMA_VERSION_0_4,
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
)

_GENERIC_INVALID_MANIFEST = "the edited manifest is not valid"


def _manifest_validation_hint(raw: object) -> str | None:
    if not isinstance(raw, dict):
        return None
    if "schema_version" in raw:
        version = raw["schema_version"]
        if not isinstance(version, str) or version not in _KNOWN_SCHEMA_VERSIONS:
            return None
    else:
        version = SCHEMA_VERSION
    results = raw.get("results", ())
    if not isinstance(results, list):
        return None
    for result in results:
        if not isinstance(result, dict):
            continue
        locator = result.get("locator")
        if not isinstance(locator, dict):
            continue
        kind = locator.get("kind")
        if kind == "jsonl" and version in (SCHEMA_VERSION, SCHEMA_VERSION_0_2):
            return (
                "a jsonl locator object requires schema_version 0.3 or later; "
                f"this manifest declares schema {version}. "
                "Run 'migrate PATH --to 0.3' and retry."
            )
        if kind == "csv-cell" and version in (
            SCHEMA_VERSION, SCHEMA_VERSION_0_2, SCHEMA_VERSION_0_3
        ):
            return (
                "a csv-cell locator object requires schema_version 0.4 or later; "
                f"this manifest declares schema {version}. "
                "Run 'migrate PATH --to 0.4' and retry."
            )
    return None


def _validate(raw: dict) -> None:
    try:
        manifest = validate_manifest(raw)
    except Exception:
        hint = _manifest_validation_hint(raw)
        raise AuthoringError(hint or _GENERIC_INVALID_MANIFEST) from None
    _check_link_types(manifest)
```

Schema version details:

- Omitted `schema_version` means schema 0.1, so it is treated as
  `SCHEMA_VERSION` and receives the matching structured locator hint.
- Unknown or non-string `schema_version` labels (for example `"1.0"`, `"0.9x"`,
  `null` or a number) return `None` and get the generic fallback
  `the edited manifest is not valid`. They are never reported as schema 0.1,
  which would misstate the manifest's declared version.
- The allowlist is built from the individual `SCHEMA_VERSION_*` constants in
  `src/runevidence/models.py` (`0.1` through `0.11`). `SCHEMA_VERSIONS` in that
  module covers only `0.1` to `0.3` and is not sufficient on its own.
- The helper only recognizes the `jsonl` object on 0.1 or 0.2 and the
  `csv-cell` object on 0.1, 0.2 or 0.3. Any other structured locator kind,
  including TensorBoard scalar, string, histogram, image, audio, tensor and
  TF2 kinds from schemas 0.5 through 0.11, returns `None` and gets the generic
  fallback message.

The helper does not echo manifest contents, result IDs, paths, exception
strings, pydantic types or pydantic URLs. The fallback fixed message is used
for any other manifest validation failure in this authoring path so raw
pydantic text cannot leak through the same catch block.

The locator hint takes precedence whenever a recognized structured locator
shape is present, even if another field is also invalid; after migrating, the
remaining field error receives the generic fallback message.

Before text, observed JSONL-on-0.1 case:

```text
ERROR: the edited manifest is not valid: 1 validation error for Manifest
  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/value_error
Nothing was written.
```

After text, JSONL-on-0.1 case:

```text
ERROR: a jsonl locator object requires schema_version 0.3 or later; this manifest declares schema 0.1. Run 'migrate PATH --to 0.3' and retry.
Nothing was written.
```

After text, CSV-cell-on-0.3 case (same shape as the 0.1 case):

```text
ERROR: a csv-cell locator object requires schema_version 0.4 or later; this manifest declares schema 0.3. Run 'migrate PATH --to 0.4' and retry.
Nothing was written.
```

Before JSON for the observed JSONL-on-0.1 case:

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "the edited manifest is not valid: 1 validation error for Manifest\n  Value error, object locators require schema_version 0.3 [type=value_error, input_value={'schema_version': '0.1',...: 1, 'pointer': '/x'}}]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/value_error", "exit_code": 2}
```

After JSON for the observed JSONL-on-0.1 case (same keys, no new fields; the
`error` string carries the same safe message as the text prefix):

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "a jsonl locator object requires schema_version 0.3 or later; this manifest declares schema 0.1. Run 'migrate PATH --to 0.3' and retry.", "exit_code": 2}
```

After JSON fallback example for another invalid manifest edit (no new fields):

```json
{"format": "runevidence-authoring-v1", "ok": false, "error": "the edited manifest is not valid", "exit_code": 2}
```

Eligibility matrix for structured locators through `result add`:

| Manifest schema | `jsonl` object locator | `csv-cell` object locator | Other structured locator objects on failure |
| --- | --- | --- | --- |
| 0.1 or omitted | refused with fixed hint to `migrate --to 0.3` | refused with fixed hint to `migrate --to 0.4` | generic fallback message, no locator-specific hint |
| 0.2 | refused with fixed hint to `migrate --to 0.3` | refused with fixed hint to `migrate --to 0.4` | generic fallback message, no locator-specific hint |
| 0.3 | accepted | refused with fixed hint to `migrate --to 0.4` | generic fallback message, no locator-specific hint |
| 0.4 | accepted | accepted | generic fallback message, no locator-specific hint |
| 0.5 through 0.11 | accepted | accepted | generic fallback message, no locator-specific hint |

The "other structured locator objects" column covers TensorBoard and TF2
kinds (for example `tensorboard`, `tensorboard-string`,
`tensorboard-histogram`, `tensorboard-image`, `tensorboard-audio`,
`tensorboard-tensor`, `tensorboard-tf2-image`, `tensorboard-tf2-audio` and
`tensorboard-tf2-histogram`) and any other unrecognized locator object. When
validation fails for one of those objects, the factor in section 4.2 emits no
hint and the researcher receives only `the edited manifest is not valid`.
When a schema accepts the kind, validation succeeds as before.

Diagnostics trade-off: the fixed generic fallback also hides useful field
diagnostics for other authoring validation failures. For example, adding a
`metric_definition` that is missing `definition_id`, adding
`metric_definition` or `conditions` to a schema 0.1 manifest (the existing
message is `conditions requires schema_version 0.2`), or another schema field
error now returns only `the edited manifest is not valid`. This narrow unit
accepts that loss of detail because the previous diagnostic text was the raw
pydantic string that leaked `input_value` fragments and URLs, and because a
safe field diagnostic needs its own allowlisted shape (known schema field path
plus a fixed message only, never `input_value`, user-controlled keys or URLs),
its own threat review, and its own tests. A future follow-up can add that
narrow safe diagnostic shape if the panel wants field-level detail. No existing
test asserts the old raw validation detail in this path; existing refusal tests
pin exit 2, no write and no backup, which this change preserves.

How a researcher fixes it: if the result uses a `jsonl` object on schema 0.1
or 0.2, run `flagmark experiment migrate PATH --to 0.3` (or the legacy
`runevidence migrate PATH --to 0.3`, or a later supported version) and retry
the same `flagmark experiment result add PATH --file RESULT.json` command. If
it uses a `csv-cell` object on schema 0.3 or earlier, run
`flagmark experiment migrate PATH --to 0.4` (or the legacy
`runevidence migrate PATH --to 0.4`, or later) and retry. For the Q03 case,
`flagmark experiment migrate . --to 0.3` was followed by individual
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
ERROR: results[2].locator uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null. Use a JSON-pointer string locator, or add this result separately with 'result add' after migrating to the schema version that supports the locator kind (0.3 for jsonl, 0.4 for csv-cell).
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
  "error": "results[2].locator uses an unsupported locator kind; batch authoring accepts only a JSON-pointer string locator or null. Use a JSON-pointer string locator, or add this result separately with 'result add' after migrating to the schema version that supports the locator kind (0.3 for jsonl, 0.4 for csv-cell).",
  "exit_code": 2
}
```

The new context is limited to the fixed field name `.locator`, the existing
bounded batch list index, and route-neutral `result add` wording. No submitted
locator value, path, ID or section content is added. The index comes from
`enumerate` over a batch list already capped by `MAX_BATCH_ENTRIES` (10,000).

How a researcher fixes it: for a batch that stays JSON-only, replace the
object with a JSON Pointer string such as `"/metrics/accuracy"` and include
`artifact_id` naming the `.json` artifact, or set `locator` to `null`. To keep
the structured object, migrate first (`flagmark experiment migrate PATH --to
0.3` for `jsonl`, or `--to 0.4` for `csv-cell`; legacy forms are `runevidence
migrate PATH --to 0.3` and `runevidence migrate PATH --to 0.4`), extract that
result into a single result JSON file, run
`flagmark experiment result add PATH --file RESULT.json` (or legacy
`runevidence result add PATH --file RESULT.json`) for each structured result,
then rerun the batch for the remaining runs, artifacts, claims and
relationships. Structure locator support in batch authoring remains Q14 to Q16
work and is not added by this RFC.

### 4.4 Batch missing claim reference adds remediation and bounded IDs

Change the error raised in `_plan_batch` at line 883 for both `supports` and
`contradicts`. Keep the existing wording up to `which is not in the manifest`,
add the remediation sentence, and render both the claim ID and the target ID
through a bounded safe ID helper.

Add these private constants and helper in `src/runevidence/batch_authoring.py`
(importing `re` and `ID_PATTERN` from `.models`):

```python
_SAFE_ID_MAX_LENGTH = 64
_REDACTED_ID = "'<redacted-id>'"


def _safe_id(value: object) -> str:
    if (
        isinstance(value, str)
        and len(value) <= _SAFE_ID_MAX_LENGTH
        and re.fullmatch(ID_PATTERN, value) is not None
        and "/" not in value
    ):
        return repr(value)
    return _REDACTED_ID
```

The message becomes:

```python
f"claim {_safe_id(ident)} {key} names {_safe_id(target)}, "
"which is not in the manifest. Add the missing target in this batch or "
"add it first, then rerun the batch."
```

The safe rule echoes an ID only when it is a string of at most 64 characters
that matches the existing `ID_PATTERN` and contains no `/`. Otherwise both
positions use the fixed placeholder `'<redacted-id>'`. The extra no-`/` guard
is deliberate because `ID_PATTERN` allows `/`, `:` and `.`, so a path-like
string such as `a/b/Q04-CANARY` would otherwise match the pattern and be
repeated. This is presentation only: it does not change ID validation, stored
IDs, ordering or refusal conditions. A valid manifest ID containing `/` is
accepted as before, but this one message displays the placeholder for it. The
maximum text refusal with two 64-character safe IDs is 290 bytes for
`supports` and 293 bytes for `contradicts`; the placeholder form is 188 bytes,
so the refusal stays well under 512 bytes.

Before text (valid IDs, unchanged rendering plus the new fixed remediation):

```text
ERROR: claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest
Nothing was written.
```

Before text (a 5,000-character `supports` target) is the existing template with
the entire literal repeated: `ERROR: claim 'claim-job1-final-val-rmse' supports
names '` followed by 5,000 `a` characters and `', which is not in the
manifest`, then the `Nothing was written.` line (5,110 bytes). The path-like
before form is shown in section 3.8.

After text (valid IDs):

```text
ERROR: claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.
Nothing was written.
```

Before JSON (valid IDs):

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest",
  "exit_code": 2
}
```

After JSON (valid IDs; same keys and fields; the `error` string carries the
same safe message):

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim 'claim-job1-final-val-rmse' supports names 'job1-final-val-rmse', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.",
  "exit_code": 2
}
```

After text for unsafe, path-like or over-long IDs (claim ID and target both
unshown here):

```text
ERROR: claim '<redacted-id>' supports names '<redacted-id>', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.
Nothing was written.
```

After JSON for the same case (the document is printed with `indent=2`; the
`error` string is identical to the text message after stripping the
`ERROR: ` prefix and the `Nothing was written.` line):

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "claim '<redacted-id>' supports names '<redacted-id>', which is not in the manifest. Add the missing target in this batch or add it first, then rerun the batch.",
  "exit_code": 2
}
```

The appended text is fixed, bounded and contains no path or new user-controlled
content. The only user-controlled content that can remain is an ID that passed
the safe rule; long IDs, whitespace or control characters, leading `/` or `.`,
interior `/`, and all other non-matching values become `'<redacted-id>'`. For
the review repro with a 5,000-character `supports` target, the after line is
the placeholder form above; the 5,000 characters do not appear, and the text
is 188 bytes (290 bytes for `supports` and 293 bytes for `contradicts` when
both IDs are safe 64-character IDs, well under 512 bytes).

How a researcher fixes it: add the missing run, artifact, result or claim
entry to the same batch file so the target exists in the final manifest, or add
and apply the missing entry first and then rerun the claims batch. For the Q03
case, add both JSONL results individually with `flagmark experiment result add`
(or legacy `runevidence result add`) before running the claims batch, or
include all six results and two claims in one batch once structured locators
are supported by Q14 to Q16. See also the remediation commands in section 4.2
for migrating a schema 0.1 manifest before adding JSONL locators.

### 4.5 Batch artifact validation refuses with safe fixed text

Change the artifact construction catch at `src/runevidence/batch_authoring.py`
lines 692 to 693. Replace exception interpolation with a pure helper that
checks only whether the candidate artifact ID is a string matching the fixed
`ID_PATTERN`, and returns a fixed message. No exception text, invalid ID,
`input_value` or URL is interpolated.

Add a private helper in `src/runevidence/batch_authoring.py`:

```python
def _batch_artifact_validation_message(ident: object) -> str:
    if not isinstance(ident, str) or re.fullmatch(ID_PATTERN, ident) is None:
        return (
            "the batch artifact is invalid: the artifact ID must match "
            f"{ID_PATTERN!r}"
        )
    return "the batch artifact is invalid"
```

Use it in the catch:

```python
except Exception:
    raise BatchAuthoringError(
        _batch_artifact_validation_message(ident)
    ) from None
```

The catch and refusal conditions are unchanged: the `Artifact` model still
performs the same validation, exit remains 2, nothing is written and no backup
is created. Existing earlier batch artifact refusals (path, missing file,
ownership, duplicates and the other messages in section 2.3) are unchanged.

Before text (invalid artifact ID repro):

```text
ERROR: artifact '_CANARY_ART_9z' is invalid: 1 validation error for Artifact
id
  String should match pattern '^[A-Za-z0-9][A-Za-z0-9._:/-]*$' [type=string_pattern_mismatch, input_value='_CANARY_ART_9z', input_type=str]
    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch
Nothing was written.
```

After text (invalid artifact ID repro):

```text
ERROR: the batch artifact is invalid: the artifact ID must match '^[A-Za-z0-9][A-Za-z0-9._:/-]*$'
Nothing was written.
```

Before JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "artifact '_CANARY_ART_9z' is invalid: 1 validation error for Artifact\nid\n  String should match pattern '^[A-Za-z0-9][A-Za-z0-9._:/-]*$' [type=string_pattern_mismatch, input_value='_CANARY_ART_9z', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch",
  "exit_code": 2
}
```

After JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "the batch artifact is invalid: the artifact ID must match '^[A-Za-z0-9][A-Za-z0-9._:/-]*$'",
  "exit_code": 2
}
```

The message is fixed text plus the fixed `ID_PATTERN` literal. It repeats no
candidate ID, no `input_value`, no pydantic.dev URL and no path. Any other
`Artifact` validation failure that reaches this catch with a valid ID shape
gets the fixed fallback `the batch artifact is invalid`.

### 4.6 Batch produced-manifest validation refuses with safe fixed text

Change the manifest validation catch at `src/runevidence/batch_authoring.py`
lines 897 to 898. Reuse the same authoring hint helper from section 4.2 and
supply a fixed batch fallback when it returns `None`:

```python
except Exception:
    hint = authoring._manifest_validation_hint(working)
    raise BatchAuthoringError(
        hint or "the batch would produce an invalid manifest"
    ) from None
```

The preceding `except authoring.AuthoringError as exc: raise
BatchAuthoringError(str(exc)) from None` branch for `_check_link_types` stays
unchanged. Normal batch input cannot add a structured locator object because
section 4.3 refuses it earlier, so in practice this path yields the fixed batch
fallback or a known locator hint only when one of the recognized shapes reaches
it. The catch and refusal conditions are unchanged: exit 2, no write and no
backup.

Before text (batch result value dict canary repro):

```text
ERROR: the batch would produce an invalid manifest: 4 validation errors for Manifest
results.0.value.bool
  Input should be a valid boolean [type=bool_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/bool_type
results.0.value.int
  Input should be a valid integer [type=int_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/int_type
results.0.value.float
  Input should be a valid number [type=float_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/float_type
results.0.value.str
  Input should be a valid string [type=string_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.14/v/string_type
Nothing was written.
```

After text (batch result value dict canary repro):

```text
ERROR: the batch would produce an invalid manifest
Nothing was written.
```

Before JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "the batch would produce an invalid manifest: 4 validation errors for Manifest\nresults.0.value.bool\n  Input should be a valid boolean [type=bool_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/bool_type\nresults.0.value.int\n  Input should be a valid integer [type=int_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/int_type\nresults.0.value.float\n  Input should be a valid number [type=float_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/float_type\nresults.0.value.str\n  Input should be a valid string [type=string_type, input_value={'CANARY_SECRET_9f': [1, 2, 3]}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/string_type",
  "exit_code": 2
}
```

After JSON:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "the batch would produce an invalid manifest",
  "exit_code": 2
}
```

The same diagnostics trade-off described in section 4.2 applies here: other
node/field validation failures in a batch-manifest edit (for example a
`conditions` block on schema 0.1 or a malformed result) receive the fixed
`the batch would produce an invalid manifest` fallback instead of raw pydantic
detail. That is accepted for this narrow unit because raw detail leaks
`input_value` and URLs; a future allowlisted field-path diagnostic shape can be
designed separately. No existing batch test asserts the raw concatenated
exception text; existing tests assert the earlier refusal phrases and
no-write/no-backup behavior, which remain unchanged.

### 4.7 Shared contracts for all changes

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
  OS error text or submitted CLI token. The batch artifact refusal echoes no
  artifact ID at all; the claim reference refusal displays an ID only after
  the bounded safe rule, otherwise `'<redacted-id>'`.
- The only dynamic values in new messages are an allowlisted schema label
  (`0.1` through `0.11`), an existing bounded batch result index, and a
  claim/target ID that matches `ID_PATTERN`, contains no `/` and is at most 64
  characters. Everything else is fixed text.
- Route wording trade-off: emitted messages use bare subcommand tokens
  (`migrate PATH --to VERSION`, `migrate PATH --to 0.3`, `migrate PATH --to
  0.4` and `'result add'`) rather than a `flagmark experiment` or
  `runevidence` prefix. This keeps `flagmark experiment ...` and legacy
  `runevidence ...` byte-identical without adding a wrong-route product name,
  and avoids adding new confusion beyond the existing legacy hint wording
  tracked by Q25. The trade-off is that the emitted line omits the top-level
  binary name, so a reader must prepend the route they invoked; the RFC and
  docs prose show both full forms. Existing legacy `runevidence` hints in
  other output remain unchanged by this RFC.
- Both `flagmark experiment ...` and legacy `runevidence ...` routes execute
  the same core functions, so text and JSON outputs stay byte-identical across
  the wrapper and legacy entry points.

## 5. Verification and acceptance plan

Implementation is not authorized until this RFC receives unanimous ACCEPT from
the eligible panel and a separate implementation PR is opened.

### 5.1 Failing-before and passing-after tests

Tests for new refusal text and sanitized diagnostics below must fail on base
`33625ebcf7c6cc7498f8a610e7307869eebd8574` and pass after implementation.
Regression guards (preservation, duplicate-ID, missing-locator, accepted
locator and existing refusal tests) are labelled as such and are expected to
pass both before and after.

1. `tests/test_cli_migrate.py`:
   - New `test_migrate_grammar_text_names_to_form_and_stays_sanitized`:
     invoke `migrate` with the wrong positional form such as
     `["migrate", str(folder), "CANARY_Q04_MIGRATE_9f"]` or with an option-like
     canary token; use a distinct canary token, and do not assert absence of
     `"0.3"` or dot characters because the fixed remediation text legitimately
     contains both. Assert the exact new fixed text line, exit 2, empty stderr,
     no `"usage:"`, no unexpected `"error:"`, no folder/path/canary token in
     output, unchanged manifest bytes, no backup and no temp files.
   - Extend or add a JSON assertion: closed `runevidence-migrate-error-v1`
     document is byte-identical to the pre-change closed document with keys
     `format`, `ok`, `exit_code`, `error` and `error == {"code":
     "INVALID_ARGUMENTS"}`. This is a preservation guard and passes before and
     after.
   - Add a wrapper parity test (here or in `tests/test_flagmark_cli.py`) that
     compares `runevidence.cli.main` and `flagmark_cli.main(["experiment", ...])`
     output bytes, exit code and folder tree state for the grammar refusal and
     a successful migration. This is a route-parity regression guard and passes
     before and after.
2. `tests/test_authoring.py`:
   - New `test_result_add_object_locator_schema_hint_is_sanitized`: for schema
     0.1 and 0.2 manifests with a `jsonl` locator object, assert exit 2, exact
     fixed text message with the route-neutral `migrate PATH --to 0.3` hint,
     no manifest `input_value`, no result metadata canary, no folder path, no
     `pydantic.dev`, no `Traceback`, unchanged manifest bytes and no backup
     file.
   - Same parametrization for `csv-cell` object locators on schema 0.1, 0.2 and
     0.3, asserting the fixed route-neutral `migrate PATH --to 0.4` hint.
   - Add helper-level schema-labelling cases for unknown or non-string
     `schema_version` (`"1.0"`, `"0.9x"`, `null`, a number), calling
     `authoring._manifest_validation_hint` directly because a loaded manifest
     with an unknown label is refused earlier at load; assert it returns `None`
     and never reports schema 0.1. Keep an end-to-end omitted `schema_version`
     result add case that gets the 0.1 hint.
   - Add an other-locator-kind case such as a `tensorboard` object on a schema
     0.4 manifest, asserting the generic fallback and no locator-specific hint.
   - New `test_result_add_accepts_eligible_structured_locators` (regression
     guard, passes before and after): schema 0.3 accepts a `jsonl` object and
     schema 0.4 accepts both `jsonl` and `csv-cell` objects, exit 0, and the
     written manifest retains the expected locator.
   - New `test_authoring_invalid_manifest_fallback_is_sanitized`: force
     invalid manifest edits (for example an unknown result key containing a
     canary value, a `metric_definition` missing `definition_id`, and a
     `conditions` object on schema 0.1) and assert the fixed fallback message
     `the edited manifest is not valid`, exit 2, no canary, no pydantic text
     and unchanged manifest bytes. This pins the diagnostics trade-off in
     section 4.2.
   - New text/JSON parity helper on each refusal: text equals
     `f"ERROR: {document['error']}\nNothing was written.\n"` and JSON keys are
     exactly `format`, `ok`, `error`, `exit_code`.
3. `tests/test_batch_authoring.py`:
   - New `test_batch_structured_locator_refusal_names_locator_and_remediation`:
     a batch whose `results[2]` has an object locator returns exit 2, exact new
     text, `results[2].locator`, the route-neutral `'result add'` remediation,
     `0.3 for jsonl` and `0.4 for csv-cell` context, unchanged manifest bytes,
     no backup, no canary/path in output, and JSON `error` equal to the text
     message.
   - New `test_batch_missing_claim_reference_adds_remediation`: parametrize
     `supports` and `contradicts`; assert exact new message containing existing
     valid claim ID, field name and missing target, appended remediation
     sentence, exit 2, no write and no backup, JSON/text parity and no path
     canary.
   - New `test_batch_claim_reference_ids_are_bounded_and_safe`: parametrize
     `supports` and `contradicts` and cover a safe ID with punctuation, a
     64-character ID (echoed), a 65-character ID (placeholder), a 5,000-character
     claim ID and a 5,000-character target ID, path-like IDs (`/etc/Q04-CANARY`,
     `../Q04-CANARY`, `a/b/Q04-CANARY`), an ID with whitespace/control
     characters, and a mixed safe/unsafe pair. Assert exact text and JSON
     outputs with `'<redacted-id>'` where expected, text/JSON parity, output
     under 512 bytes for the long cases, no long repeat, no canary/path, no
     `pydantic.dev` and no `input_value`, exit 2, unchanged manifest bytes, no
     backup and no temp files; run through both entry points.
   - New `test_batch_result_object_value_leak_is_sanitized`: batch result with
     `value: {"CANARY_BATCH_VALUE_9f": [1, 2, 3]}` returns exit 2, exact fixed
     text `the batch would produce an invalid manifest`, JSON error equal to
     the text message, no canary, no `pydantic.dev`, no `input_value`, no URLs,
     no path, unchanged manifest bytes, no backup and no temp files. Repeat
     with `--json` and legacy/wrapper parity.
   - New `test_batch_invalid_artifact_id_leak_is_sanitized`: batch with a new
     readable artifact `docs/other.json` and ID `_CANARY_BATCH_ARTIFACT_9f`
     returns exit 2, exact fixed text
     `the batch artifact is invalid: the artifact ID must match
     '^[A-Za-z0-9][A-Za-z0-9._:/-]*$'`, JSON error equal to the text message,
     no canary, no `pydantic.dev`, no `input_value`, no URLs, no path, unchanged
     manifest bytes, no backup and no temp files. Repeat with `--json` and
     legacy/wrapper parity; keep a valid-ID artifact case proving success is
     unaffected (regression guard, passes before and after).
   - New regression coverage (regression guards, pass before and after) for
     duplicate IDs and missing locator cases:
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
python3 scripts/check_public_text.py docs/authoring-error-context-rfc.md docs/authoring-files.md docs/cli-reference.md
/home/user/projects/rungraph/.venv/bin/python -m pytest tests/test_docs_contract.py tests/test_public_text.py
```

Design-only PR verification for this amended revision (run from the RFC
worktree with the repository virtual environment):

```bash
python3 scripts/check_public_text.py docs/authoring-error-context-rfc.md
PYTHONPATH=src /home/user/projects/rungraph/.venv/bin/python -m pytest tests/test_docs_contract.py tests/test_public_text.py
git diff --check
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
python -m runevidence author-batch . --file batch-value.json --json
python -m runevidence author-batch . --file batch-artifact.json --json
python -m runevidence author-batch . --file claims-long-id.json --json
```

Verify the manifest bytes and folder listing before and after every refusal:
only the manifest exists, no `.bak` generation and no temp file appears, and
exit status is 2. For the batch leak fixtures, assert the output has no
`pydantic.dev`, no `input_value`, no canary and no folder path.

### 5.3 Documentation and compatibility checks

- No schema version, JSON Schema file, CLI option, refusal code or envelope
  field changes. `tests/test_docs_contract.py` schema, migrate-target and flag
  checks must remain green.
- In the implementation PR, update `docs/authoring-files.md` with a short note
  next to the result locator schema rules that a structured locator object
  requires the matching schema version and that older manifests name the
  `migrate --to` command in the refusal. Add a brief note that batch validation
  and structured locator refusals repeat no raw validation text. Update the
  batch refusal examples only if the exact error text is quoted there (it is
  not quoted today). Optionally mention the `migrate PATH --to VERSION` grammar
  reminder in `docs/cli-reference.md` if the new text is documented there. Do
  not modify frozen historical RFCs such as
  `docs/comparability-stage3d-authoring-rfc.md`.
- No em dash is allowed in changed files. No authorship attribution,
  co-author trailer, or tool/model naming may be added to documentation or
  commit metadata. `scripts/check_public_text.py` and its tests cover the
  objective text rules.
- Design-only verification: run the commands listed at the end of section 5.2
  from the amended RFC worktree. All must exit 0, `git diff --check` must be
  clean, and the docs citation checks must resolve against
  `33625ebcf7c6cc7498f8a610e7307869eebd8574`.

### 5.4 Security classification and panel eligibility

- Classification: design gate and security-adjacent because it changes error
  redaction, prevents raw manifest `input_value` and pydantic URLs from
  reaching stdout/JSON, bounds user-controlled ID echoes, and touches refusal
  text on an untrusted-input authoring boundary.
- Eligible review panel: Opus, Sol and DeepSeek only, with unanimous ACCEPT
  required. Opus must use its direct route, not a Google-hosted fallback. All
  four ordinary seats are not eligible for this unit.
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
  or any other batch refusal not listed in section 4. The two batch validation
  catch sites in sections 4.5 and 4.6 are included; other batch messages that
  echo paths, IDs or state are not changed here.
- Changing ID validation, rejection, ordering or stored values. Section 4.4
  bounds only the rendered claim/target IDs in one refusal message.
- Broad redaction sweep of unrelated CLI errors, for example existing
  `read_json_file` / `read_batch_file` file-read diagnostic paths or other
  artifact path text in batch authoring, and the existing `capture.py`
  validation wrapper at `src/runevidence/capture.py:74`. These are not part of
  the Q03 observed cases or the two batch catch sites in this RFC and may need
  a separate security follow-up if the panel wants them covered.
- Bounding or redacting other user-controlled ID echoes listed as follow-up:
  single-entry `authoring.evidence add/edit` `_check_refs` at
  `src/runevidence/authoring.py:104` (unbounded echo at line 114, including
  non-string target reprs), and the batch relationship source/target and
  duplicate-ID messages at `src/runevidence/batch_authoring.py`. These are left
  unchanged here and are recorded for a separate follow-up.
- Changing `flagmark_cli.py` dispatch, legacy `runevidence` routes,
  `rungraph` workspace authoring, workspace JSON formats, SQLite behavior or
  schema files.
- Changing `docs/authoring-files.md` or `docs/cli-reference.md` in this
  design-only RFC PR. Documentation updates are scoped to the implementation
  PR.

## 7. Decisions requested from the panel

1. Accept the six exact messages and JSON payloads in sections 4.1 to 4.6,
   including keeping the migrate JSON envelope closed, allowing
   authoring/batch JSON `error` strings to carry the same safe human message,
   the two batch validation sanitization paths, the route-neutral wording and
   the bounded claim/target ID rendering with the fixed `'<redacted-id>'`
   placeholder.
2. Accept the validation fallback diagnostics trade-off in section 4.2 (and
   repeated for batch in section 4.6): `authoring._validate` and the batch
   produced-manifest catch use the fixed generic fallback
   (`the edited manifest is not valid` and `the batch would produce an invalid
   manifest` respectively) for any other manifest validation failure in that
   path. This deliberately hides useful field diagnostics that raw pydantic
   printed for other `_validate` callers (for example a `metric_definition`
   missing `definition_id`, or `conditions requires schema_version 0.2`) in
   exchange for never emitting `input_value`, user-controlled keys or pydantic
   URLs. A narrow allowlisted safe diagnostic shape (known schema field path
   plus fixed message only) is deferred to a separate follow-up if the panel
   wants field-level detail. No existing test pins the old raw detail in these
   paths; the existing exit-2 and no-write/no-backup contracts and the new
   generic-fallback tests cover the change.
3. Accept that `_safe_id` uses `ID_PATTERN` plus a 64-character cap and also
   rejects `/` in display, so a valid manifest ID containing `/` is shown as
   `'<redacted-id>'` in this one refusal; validation and stored IDs are
   unchanged.
4. Confirm the scope boundary that unrelated existing diagnostics (including
   `capture.py` and path text in unrelated batch/read refusals) stay out of
   Q04 and are left for a separate security follow-up if desired.
