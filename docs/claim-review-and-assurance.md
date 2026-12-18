# Claim review and provenance assurance

`claim-review` and `assurance` are read-only reports over one recorded manifest.
Neither command edits `runevidence.json`, rewrites claim prose, fetches URLs, executes referenced
files, or declares a claim scientifically valid. For a worked example, see the
[Celeste-RL tutorial](tutorial-celeste-rl.md).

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
