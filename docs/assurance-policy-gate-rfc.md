# Assurance policy gate RFC (Q10)

Status: design proposal for the Q10 design gate, documentation only. No
implementation is authorised until the eligible panel unanimously accepts this
RFC. Design acceptance is not implementation acceptance; Q11 is a separate
implementation PR and gate. Nothing in this document changes source, tests,
schemas, adapters, fixtures, workflows, CLI output or runtime behaviour.

This RFC is written against `main` at
`e9c50f70121c3f013e666091ab0198610dedf6e0` (FlagMark `0.2.0a2`, including the
merged Q01, Q02, Q03, Q04, Q05 and Q28 work).

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. This RFC designs an
opt-in CI policy gate whose false green would hide missing or merely declared
provenance. Eligible panel: Opus, Sol and DeepSeek only. Neon and Gemini are
excluded because they are Gemini-based reviewers and this unit is a
false-green-sensitive CI gate. The Opus seat must use its direct route, not a
Google-hosted fallback. An unavailable seat is recorded as unavailable, never
as ACCEPT, and is never replaced by Neon or Gemini.

## 1. Summary and decisions

`flagmark experiment assurance PATH [--json]` already categorises what was
actually checked in one manifest and its present files. It is informational: a
completed report exits `0` even when it reports declared-only provenance pins,
locator-less results or directory artifacts that were not checked. A team
cannot currently enforce its own evidence-completeness policy in CI with
`assurance`, and `claim-review --gate` is not an equivalent substitute because
it gates claim-text review candidates and artifact integrity, not assurance
categories.

This RFC proposes one new read-only, opt-in command:

```text
flagmark experiment assurance-gate PATH --policy POLICY [--policy POLICY ...]
    [--run RUN_ID ... | --result RESULT_ID ... | --artifact ARTIFACT_ID ... | --claim CLAIM_ID ...]
    [--json]
```

The legacy form `runevidence assurance-gate ...` is the same shared experiment
CLI route. The command evaluates explicitly requested, fixed-name policies over
the existing assurance categories, reuses the existing loader, checks and
`run_assurance.assurance()` report without duplicating verification, and never
writes, locks, fetches or re-resolves anything. It defines exit `0` for a clean
requested policy result, exit `1` for evaluated policy or manifest-integrity
findings, and exit `2` when the gate could not evaluate the requested policy.
A green result is not a statistical or scientific truth verdict;
`scientific_validity` is always `"not_evaluated"`.

Settled design decisions in this proposal:

- New subcommand `assurance-gate`, not a flag on `assurance`. `assurance` keeps
  its exact command, output bytes, JSON format and exits. A subcommand follows
  the existing `coverage-gate` and `review-gate` pattern and makes the policy
  contract explicit.
- Policies are a fixed, closed set of exact names, not user-supplied JSON or a
  policy expression language: `verified-results`, `verified-artifacts` and
  `verified-provenance-pins`. At least one explicit `--policy` is required;
  there is no default or inferred policy.
- Selection is optional and explicit. Omitting selectors applies each requested
  policy to every row of its category in the manifest. Selectors are typed,
  exact recorded IDs: `--run`, `--result`, `--artifact` or `--claim`. At most
  one selector family is allowed per invocation, and the family must be valid
  for every requested policy. Zero selected rows fail closed with exit `2`;
  they never produce a vacuous pass.
- The manifest-wide integrity result from the existing assurance report is a
  gate precondition. If it reports errors, the gate exits `1` even when the
  selected rows themselves appear verified. This prevents a selected-row pass
  from hiding unrelated manifest errors.
- Default `validate`, `validate --strict`, `assurance`, `claim-review` and
  `claim-review --gate` are unchanged. No schema, manifest field, finding code,
  adapter, SQLite cache or workspace document changes. No new persisted state
  is introduced.

## 2. Current-code and output inventory

### 2.1 Implementation and command wiring

The existing assurance implementation is
`src/runevidence/run_assurance.py`:

- `assurance(loaded, manifest_path=...)` calls `checks.run_checks(loaded)`
  without `enable_directory_artifacts`, builds artifact, result, provenance-pin
  and analysis-summary rows, and returns the JSON-ready report.
- `format_assurance(data)` renders the bounded text report.
- `_artifact_status`, `_result_status`, `_provenance_pins` and
  `_analysis_summaries` produce the rows described below.

`src/runevidence/cli.py` wires `cmd_assurance` to the `assurance PATH [--json]`
subcommand and the `flagmark experiment` scope delegates to the shared
experiment CLI unchanged through `src/runevidence/flagmark_cli.py`. The legacy
`runevidence assurance PATH` route is the same parser and command. The loader
helper `_load_or_report` emits the existing validate-shaped load report for a
missing, unreadable or schema-invalid manifest.

### 2.2 Existing `assurance` outcome and exit contract

`flagmark experiment assurance PATH [--json]` exits `0` for every completed
report, including one reporting declared-only pins, locator-less results or
directory artifacts. It exits `2` for a manifest load failure, bad arguments or
`AssuranceError` when the report cannot be built safely. It does not use exit
`1` as a normal policy result.

The `assurance --json` success document has:

- `format`: `"runevidence-assurance-v1"`;
- `manifest`: the resolved manifest path string;
- `integrity`: `{"checked": true, "passed": bool, "exit_code": 0|1,
  "errors": int, "warnings": int}` from `run_checks(loaded)` with non-strict
  `report.exit_code(False)`. `passed` is true only when there are no error
  findings; warnings do not make it false;
- `summary`: counts for `artifacts_total`, `artifacts_byte_verified`,
  `results_total`, `results_value_verified`, `provenance_pins_total`,
  `provenance_pins_verified_present_bytes`,
  `provenance_pins_declared_unverified`, `provenance_pins_mismatch` and
  `analysis_summaries`;
- `assurance_levels`: counts for
  `recorded_and_byte_verified_present_artifacts`,
  `recorded_metric_values_with_verified_locator`,
  `declared_unverified_provenance_pins` and
  `unsupported_or_unknown_upstream_evidence`;
- `analysis_summaries`: runs whose metadata has `role: "analysis-summary"` or
  an `analysis_summary` object, with source-artifact statuses, contributing-run
  presence, notes and result rows;
- `artifacts`: rows sorted by artifact ID;
- `results`: rows sorted by result ID;
- `provenance_pins`: rows in manifest run order then pin index order;
- `scientific_validity`: always `"not_evaluated"`;
- `note`: the fixed informational note;
- optional `nonfinite_recorded_values`: flags when non-finite recorded values
  were made JSON-safe.

Text output starts with `Manifest:`, reports `Artifact integrity`, then the
four `Assurance categories` lines and `Scientific validity: not evaluated`. It
shows analysis summaries (result rows limited to 20 per summary), artifacts
(limited to 50), results (limited to 50), provenance pins and a fixed
read-only footer. Recorded strings are JSON-escaped with ASCII escapes, so
control characters and newlines cannot forge lines. JSON output is complete
and rejects non-JSON values after the existing `_json_safe` handling.

### 2.3 Assurance categories and row shapes

Artifact rows (`artifacts`, sorted by ID) carry `id`, `path`, `kind`,
`run_id`, `volatile`, `recorded_sha256`, `recorded_size_bytes`, `status`,
`byte_verified`, `assurance_level`, `reason`, `findings` and optional
`warnings`. Statuses are:

| Artifact status | `byte_verified` | Assurance level | Cause |
| --- | --- | --- | --- |
| `byte_verified` | `true` | `recorded_and_byte_verified_present_artifact` | Non-volatile file with recorded digest, no error finding, present bytes hashed and matched. |
| `not_verified` | `false` | `unsupported_or_unknown_upstream_evidence` | Artifact check reported errors (missing, changed bytes, path refusal, over-cap and similar). |
| `existence_only` | `false` | `unsupported_or_unknown_upstream_evidence` | Artifact is volatile or has no recorded digest. |
| `directory_not_checked` | `false` | `unsupported_or_unknown_upstream_evidence` | `artifact_type` is `directory`; assurance always says directory artifacts are not checked by this summary. |

Result rows (`results`, sorted by ID) carry `id`, `run_id`, `name`, `value`,
`artifact_id`, `artifact_path`, `locator`, `status`, `value_verified`,
`assurance_level`, `reason` and `findings`. Statuses are:

| Result status | `value_verified` | Cause |
| --- | --- | --- |
| `value_verified` | `true` | Recorded locator present, no error or unverified warning for the result, source artifact is present and byte-verified. |
| `no_locator` | `false` | Result has no recorded source locator. |
| `value_not_verified` | `false` | Source value check reported errors. |
| `value_unverified` | `false` | Source value check reported an unverified warning such as `result-unverified`, `result-unverifiable`, `locator-unverified`, `locator-no-digest` or `locator-verifier-unavailable`. |
| `source_artifact_not_recorded` | `false` | Result `artifact_id` is not a recorded manifest artifact. |
| `source_not_verified` | `false` | Named source artifact is not byte-verified. |

Only `value_verified` results populate
`recorded_metric_values_with_verified_locator`; all other result statuses
belong to `unsupported_or_unknown_upstream_evidence`.

Provenance pin rows come from `run.metadata.provenance_pins` when present.
Each row has `run_id`, `index`, optional `name`, `declared_sha256`,
`artifact_id`, `notes`, `artifact_path`, `recorded_artifact_sha256` and
`status`/`assurance_level`/`reason`. A non-list `provenance_pins` value or a
malformed pin is `invalid_declared_pin`. A valid pin is
`verified_present_bytes` only when its named artifact is present, byte-verified
and its verified SHA-256 equals the declared SHA-256. A named artifact that is
missing from the manifest or not byte-verified leaves the pin
`declared_unverified`; a named byte-verified artifact with a different digest
is `declared_mismatch` with `mismatch: true`; a pin without a present
`artifact_id` is `declared_unverified`. Declared-only pins count under
`declared_unverified_provenance_pins`; malformed pins count under
`unsupported_or_unknown_upstream_evidence`.

### 2.4 Current handling of the required evidence classes

- **MLflow locator-less metrics.** MLflow metric histories have no schema
  0.3 to 0.11 locator kind, so adapter-created metric Results have
  `locator: null`. On schema 0.1/0.2 `validate` can re-read a summary through
  an installed claimant adapter and fail on a value/step/timestamp mismatch;
  the same result still appears under `assurance` with status `no_locator` and
  counts as unsupported upstream evidence. On schema 0.3 and later a
  locator-less result also carries the existing `result-unverified` warning for
  `validate`. The new gate does not alter these commands. When the caller
  explicitly requests `verified-results`, locator-less MLflow metrics fail
  that policy with `no_locator`; `verified-artifacts` can still pass if the
  selected metric files are byte-verified. Existing MLflow workflows keep their
  current default outputs and exits.
- **Directory artifacts.** Assurance calls `run_checks` without the
  `--directory-artifacts` opt-in and classifies every directory artifact as
  `directory_not_checked` with `byte_verified: false`, regardless of host
  filesystem or whether a separate `validate --directory-artifacts` run could
  scan it on Linux/ext4. The gate does not scan directories either.
  `verified-artifacts` therefore fails a selected directory artifact with exit
  `1` on every platform; it is never skipped or treated as supported.
- **Intentionally unsupported or unknown sources.** Volatile or digest-less
  artifacts (`existence_only`), unverified locator results
  (`value_unverified`), missing or unverified source artifacts, directory
  artifacts and malformed pin records all remain in the existing
  `unsupported_or_unknown_upstream_evidence` category. The gate reports each as
  a policy failure when the selected policy covers that row; it never silently
  omits a row from the selected scope.
- **Empty selections and empty manifests.** Existing `assurance` has no
  selector and returns a completed, zero-count report with exit `0` for an
  empty manifest. That informational behaviour is unchanged. The new gate
  refuses a requested policy whose selected scope is empty, because an empty
  selection would otherwise be a vacuous green CI check.
- **Output and exit stability.** The assurance implementation and formatter
  are shared by the existing command. This RFC proposes no edit to them. Q11
  must not change existing command output bytes, ordering, limits, JSON keys or
  exits; differential checks are part of the Q11 test plan.

### 2.5 Contrast with existing commands

| Command or flag | What it gates | Why it is not this policy gate |
| --- | --- | --- |
| `validate PATH [--strict] [--json]` | Manifest structure, file hashes, recorded result values, claim links and strict warnings. | It does not fail on declared-only provenance pins or schema 0.1/0.2 locator-less results, and has no caller-selected assurance policy. `--strict` changes warning exits only, not policy selection. |
| `claim-review PATH [--before BEFORE] [--gate]` | Claim-text review candidates and artifact integrity. | Its `--gate` exits `1` for outstanding claim review or failed integrity. Locator-less or otherwise unverified results that do not also fail integrity do not change `--gate`; it reports them under `source_values.unverified_results` and leaves declared-only pins unchecked. |
| `assurance PATH [--json]` | Reports assurance categories and exits `0` for any completed report. | Informational by contract; it never turns a category into a policy failure. |
| `coverage-gate PATH [--flag NAME]...` | Selected structural coverage flags. | Uses a different recorded review namespace and is not evidence-assurance completeness. |
| `review-gate BEFORE AFTER [--policy ...]` | Recorded review changes between two manifests. | Compares recorded snapshots and does not inspect assurance categories. |
| Proposed `assurance-gate PATH --policy NAME ...` | Explicit assurance policy requirements over selected assurance rows plus manifest integrity. | Opt-in, fixed policy names, separate output and `0`/`1`/`2` contract. |

Existing `supported` semantics in `claim`, `coverage` and related commands are
unchanged. The gate does not reinterpret `supported`, does not add a
`--strict` alias and does not infer a policy from manifest contents. It reads
the same assurance rows the existing report exposes and compares them with
explicitly named rules.

## 3. Opt-in command surface, policies, selectors and output

### 3.1 Exact CLI surface

Proposed command spellings:

```text
flagmark experiment assurance-gate PATH --policy POLICY [--policy POLICY ...]
    [--run RUN_ID ... | --result RESULT_ID ... | --artifact ARTIFACT_ID ... | --claim CLAIM_ID ...]
    [--json]
runevidence assurance-gate PATH --policy POLICY [--policy POLICY ...]
    [--run RUN_ID ... | --result RESULT_ID ... | --artifact ARTIFACT_ID ... | --claim CLAIM_ID ...]
    [--json]
```

`PATH` has the same meaning as `assurance PATH`: an experiment folder
containing `runevidence.json` or the manifest file. `--json` selects the stable
machine envelope and error envelope; without it the bounded text form is
printed. There is no `--strict`, `--before`, `--gate`, `--all`, `--policy-file`
or `--fix` option in v1. A missing `PATH`, missing `--policy`, unknown option or
missing option value is an argparse usage error on stderr with exit `2`, as
with the other experiment commands. The command never takes a lock and never
writes a manifest, backup, cache or temporary file.

A new subcommand is recommended over `assurance --gate` or `assurance --policy`
because the existing `assurance` command's output and exit contract is already
public and tested. Reusing a new subcommand keeps the default report bytes and
exit unchanged, parallels the existing `coverage-gate` and `review-gate`
routes, and gives the policy gate its own stable JSON format. `flagmark
experiment ...` delegates to the shared experiment CLI unchanged, so both
entry points expose the same route and behaviour.

### 3.2 Fixed policies and policy input

Policies are fixed names, not user-supplied JSON, not expressions and not
inferred from a manifest. Each `--policy` value must be an exact,
case-sensitive member of the closed set:

| Policy name | Category checked | Passing condition |
| --- | --- | --- |
| `verified-results` | Selected result rows from the assurance report. | `status` is `value_verified` and `value_verified` is `true`: the result has a recorded locator, its source value check has no error or unverified warning, and its source artifact is byte-verified. |
| `verified-artifacts` | Selected artifact rows from the assurance report. | `status` is `byte_verified` and `byte_verified` is `true`: a present non-volatile file with recorded digest matched its bytes with no error. |
| `verified-provenance-pins` | Selected provenance-pin rows from the assurance report. | `status` is `verified_present_bytes`: the pin names a manifest artifact that is present, byte-verified and equal to the declared SHA-256. |

`--policy` is required and may be repeated. Duplicate names are accepted and
deduplicated. Unknown names, wrong case, whitespace, comma-joined names or an
empty value are rejected as `INVALID_POLICY` with exit `2`; the error message
lists the valid fixed names and does not echo the submitted value. Output
`gate.policies` lists the unique requested names in canonical order:
`verified-results`, `verified-artifacts`, `verified-provenance-pins`. No policy
is selected by default. There is no policy JSON input schema, no policy file
parser, no environment-variable policy, no persisted policy configuration and
no new schema or database field. A future user-defined policy language would
require a separately accepted design.

### 3.3 Scope and selector semantics

Selectors are optional and repeatable. Each supplied selector value must be a
non-empty string; empty values are `INVALID_SELECTION` exit `2`. Values are
matched exactly and case-sensitively against recorded object IDs. Values in
one selector family are deduplicated and emitted sorted in the envelope's
`selection.ids`; no glob, prefix, regular-expression or wildcard matching is
performed. At most one selector family may be supplied in one invocation.
Mixing families, including e.g. `--run` with `--result`, is
`CONFLICTING_SELECTION` exit `2`. A selector family must be valid for every
requested policy; otherwise the invocation is also `CONFLICTING_SELECTION`
exit `2`.

| Selector family | Allowed policies | Selection rule |
| --- | --- | --- |
| none | all | Mode `manifest`: every row of the policy's category in the manifest (`results`, `artifacts` or `provenance_pins` respectively). |
| `--run ID ...` | all | Mode `run`: every requested run ID must exist in `manifest.runs` or the command exits `UNKNOWN_ID` `2`. Selects result rows whose `run_id` is selected for `verified-results`, artifact rows whose `run_id` is selected for `verified-artifacts`, and provenance-pin rows whose `run_id` is selected for `verified-provenance-pins`. Artifacts with no `run_id` are not selected by `--run`. |
| `--result ID ...` | `verified-results` only | Mode `result`: every requested ID must name a recorded result or the command exits `UNKNOWN_ID` `2`. Selects those result rows. |
| `--artifact ID ...` | `verified-artifacts` only | Mode `artifact`: every requested ID must name a recorded artifact or the command exits `UNKNOWN_ID` `2`. Selects those artifact rows. |
| `--claim ID ...` | `verified-results` only | Mode `claim`: every requested ID must name a recorded evidence/claim entry or the command exits `UNKNOWN_ID` `2`. A claim's direct targets are its inline `supports` and `contradicts` entries plus `supports`/`contradicts` typed relationships whose source is that claim ID, matching the existing claim review/detail link semantics. Selects recorded result rows whose ID is among those targets; non-result targets such as an artifact or run remain recorded claim links but are not result rows for this policy. |

A selected run or claim that has no rows in a requested policy's category
produces an empty scope for that policy, not a pass. If any requested policy
has zero selected rows, the entire invocation exits `2` with `EMPTY_SCOPE`
before returning a gate result. Examples include `verified-results` on a
manifest with no results, `verified-artifacts` selecting a run with no
artifacts of its own, `verified-provenance-pins` on a manifest or run with no
pins, and `--claim` naming only a claim with no result targets. A selector ID
that does not exist for its selector kind is `UNKNOWN_ID` exit `2`; the error
does not echo the submitted ID. An ID that exists in another object kind is
not accepted for the wrong selector flag.

The gate evaluates only the selected rows for each policy, except that the
manifest-wide integrity precondition in section 4 always applies. An
unselected row does not fail a selected policy, but an unrelated manifest
error finding still fails the integrity precondition. This is deliberate: the
gate never claims a selected subset is clean while the manifest as a whole has
error findings.

### 3.4 Stable JSON envelope

Successful evaluation (exit `0` or `1`) with `--json` prints one
`runevidence-assurance-gate-v1` document with these exact top-level keys:

```json
{
  "format": "runevidence-assurance-gate-v1",
  "manifest": "<resolved manifest path>",
  "gate": {
    "passed": true,
    "exit_code": 0,
    "policies": ["verified-results"],
    "selection": {"mode": "manifest", "ids": []},
    "scope_counts": {"verified-results": 17},
    "failing_count": 0,
    "failures": []
  },
  "assurance": {"format": "runevidence-assurance-v1"},
  "scientific_validity": "not_evaluated",
  "note": "Read-only opt-in policy gate over existing assurance categories. ..."
}
```

The `gate` object fields are:

- `passed`: boolean, true only for exit `0`.
- `exit_code`: `0` or `1`; this is the process exit unless the command could
  not evaluate, which uses the error envelope and exit `2`.
- `policies`: unique requested policy names in canonical fixed order.
- `selection`: `mode` is one of `manifest`, `run`, `result`, `artifact` or
  `claim`; `ids` is the sorted unique requested selector values, or `[]` for
  `manifest`.
- `scope_counts`: mapping from each requested policy name to the number of
  selected rows for that policy. Counts are always greater than zero on a
  successful evaluation because zero scope exits `2`.
- `failing_count`: length of `failures`.
- `failures`: list of failure entries in deterministic order: the
  manifest-integrity entry first when present, then requested policies in
  canonical policy order, then rows in the assurance report's deterministic row
  order. Every entry has these keys (unused values are `null`):

```json
{
  "policy": "verified-results",
  "kind": "result",
  "id": "uncertain-result",
  "run_id": "run-id",
  "index": null,
  "name": null,
  "status": "no_locator",
  "reason": "result has no recorded source locator"
}
```

  `kind` is `manifest`, `result`, `artifact` or `provenance_pin`. Result and
  artifact entries use `id` and `run_id`; pin entries use `run_id`, `index`
  and `name` (and `id` is `null`). The manifest-integrity entry has
  `policy: null`, `kind: "manifest"`, `status: "integrity_failed"` and the
  fixed reason `manifest integrity check reported errors`. `status` and
  `reason` for row entries are copied from the existing assurance row, so the
  gate adds no reinterpretation of row categories.

The `assurance` value is the complete existing `runevidence-assurance-v1`
document produced by `run_assurance.assurance()`, unchanged; it is abbreviated
to its `format` key in the example above. It remains the authoritative complete
report for all rows, including unselected rows, and shows every finding and
assurance status behind the gate decision.
`scientific_validity` is always `"not_evaluated"`. `note` restates that exit
`1` is a policy/integrity finding, not scientific falsity, and that no writes
or network access occur. The complete document must JSON-serialize with
`ensure_ascii=True, allow_nan=False`; if that fails, the command returns exit
`2` with `ASSURANCE_ERROR` instead of printing a partial success document.

Gate semantic errors (exit `2`) with `--json` print one
`runevidence-assurance-gate-error-v1` document:

```json
{
  "format": "runevidence-assurance-gate-error-v1",
  "ok": false,
  "exit_code": 2,
  "error": {
    "code": "EMPTY_SCOPE",
    "message": "assurance-gate selection matches zero recorded rows for a requested policy"
  }
}
```

`code` is one of `INVALID_POLICY`, `INVALID_SELECTION`,
`CONFLICTING_SELECTION`, `UNKNOWN_ID`, `EMPTY_SCOPE` or `ASSURANCE_ERROR`.
Messages are fixed text and never include submitted policy names, selector
values, IDs, paths, OS error text, exception text or tracebacks. A missing,
unreadable or schema-invalid manifest is handled by reusing the existing
loader report, exactly as `assurance` and `claim-review` do: text prints the
existing `ERROR ...` findings and `INVALID: manifest could not be checked (exit
2)`; JSON prints the existing validate-shaped report with `error` load
findings, `ok: false` and `exit_code: 2`. No gate success document is printed
and no policy is evaluated. This reuses the established loader sanitisation
and path-redaction options rather than adding a second loader or error
formatter.

### 3.5 Stable text output and output bounds

Without `--json`, the text form prints one line each for `Manifest:`, `Gate:
PASS|FAIL (exit 0|1)`, `Policies:`, `Selection:`, `Scope counts:`, `Manifest
integrity:` and `Failures:`, then the failure entries (at most 50 shown, with
`and N more failures (use --json)` when truncated), `Scientific validity: not
evaluated`, a fixed explanation that exit `1` is a policy or integrity result,
and a fixed read-only footer. Every displayed recorded or caller value is
JSON-escaped with ASCII escapes and bounded per field, and the whole text
document is bounded to 16,384 characters with an explicit truncation marker
pointing to `--json`, in the same style as `coverage-gate` and `review-gate`.
Text and JSON agree on pass/fail, exit, policy names, selection, scope counts,
integrity status and failure count. JSON remains the complete authoritative
document. Failure counts, IDs, statuses and reasons never change meaning
between text and JSON.

Gate semantic errors without `--json` print `ERROR (<CODE>): <fixed message>`
on stdout and exit `2`. Argparse usage errors print argparse usage on stderr
and exit `2` without a gate JSON document, matching existing commands. No
command path prints a Python traceback for a handled gate error.

## 4. Complete policy decision table and failure semantics

### 4.1 Per-policy rules and why

| Policy | Selected rows | Exit `0` condition | Exit `1` failures | Why |
| --- | --- | --- | --- | --- |
| `verified-results` | `assurance.results` rows in scope. | Every selected row has `status == "value_verified"` and `value_verified == true`, and manifest integrity has no errors. | Any selected row with `no_locator` (including all MLflow metric results), `value_not_verified`, `value_unverified`, `source_artifact_not_recorded` or `source_not_verified`. | Requires a recorded source locator and a checked value whose source bytes are verified. A locator-less metric is never counted as checked. |
| `verified-artifacts` | `assurance.artifacts` rows in scope. | Every selected row has `status == "byte_verified"` and `byte_verified == true`, and manifest integrity has no errors. | Any selected row with `not_verified`, `existence_only` or `directory_not_checked`. | Enforces byte-verified present files. Volatile/no-digest files and directory artifacts are unsupported evidence and fail rather than being skipped. |
| `verified-provenance-pins` | `assurance.provenance_pins` rows in scope. | Every selected row has `status == "verified_present_bytes"`, and manifest integrity has no errors. | Any selected row with `declared_unverified`, `declared_mismatch` or `invalid_declared_pin`. | Rejects declared-only or mismatched provenance for the selected run/evidence set. A declared digest alone is never a verified link. |

A combined invocation evaluates every requested policy over its own selected
rows. If any requested policy fails a requirement, or the manifest-integrity
precondition fails, the whole invocation exits `1` and lists all failures. If
there is no failure in any requested policy and the integrity precondition
passes, it exits `0`. If any requested policy has empty scope or cannot be
evaluated, the invocation exits `2` and prints no gate pass/fail document.

### 4.2 Shared conditions and exit codes

| Condition | Exit | Output and reason |
| --- | --- | --- |
| All requested policies pass on non-empty scope and manifest integrity reports no errors. | `0` | `runevidence-assurance-gate-v1` with `passed: true`. Green only for selected assurance policy requirements and manifest integrity, never for scientific truth. |
| One or more selected result rows fail `verified-results`. | `1` | Gate result with `passed: false`, one failure per failing result and its assurance status/reason. Includes no-locator MLflow metrics. Findings exit, not could-not-check. |
| One or more selected artifact rows fail `verified-artifacts`, including directory artifacts or volatile/no-digest files. | `1` | Gate result with failing artifact rows. Directory artifacts report `directory_not_checked`; no platform skip. |
| One or more selected provenance pins fail `verified-provenance-pins`, including declared-only pins, digest mismatch and malformed pin rows. | `1` | Gate result with failing pin rows. Declared-only pins fail only when this policy is requested; `verified-results` and `verified-artifacts` do not make pin failures on their own. |
| Manifest integrity reports errors even if selected rows appear verified. | `1` | Gate result containing the manifest `integrity_failed` entry plus any row failures. Reuses `assurance.integrity.passed: false`; a selected pass cannot hide unrelated manifest errors. Warnings alone do not fail this precondition. |
| Intentionally unsupported or unknown source is in selected scope. | `1` | The affected row fails its policy with its existing assurance status/reason. It is never omitted or counted as supported. Unselected rows remain visible in `assurance` and do not fail policies. |
| Zero selected rows for any requested policy. | `2` | `runevidence-assurance-gate-error-v1` code `EMPTY_SCOPE`; text fixed `ERROR (EMPTY_SCOPE): ...`. Covers empty manifest, empty category, a run with no matching rows, a claim with no result targets and an empty provenance-pin set. Never a vacuous pass. |
| Unknown, wrong-case, whitespace, comma-joined or empty policy name. | `2` | `INVALID_POLICY` error with fixed list of valid names, no submitted value echoed. |
| Omitted `--policy`, missing `PATH`, unknown option or malformed CLI grammar. | `2` | Argparse usage on stderr; no JSON gate document. No implicit policy default. |
| Malformed selector value (empty string), malformed option use or missing selector value. | `2` | `INVALID_SELECTION` for semantic empty selector value, otherwise argparse usage; no partial evaluation. |
| Unknown run/result/artifact/claim ID, or ID of the wrong recorded kind. | `2` | `UNKNOWN_ID` error with fixed message and no echoed ID. The requested scope cannot be resolved. |
| Conflicting selection: more than one selector family, or a selector family not allowed for a requested policy. | `2` | `CONFLICTING_SELECTION` error with fixed message. Use one family valid for all requested policies or run policies separately. |
| Missing, unreadable, corrupt, non-UTF-8 or schema-invalid manifest. | `2` | Existing loader text or validate-shaped JSON load report with `exit_code: 2`; no gate success document and no policy evaluation. |
| `AssuranceError` or inability to build/serialize the assurance report safely. | `2` | `ASSURANCE_ERROR` error document with fixed message; never a partial success document or traceback. |
| Unsupported platform or host limitation prevents running the package or existing read-only load/assurance path. | Nonzero, mapped to `2` when the gate catches the failure | Never `0` and never skipped. The gate has no platform-specific branch or POSIX-only adapter use; supported wherever core FlagMark read-only load/assurance is supported (Python 3.10+ on claimed Linux/Windows/macOS platforms). Directory artifacts are unsupported evidence on every platform and fail selected `verified-artifacts` with exit `1`; platform availability never changes that verdict. |
| Partial or unverified output in any category. | `1` if evaluated; `2` if evaluation could not complete | A row that is not verified fails its selected policy. Errors during report construction produce exit `2` before any gate result. Partial/unverified data never becomes exit `0` or a success document. |

This is not a statistical or scientific truth gate. It does not evaluate
whether a claim is true, whether an experiment is reproducible, whether a
metric is meaningful or fresh, whether a comparison is fair, or whether claim
prose matches results. It only evaluates the explicitly requested assurance
completeness rules over the recorded manifest and present bytes that the
existing assurance checks actually inspected. Text always says `Scientific
validity: not evaluated`; JSON always sets `scientific_validity` to
`"not_evaluated"`.

## 5. Design-only prototype evidence

The prototype lives only under `/tmp/opencode/q10/` and is not tracked code.
It reused the base worktree's `runevidence` loader, `checks` and
`run_assurance.assurance()` through `PYTHONPATH`, and simulated the proposed
policy and selector rules in `/tmp/opencode/q10/proto_assurance_gate.py`. The
host was Linux with Python 3.12.3 in a venv containing the published
`flagmark==0.2.0a2` runtime dependencies and installed adapter metadata. The
base worktree was `/tmp/opencode/q10-rfc` at
`e9c50f70121c3f013e666091ab0198610dedf6e0`. All logs are under
`/tmp/opencode/q10/logs/`.

Celeste-RL was read-only input at the pinned commit
`750a166dff1cc4fd796c3e328dd26dd77d2e76eb`. The five public files' SHA-256
values and `git status --porcelain` before and after generation and prototype
runs were identical (the checkout's pre-existing untracked planning notes were
unchanged). The copied fixture was created with the base
`scripts/make_celeste_fixture.py` into a fresh disposable directory; the
Celeste-RL checkout was never modified. A copy of the committed
`examples/mlflow-file-store` was used for the MLflow adapter fixture so the
committed example itself was not written. Small synthetic directory-artifact
and volatile-artifact manifests were also created under
`/tmp/opencode/q10/` for the table below.

### 5.1 Setup and baseline commands

| Command (disposable `/tmp/opencode/q10` paths abbreviated) | Exit | Observed result |
| --- | --- | --- |
| `python3 scripts/make_celeste_fixture.py --source /home/user/celeste-rl --out .../celeste` | `0` | Copied 5 pinned files and wrote `batch.json`. |
| `flagmark experiment init ".../celeste/experiment" --id celeste-rl-case-study --name "Celeste-RL FlagMark case study"` | `0` | Wrote a schema 0.1 manifest with 5 artifacts, 0 results. |
| `flagmark experiment author-batch ".../celeste/experiment" --file ".../celeste/batch.json" --json` | `0` | Added 7 runs, 17 results, 3 evidence entries; unchanged 5 artifacts. |
| `flagmark experiment init --adapter mlflow .../mlflow` on a copy of `examples/mlflow-file-store` | `0` | Wrote a schema 0.1 manifest with 2 runs, 20 artifacts, 4 results, 0 evidence. |
| `flagmark experiment validate ".../celeste/experiment" --strict` | `0` | `OK: 0 errors, 0 warnings (exit 0)`. |
| `flagmark experiment validate ".../celeste/experiment" --strict --json` | `0` | Clean validate JSON. |
| `flagmark experiment assurance ".../celeste/experiment"` | `0` | Text report: 5 byte-verified artifacts, 17 verified-locator values, 8 declared-unverified pins, 0 unsupported. |
| `flagmark experiment assurance ".../celeste/experiment" --json` | `0` | `runevidence-assurance-v1`; 9 pins total, 1 verified present bytes, 8 declared unverified; 3 analysis summaries; `scientific_validity: not_evaluated`. |
| `flagmark experiment claim-review ".../celeste/experiment" --gate` | `0` | No outstanding claim review. |
| `flagmark experiment validate ".../mlflow" --strict` | `0` | `OK: 0 errors, 0 warnings (exit 0)`; schema 0.1 metric summaries verified through the installed MLflow adapter. |
| `flagmark experiment validate ".../mlflow" --strict --json` | `0` | Clean validate JSON. |
| `flagmark experiment assurance ".../mlflow"` | `0` | Text report: 20 byte-verified artifacts, 0 verified-locator values, 0 declared-unverified pins, 4 unsupported (all 4 results `no_locator`). |
| `flagmark experiment assurance ".../mlflow" --json` | `0` | `runevidence-assurance-v1`; all 4 results status `no_locator`, `artifact_id` set, `locator: null`; `scientific_validity: not_evaluated`. |
| `flagmark experiment claim-review ".../mlflow" --gate` | `0` | No claims and no integrity failure; unverified results do not trigger this gate. |

Baseline excerpts observed before any prototype gate calls:

```text
Celeste assurance:
Manifest: ".../celeste/experiment/runevidence.json"
Artifact integrity: passed (exit 0, 0 errors, 0 warnings)
Assurance categories:
  recorded and byte-verified present artifacts: 5
  recorded metric values with verified locator: 17
  declared unverified provenance pins: 8
  unsupported or unknown upstream evidence: 0
Scientific validity: not evaluated
```

```text
MLflow assurance:
Manifest: ".../mlflow/runevidence.json"
Artifact integrity: passed (exit 0, 0 errors, 0 warnings)
Assurance categories:
  recorded and byte-verified present artifacts: 20
  recorded metric values with verified locator: 0
  declared unverified provenance pins: 0
  unsupported or unknown upstream evidence: 4
Scientific validity: not evaluated
```

The MLflow baseline is the key contrast: `validate --strict` is clean because
the installed adapter re-reads the schema 0.1 summary values, while `assurance`
correctly reports every metric result as locator-less upstream evidence. The
proposed `verified-results` policy rejects those results only when requested;
it does not change the default transition or declare existing MLflow workflows
invalid.

### 5.2 Simulated gate decisions

The prototype invoked the same `run_assurance.assurance()` data and printed
the proposed `runevidence-assurance-gate-v1` or
`runevidence-assurance-gate-error-v1` envelope. Representative commands and
observed results:

| Simulation command (same `PATH` values abbreviated as celeste/mlflow) | Exit | Observed decision |
| --- | --- | --- |
| `assurance-gate .../celeste --policy verified-results` | `0` | Pass; scope 17 results, 0 failures. |
| `assurance-gate .../celeste --policy verified-artifacts` | `0` | Pass; scope 5 artifacts, 0 failures. |
| `assurance-gate .../celeste --policy verified-provenance-pins` | `1` | Fail; scope 9 pins, 8 failures (all `declared_unverified`; the one `clone_analysis` verified pin passed). |
| `assurance-gate .../celeste --policy verified-results --policy verified-artifacts` | `0` | Combined pass; scope 17 results and 5 artifacts. |
| `assurance-gate .../celeste --policy verified-provenance-pins --run clone-summary` | `1` | Fail; scope 2 pins on that run, 2 `declared_unverified` failures. |
| `assurance-gate .../celeste --policy verified-results --run ppo-control-summary` | `0` | Pass; scope 1 result on the named analysis-summary run. |
| `assurance-gate .../celeste --policy verified-results --claim claim-mixed-copy-retention` | `0` | Pass; scope 5 result targets of the named claim. |
| `assurance-gate .../celeste --policy verified-artifacts --artifact docs-results-mixed-self-distillation-clone.json` | `0` | Pass; scope 1 artifact. |
| `assurance-gate .../mlflow --policy verified-results` | `1` | Fail; scope 4 results, 4 failures with status `no_locator`; none counted as checked. |
| `assurance-gate .../mlflow --policy verified-artifacts` | `0` | Pass; scope 20 artifacts. |
| `assurance-gate .../mlflow --policy verified-provenance-pins` | `2` | `EMPTY_SCOPE` error; no pins recorded, so vacuous pass refused. |
| `assurance-gate .../mlflow --policy verified-results --run run-mlruns-0-0f1e2d3c4b5a69788796a5b4c3d2e1f0` | `1` | Fail; scope 2 results on the selected run, 2 `no_locator` failures. |
| `assurance-gate .../mlflow --policy verified-results --result metric-mlruns-0-0f1e2d3c4b5a69788796a5b4c3d2e1f0-eval-f1` | `1` | Fail; scope 1 result, 1 `no_locator` failure. |
| `assurance-gate .../dir-fixture --policy verified-artifacts` | `1` | Fail; scope 1 directory artifact with `directory_not_checked`; manifest integrity also failed with `not-a-file` because assurance does not scan directories. |
| `assurance-gate .../volatile-fixture --policy verified-artifacts` | `1` | Fail; scope 1 volatile artifact with `existence_only`. |
| `assurance-gate .../celeste --policy verified-provenance-pins --run SD-k0` | `2` | `EMPTY_SCOPE`; selected lineage run has no provenance pins. |
| `assurance-gate .../celeste --policy verified-artifacts --run SD-k0` | `2` | `EMPTY_SCOPE`; selected run owns no artifact rows in the copied fixture. |
| `assurance-gate .../celeste --policy verified-results --policy verified-provenance-pins --result control-ppo-loss-k0` | `2` | `CONFLICTING_SELECTION`; `--result` is not valid for the pin policy. |
| `assurance-gate .../celeste --policy verified-results --run SD-k0 --result control-ppo-loss-k0` | `2` | `CONFLICTING_SELECTION`; mixed selector families. |
| `assurance-gate .../celeste --policy not-a-policy` | `2` | `INVALID_POLICY` error listing valid names; no submitted value echoed. |
| `assurance-gate .../celeste --policy ""` | `2` | `INVALID_POLICY` error. |
| `assurance-gate .../celeste` (no `--policy`) | `2` | Argparse usage on stderr; no gate JSON envelope. |
| `assurance-gate .../celeste --policy verified-results --result no-such-id` | `2` | `UNKNOWN_ID` error; no ID echoed. |
| `assurance-gate .../does-not-exist --policy verified-results` | `2` | Existing loader text `manifest-not-found` and `INVALID: manifest could not be checked (exit 2)`. |
| `assurance-gate .../corrupt-celeste --policy verified-results` and `--json` variant | `2` | Existing loader `manifest-unreadable` report with `exit_code: 2`; no gate success document. |
| `assurance-gate .../mlflow --policy verified-results --claim claim-missing` | `2` | `UNKNOWN_ID` error; no recorded claim. |

The JSON success envelope check confirmed top-level keys `format`, `manifest`,
`gate`, `assurance`, `scientific_validity` and `note`; `gate` keys `passed`,
`exit_code`, `policies`, `selection`, `scope_counts`, `failing_count` and
`failures`; and `assurance.format == "runevidence-assurance-v1"`. The error
envelope check confirmed `format`, `ok: false`, `exit_code: 2` and
`error.code`/fixed `error.message` for invalid policy, unknown ID and empty
scope.

### 5.3 Negative-case and compatibility checks

- **Declared-only pin rejected only when requested.** Celeste
  `verified-results` and `verified-artifacts` exit `0`; default `validate
  --strict`, default `assurance` and `claim-review --gate` exit `0`. Requesting
  `verified-provenance-pins` turns the same 8 declared-only pins into exit `1`
  failures. The one verified pin is not reported as a failure.
- **No-locator metric not silently counted as checked.** On MLflow, default
  `validate --strict` and `assurance` stay exit `0` with 0 verified-locator
  values and 4 unsupported; `verified-results` exits `1` and lists all 4
  `no_locator` results; `verified-artifacts` still exits `0` on the same
  fixture because its 20 artifacts are byte-verified.
- **Empty scope fails.** Empty policy category (MLflow pins), run with no
  matching rows (`SD-k0` pins or artifacts), and claim with missing/unknown ID
  were all exercised; zero selected rows returned exit `2`, never `0`.
- **Unknown and malformed policy fail.** Unknown name, empty value and omitted
  `--policy` all returned exit `2`; the semantic errors used fixed messages and
  no unknown value was echoed.
- **Missing and corrupt manifests fail closed.** Missing path and corrupt JSON
  both returned exit `2` through the existing loader report; neither produced
  a gate pass/fail document.
- **Legacy output bytes and exits unchanged.** All six representative legacy
  commands (`validate --strict` and `assurance` text/`--json` on both fixtures)
  were run again after the prototype and compared byte-for-byte with their
  baseline stdout and stderr: all diffs were empty and all exits remained `0`.
  Baseline manifest hashes for both fixtures were identical before and after
  all setup and prototype runs (`celeste/experiment/runevidence.json`
  `8fd9a669...b182`, `mlflow/runevidence.json` `2b92a89f...ec53`), and the
  Celeste-RL source file hashes and git status were unchanged.

## 6. Verification and test plan for Q11

Q11 implements exactly the accepted Q10 policy as a thin consumer of the
existing loader, checks and `run_assurance.assurance()` state. It must not
duplicate a verifier, change schema or manifest fields, or alter existing
commands. Q11 cannot be merged without a separate implementation review and
the security-adjacent gate (unanimous eligible panel plus all live required
checks).

### 6.1 CLI and policy tests

- Direct CLI tests for both `flagmark experiment assurance-gate` and legacy
  `runevidence assurance-gate`, including `--json` and text, asserting exact
  process exits `0`/`1`/`2`, help, missing `PATH`, missing `--policy`, unknown
  option, empty selector value and missing option value.
- Fixture matrix: the Celeste-style fixture with verified results/artifacts and
  declared-only plus verified pins; a locator-less MLflow fixture; a fixture
  with a directory artifact; volatile/no-digest artifacts; mismatched pin,
  absent-artifact pin, malformed pin and malformed non-list
  `provenance_pins`; missing/changed source artifact; unverified warning
  result; non-finite recorded value; and an empty manifest.
- Policy behavior: `verified-results` passes only `value_verified` and fails
  each other result status including `no_locator`; `verified-artifacts` passes
  only `byte_verified` and fails `not_verified`, `existence_only` and
  `directory_not_checked`; `verified-provenance-pins` passes only
  `verified_present_bytes` and fails `declared_unverified`, `declared_mismatch`
  and `invalid_declared_pin`. Verify declared-only pins do not fail
  `verified-results` or `verified-artifacts`, and a locator-less result is
  never counted as checked.
- Combined policies: all requested policies evaluated independently, canonical
  output order, duplicate `--policy` de-duplicated, any failure yields exit `1`
  with every failure listed, and any empty selected scope yields exit `2` with
  no partial gate result.
- Selection tests: manifest default; `--run` for all policies; `--result` and
  `--artifact` exact IDs; `--claim` inline support/contradiction and typed
  relationship targets, non-result targets ignored for row selection and
  resulting empty scope when no result targets exist; unknown IDs for each
  kind; wrong-kind IDs rejected; sorted/deduplicated `selection.ids`; empty
  selector values; mixed selector families rejected; incompatible selector and
  policy rejected; action ordering proves policy/selection errors are handled
  without reading or writing. Duplicate recorded IDs fail manifest integrity
  or selection safely without a green outcome.
- Manifest integrity precondition: a selected verified row plus an unrelated
  manifest error exits `1` with the manifest failure entry; warnings alone do
  not fail the precondition; a manifest load failure exits `2` with the
  existing loader report and no gate success document.
- Error and serialization tests: fixed `INVALID_POLICY`, `INVALID_SELECTION`,
  `CONFLICTING_SELECTION`, `UNKNOWN_ID`, `EMPTY_SCOPE` and `ASSURANCE_ERROR`
  codes/messages, no echoed submitted values/IDs/paths/tracebacks, non-JSON
  recorded values produce exit `2` rather than invalid JSON, and injected
  `AssuranceError` produces the fixed error envelope. Validate load failures in
  text and JSON match the existing loader output.

### 6.2 Output stability and parity tests

- Differential existing-output comparisons: capture stdout, stderr and exit
  code for `validate` (default, `--strict`, `--json`, `--summary-only`),
  `validate-batch`, `inspect`, `assurance` (text and `--json`) and
  `claim-review` (including `--gate`) on representative fixtures before and
  after the Q11 change; assert byte-identical output and identical exits.
  Also assert `run_assurance.assurance()` output and `format_assurance()` bytes
  are unchanged and the existing `tests/test_claim_review_assurance.py` cases
  still pass.
- JSON envelope assertions: exact top-level keys and format strings for success
  and error documents, exact `gate` keys and failure-entry keys, canonical
  policy order, deterministic failure ordering, complete unchanged `assurance`
  report embedded, `scientific_validity == "not_evaluated"` and `allow_nan=False`
  validity.
- Text/JSON parity: for pass and failure cases, text pass/fail, exit, policy
  list, selection, scope counts, integrity status, failure count and shown IDs
  match the JSON; bounded text truncation marker appears over 50 failures or
  16,384 characters and directs the reader to complete JSON; control
  characters, newlines, ANSI escapes and HTML-like text in IDs, names, paths,
  reasons and metadata are JSON-escaped and cannot forge text lines.
- No-write and offline checks: hash the manifest and every file in the fixture
  directory before and after each gate invocation (including errors and
  `--json`), assert no new backups, locks, temp files or files anywhere, and
  guard against network access/socket opening during the gate. Verify the
  command is read-only and takes no writer lock. Optionally run on a read-only
  fixture tree.

### 6.3 Platform, CI and documentation impact

- Direct tests must pass on the required Linux and Windows Python 3.10/3.14
  jobs and the advisory macOS Python 3.12 job where the gate is claimed. The
  gate adds no POSIX-only adapter or directory-scanner dependency: its support
  claim is the same read-only surface as core FlagMark load/assurance (Python
  3.10+, Linux/Windows required CI, macOS advisory). Windows path and quoting
  tests use `--` where paths could begin with `-`; POSIX-only adapters and
  Linux/ext4 directory scanning remain separate and are not invoked by the
  gate. Directory artifacts fail selected policies as unsupported evidence on
  every platform; unsupported host/runtime failures are nonzero and map to
  exit `2` where handled, never a skip or green.
- Update current-facing documentation in Q11: add the new route and all flags
  to `docs/cli-reference.md` (the docs contract test requires every parser
  route and flag to be named), document the opt-in policy gate, policy table,
  selection rules, JSON/text formats and `0`/`1`/`2` meanings in
  `docs/claim-review-and-assurance.md`, and update the Q05 workflow/assurance
  diagnostic notes only if the implemented command changes their stated
  integration; Q05's non-gating diagnostic behavior itself stays unchanged
  unless separately designed. Do not edit historical RFCs or claim defaults
  changed. Also run the docs public-text checker, docs contract and public-text
  suites, and `git diff --check`; no em dashes, HTML comments or attribution
  trailers in changed files.
- Full CI must pass, including all live required status checks. Q11 remains a
  separate code/security gate; design acceptance alone does not authorise
  merging implementation.

## 7. Compatibility, out of scope, failure discipline and security

### 7.1 Compatibility and authority boundaries

- No schema version, manifest field, JSON Schema file or migration change.
  Provenance pins remain existing free-form run metadata as documented today.
- No database or SQLite authority change. The gate does not read or write
  SQLite caches; JSON remains the authority.
- No new finding codes and no edit to `Code`, checks, adapters, report
  formatters or existing JSON envelope families. Policy failures exist only in
  the new gate document and text output.
- No change to `flagmark experiment assurance` or `runevidence assurance`
  command syntax, output bytes, JSON keys, ordering, limits or exit codes. No
  change to `validate`, `validate --strict`, `claim-review`, `claim-review
  --gate`, `coverage`, `coverage-gate`, `review-gate` or `supported`
  semantics.
- No network access, remote re-resolution, URL fetching, code execution,
  rehashing or writes of any kind. The gate only loads the manifest, performs
  the existing local read-only checks through assurance and evaluates the
  requested policy over the resulting rows.

### 7.2 Out of scope for Q10 and Q11 v1

- Implementing the gate in Q10 (this RFC is design-only).
- Changing default `validate`, `assurance` or `claim-review` behavior, or
  making the gate mandatory or automatic.
- Mandatory rejection of all existing MLflow workflows. The gate rejects
  locator-less results only when `verified-results` is explicitly requested;
  default MLflow validation and assurance keep their current behavior.
- Workspace-level policy gate, workspace assurance report or workspace JSON
  fields. There is no workspace assurance command today; a workspace gate
  would need its own accepted design. `workspace validate` remains unchanged
  and does not surface member assurance categories.
- User-supplied policy JSON/DSL, arbitrary expressions, policy files, ignored
  policy environments or persisted policy settings.
- Fetching missing upstream provenance files, resolving remote URLs, executing
  analysis scripts, loading checkpoints, automatic rehash, automatic pin
  binding or claim-text rewriting.
- Statistical, scientific, reproducibility, freshness or comparative-fairness
  evaluation; claim-prose semantic review; replacing `validate` or
  `claim-review`.
- New adapters, new locator kinds, directory scanning changes, Windows/macOS
  adapter parity changes, GitHub Action or workflow modifications (Q05 to Q09
  own those separately).
- Changing release, tag, package-index or repository protection automation.

### 7.3 Failure discipline and security classification

If prototype evidence or review shows a false-green path, ambiguous selection,
unsafe message, existing-output change or unsupported-platform pass, Q11 is not
authorised to widen scope silently. Record the baseline, exact command, exit,
expected and observed output, fix only within the accepted RFC, or return to
this design gate for an amendment. A rejected design or implementation gets at
most two bounded redesign attempts before being marked `BLOCKED` with evidence.
An unavailable review seat is recorded as unavailable, never as ACCEPT, and is
never replaced by an excluded model.

This unit is security-adjacent because it is a false-green-sensitive CI gate
and because manifest IDs, paths, reasons and metadata reach output. Security
requirements in this design are: fail closed on every usage/selection/load/
serialization uncertainty; fixed safe error messages with no untrusted value
or traceback echoes; ASCII/JSON escaping and bounded text output for recorded
strings; no writes or network; no silent skip of unsupported evidence; and
explicit manifest-integrity precondition. Eligible panel remains Opus, Sol and
DeepSeek only, with no Neon/Gemini seat or hosted fallback seat. No
implementation is authorised before unanimous design acceptance.

## 8. Open questions for design review

These are recorded for panel disposition; the proposal has a recommended
answer for each:

1. Is the exact subcommand/flag spelling
   `flagmark experiment assurance-gate PATH --policy NAME [--policy ...]`
   accepted, or should the route use another name? Recommended: keep
   `assurance-gate` and repeated `--policy` as proposed.
2. Should `verified-artifacts` ship in v1 alongside the two policies named in
   the queue item (`verified-results` and `verified-provenance-pins`)?
   Recommended: yes, because it makes directory/volatile/no-digest handling an
   explicit byte-verification policy rather than an undocumented side effect.
3. Is refusing an empty scope with exit `2` (including a manifest or run with
   zero provenance pins when `verified-provenance-pins` is requested) accepted?
   Recommended: yes, to prevent vacuous CI green.
4. Is making manifest-wide assurance integrity errors fail the gate with exit
   `1` even for a selected subset accepted? Recommended: yes, for false-green
   protection; it reuses the existing assurance integrity block and does not
   change validate.
5. Is rejecting mixed selector families (for example `--run` plus `--result`)
   and policy-incompatible selectors as exit `2` accepted, rather than taking a
   union or intersection? Recommended: yes, for unambiguous scope.
6. Should v1 stay experiment-scope only, leaving a workspace assurance policy
   gate to a separate design? Recommended: yes, because no workspace assurance
   categories exist today.
7. Are the fixed error messages and the reuse of the existing loader report
   for missing/corrupt manifests accepted, or does the panel want a new
   gate-specific load-error envelope? Recommended: reuse the existing loader
   report and fixed gate semantic errors to avoid a second load/path-handling
   surface.
