# Authoring JSON files

The authoring commands accept one small JSON object from a local file. They validate it against
the manifest schema and the existing references before writing; a refusal writes nothing. Use
`--dry-run` to inspect the planned change first.

These files are inputs to `flagmark experiment result`, `flagmark experiment evidence`,
`flagmark experiment relationship`, `flagmark workspace claim` and
`flagmark workspace relationship`. A file contains **one object**, not an array and
not a patch envelope. The legacy `runevidence` and `rungraph` commands accept the
same routes and arguments; examples below use the `flagmark` forms.

## Result (`flagmark experiment result add|edit --file RESULT.json`)

For `add`, required: `id`, `run_id`, `name`. Optional: `value` (default `null`),
`artifact_id`, `locator`, `metadata`, and schema-0.2+ fields such as `metric_definition`.
For `edit`, only `id` is required: the supplied fields are merged into the existing result, so
omitted fields are preserved.

```json
{
  "id": "tuned-accuracy",
  "run_id": "run-tuned",
  "name": "test_accuracy",
  "value": 0.91,
  "artifact_id": "tuned-metrics",
  "locator": "/eval/accuracy"
}
```

`locator` is a JSON Pointer string for a `.json` artifact, or an object such as
`{"kind": "jsonl", "line": 1, "pointer": "/accuracy"}` (schema 0.3+) or
`{"kind": "csv-cell", "row": 2, "column": 1, "header": "accuracy"}` (schema 0.4+). A
structured locator object requires the matching schema version. On an older manifest, the
refusal names the route-neutral migration command to run, for example `migrate PATH --to 0.3`
for `jsonl` or `migrate PATH --to 0.4` for `csv-cell`, and repeats no raw validation text,
manifest content, paths or IDs. When a recognized structured locator object is present, that
schema hint takes precedence even if another field is also invalid; after migrating, the
remaining invalid field receives the generic `the edited manifest is not valid` refusal. From
schema 0.3 onward a locator needs `artifact_id`; 0.1/0.2 accept the legacy string form without
one. A targeted artifact without a recorded digest is a warning in 0.1/0.2 and a
`locator-no-digest` error from 0.3 onward. `remove --id ID` refuses while another result,
claim or relationship cites it.

## Evidence / claim (`flagmark experiment evidence add|edit --file CLAIM.json`)

For `add`, required: `id`, `claim`. Optional: `supports` (default `[]`), `contradicts`
(default `[]`), `source`, `metadata`. For `edit`, only `id` is required and supplied fields are
merged. IDs name results, artifacts, runs or other evidence in the same manifest.

```json
{
  "id": "claim-tuning-helps",
  "claim": "Tuning improves test accuracy over the baseline.",
  "supports": ["tuned-accuracy", "baseline-accuracy"],
  "contradicts": [],
  "source": "REPORT.md#C2"
}
```

## Claim-text correction plan (`flagmark experiment claim-correct --plan PLAN.json`)

`claim-correct` is available in the current source tree (proposed `0.2.0a3`, unpublished; not in
the published `0.2.0a2` package).

`claim-correct` reads one strict UTF-8 JSON object of at most 65,536 bytes from `--plan`, with
exactly these four keys and no others:

```json
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-tuning-helps",
  "expected_manifest_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "claim": "The complete replacement claim sentence, supplied by a human."
}
```

`format` is fixed, `claim_id` is the exact recorded claim ID and not a pattern, `claim` is the
complete human-supplied replacement text, and `expected_manifest_sha256` is a 64-hex SHA-256 of
the exact reviewed `runevidence.json` bytes (either hex case accepted and normalized to
lowercase). Compute it with `sha256sum experiment/runevidence.json` on Linux or
`Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json` in Windows PowerShell.
Plan files are opened non-blocking with an `fstat` regular-file check, so a symlink to a regular
file is accepted while non-regular targets, dangling or looping links, duplicate keys,
non-finite constants and over-cap files are refused. Preview is the default and writes nothing;
`--apply` is required for the single locked replacement and backup generation. See
[Deliberate claim-text correction](claim-review-and-assurance.md#deliberate-claim-text-correction)
for the exact output and refusal contract.

## Provenance-pin binding plan (`flagmark experiment pin-bind --plan PLAN.json`)

`pin-bind` is available in the current source tree (proposed `0.2.0a3`, unpublished; not in the
published `0.2.0a2` package).

`pin-bind` reads one strict UTF-8 JSON object of at most 65,536 bytes from `--plan`, with
exactly these five keys and no others:

```json
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "a98f402b4c0a1b07d98b2fb381eb3d9376f93948c267c392538ee43be439c42c"
}
```

`format` is fixed, `run_id`, `pin_name` and `artifact_id` are exact literal non-blank
identifiers, not patterns or paths, and `expected_manifest_sha256` is a 64-hex SHA-256 of the
exact reviewed `runevidence.json` bytes (either hex case accepted and normalized to
lowercase). Compute it with `sha256sum experiment/runevidence.json` on Linux or
`Get-FileHash -Algorithm SHA256 -Path .\experiment\runevidence.json` in Windows PowerShell,
and recompute it after every manifest change. The named artifact must already be recorded in
the manifest and its present bytes must match both its recorded digest and the declared pin
digest; the command never fetches a remote file, matches a filename, rewrites digests or adds
a field. Preview is the default and writes nothing; `--apply` is required for the single
locked metadata update, backup generation and atomic replacement, updating only that pin's
`artifact_id` while preserving every other metadata key, order, pin and reference. See
[Local provenance-pin binding](claim-review-and-assurance.md#local-provenance-pin-binding)
for the exact verification, output and refusal contract.

## Relationship (`flagmark experiment relationship add --file RELATIONSHIP.json`)

Required: `source`, `target`, `type`. Optional: `note`. Relationships have no ID; remove one by
its zero-based `--index` in the recorded array.

```json
{
  "source": "run-tuned",
  "target": "run-baseline",
  "type": "derived_from",
  "note": "same setup, lower learning rate"
}
```

`type` is one of the manifest relationship types (`supports`, `contradicts`, `derived_from`,
`reported_in`, `result_of`, `produced_by`, `input_to`). Workspace relationships have the
stricter rule: they refuse `supports`/`contradicts` because workspace claims are the only
claim-citation mechanism.

## Workspace claim (`flagmark workspace claim add|edit --file CLAIM.json`)

For `add`, required: `id`, `claim`. Optional: `supports`, `contradicts`, `source`,
`metadata`. For `edit`, only `id` is required and supplied fields are merged. A reference is
either `{"member": "exp-a", "id": "acc-a"}` or `{"claim": "another-workspace-claim"}`.

```json
{
  "id": "a-beats-b",
  "claim": "Method A beats B on the shared split.",
  "supports": [{"member": "exp-a", "id": "acc-a"}],
  "contradicts": [{"member": "exp-b", "id": "acc-b"}]
}
```

## Workspace relationship (`flagmark workspace relationship add --file RELATIONSHIP.json`)

Required: `id`, `type`, `source`, `target`. Optional: `note`. Source and target use the same
qualified `{"member": "id", "id": "local-id"}` or `{"claim": "workspace-claim-id"}` forms; a
claim reference is one key, not `{"claim", "id"}`.

```json
{
  "id": "a-and-b-share-data",
  "type": "derived_from",
  "source": {"member": "exp-b", "id": "run-b"},
  "target": {"member": "exp-a", "id": "run-a"}
}
```

## Editing and removal

- `add` refuses an ID that already exists; `edit` requires the ID to exist.
- `remove --id ID` refuses while another object cites it. Remove or edit the citing claim or
  relationship first.
- A link must use an endpoint kind its relationship allows: claims support or contradict
  results, artifacts or runs; `result_of` links a result to a run; `reported_in` links a result
  to an artifact; `produced_by` and `input_to` link an artifact to a run; `derived_from` links
  artifact-to-artifact or run-to-run.
- Every command takes the manifest/workspace stale-byte check; a concurrent edit is refused
  rather than overwritten. `--json` returns a machine-readable success or error document.

## Artifact metadata and removal (`flagmark experiment artifact edit|remove`)

Required: `id`. Editable fields: `kind`, `dataset_id`, `run_id`, `metadata`, `volatile`.
Supplied fields are merged; omitted fields are preserved.

```json
{
  "id": "tuned-metrics",
  "kind": "metrics",
  "dataset_id": "ds-shared"
}
```

`id`, `path`, `sha256`, `size_bytes`, `artifact_type` and `digest_format` are refused here:
identity, path and bytes belong to `add`/`rehash`, and directory format belongs to
`add --directory`. This is the CLI route for setting `dataset_id` on schema 0.2+.

`remove --id ARTIFACT_ID` untracks one artifact and leaves its file on disk. It refuses while
a result names it through `artifact_id`, a run condition selects it as the evaluation dataset
or model checkpoint, or a claim or relationship cites it. Remove or edit those references
first, then remove the artifact.

`remove --id ARTIFACT_ID --with-results` also removes every result whose `artifact_id` is the
artifact, in the same validated edit. It refuses if any of those results is cited by a claim or
relationship; conditions, claims or relationships naming the artifact itself always refuse.
The result IDs, names and values are not rewritten, and results on other artifacts are
preserved in order.


## TensorBoard locator byte refresh (`flagmark experiment rehash PATH ID --refresh-locators`)

On a schema 0.5 through 0.11 manifest, this verifies every recorded TensorBoard
locator from one protected read, using the scanner `validate` uses for that
schema, and updates only the artifact `sha256` and `size_bytes`. It handles all
nine kinds: scalar, string, histogram, image, audio, tensor, TF2 image, TF2
audio and TF2 histogram. Each is identified by `(tag, step, occurrence)`, plus
a zero-based `element` in `0..63` for TF2 image and audio, and occurrence counts
per artifact, per counting family and per exact `(tag, step)` in wire order.
Scalars keep the delivered tolerance comparison; the other eight kinds are
compared exactly, as `validate` compares them. Result values must already match;
record an intentional change with `result edit` first. Only explicit exact IDs
are accepted, and `--all`, volatile and directory targets are refused. A target
that also reads a `jsonl`, `csv-cell`, JSON-pointer or locator-less result is
refused with the fixed sentence `the artifact reads a <kind> result, which this
command does not refresh`; unrelated artifacts are accepted.

The manifest-wide cap is 10,000 eligible results, 16 MiB of tag UTF-8 bytes and
16 MiB of selected histogram JSON, checked before any event-file read. The
reader keeps its per-value limits, including 64 KiB of string text, 1,024
histogram buckets, 16 MiB per media payload, 1,000,000 tensor elements and 64
TF2 media elements. A digest change prints:

```text
<id>: accepted new event bytes; recorded TensorBoard locators are positional within their counting family, so a duplicate insertion or deletion can retarget an occurrence or a TF2 media element even when its value is unchanged
```

After the per-file lines, notes and claims, the command prints one per-kind
tally in a fixed order:

```text
  Checked 4 results: 3 tensorboard, 1 tensorboard-string
```

A dry run prints `Would check` instead, and only nonzero kinds appear.

## Rescanning beside authored files (`flagmark experiment rescan PATH`)

`rescan` merges new adapter observations into an existing manifest. It reads the
manifest, appends new runs, artifacts and results, and rewrites only an artifact
digest or an accepted result value. Evidence, relationships, run conditions,
run and artifact metadata, and every authored ID are carried through untouched.
The only removal option is `--prune-stale`, and it removes only a result no
claim or relationship cites.

What happens to what you authored:

- **Claims and relationships** always survive. A claim that cites a result the
  merge changed, found stale, or reported as an orphan, or an artifact that
  disappeared, is named in `claims_at_risk`. When `--prune-stale` would remove a
  cited result the merge refuses (`RESCAN_CITED_PRUNE`, exit 2, nothing written).
- **Conditions and run metadata** survive because recorded runs are never
  rewritten; a run is appended only when a new artifact or result needs it.
- **Results the adapter never compares** are kept and reported as
  `authored_preserved` with a reason: `no-locator`, `locator-string`,
  `foreign-locator` (another tool's locator), `not-event-file` (an event locator
  on a file the adapter did not parse), `no-artifact`, `unknown-artifact`,
  `excluded-path` (a file discovery legitimately does not yield) or
  `type-conflict`.
- **Results outside the selected surface** are `out_of_scope` with
  `kind-not-enabled` or `tag-not-selected`, and stay in the manifest.
- **Results on a file that disappeared** are `orphaned`; the artifact itself is
  `not_found`. Neither is pruned.

The report is the audit trail. It lists every entry by class with its `kind` and
`id`: `added`, `unchanged`, `changed_conflict`, `changed_digest_conflict`,
`changed_type_conflict`, `stale`, `out_of_scope`, `orphaned`,
`authored_preserved`, `not_found` and `skipped` (a path outside the ten
classes). `stale` and `refused_cited` name the claim ids that cite each stale
result, and a citation through a relationship is written `relationship:<index>`.
The report also carries `pruned`, the byte writes in `metrics.bytes_updated`,
the replaced values in `metrics.accepted_values`, `claims_at_risk` and advisory
`notes`. Each count equals its array length, so you can assert that a merge
touched only what you expected.

For a declared 0.5 to 0.11 manifest, `init --force` is the wrong tool: it
refuses. If you do force `init` over a schema 0.1 manifest that holds authored
data, it requires `--accept-loss`, prints the loss report first, and keeps the
previous manifest as the usual backup generation.

## Run (`flagmark experiment run PATH --add|--edit --file RUN.json`)

Required for `add`: `id`. Optional: `name`, `started_at` (ISO 8601), `params`, `metadata`,
and schema-0.2+ `conditions` (the same six children as the `conditions` command). `edit` merges
the supplied fields; `id` is immutable. `--remove --id RUN_ID` refuses while an artifact or
result names the run, a relationship uses it, or a claim cites it.

```json
{
  "id": "run-tuned",
  "name": "Tuned",
  "params": {"learning_rate": 0.01},
  "conditions": {"evaluation_split": "test", "source_revision": "9f2c1ab"}
}
```

For a complete worked example on public Celeste-RL files, including fixture generation,
batch authoring, intended metric changes and provenance assurance, see the
[Celeste-RL tutorial](tutorial-celeste-rl.md).

## Transactional batch authoring (`flagmark experiment author-batch PATH --file BATCH.json`)

`author-batch` adds multiple runs, existing-file artifacts, results, evidence claims and
relationships to an existing manifest in one atomic operation. It is strictly additive: it never
edits or removes an existing entry, never rehashes files, and refuses the whole batch if any item
is invalid. The command spelling is also available through `runevidence author-batch`; the
`flagmark experiment` form is recommended for new usage.

The batch input is one UTF-8 JSON object without duplicate object keys. Its only allowed
top-level keys are the optional `"format"` (which, when present, must be
`"runevidence-author-batch-v1"`) and the optional section lists `"runs"`, `"artifacts"`,
`"results"`, `"evidence"` and `"relationships"`. Each section must be a JSON array of objects.
Unknown top-level or entry keys are refused, as are duplicate IDs across the whole batch and
against the existing manifest.

```json
{
  "format": "runevidence-author-batch-v1",
  "runs": [
    {
      "id": "summary-run",
      "name": "Summary across four training lineages",
      "role": "analysis-summary",
      "analysis_summary": {
        "source_artifacts": ["results-summary"],
        "contributing_runs": ["train-a", "train-b"],
        "notes": "Median across the recorded training lineages."
      }
    }
  ],
  "artifacts": [
    {"id": "results-summary", "path": "results/summary.json", "kind": "metrics"}
  ],
  "results": [
    {
      "id": "median-loss",
      "run_id": "summary-run",
      "name": "median_loss",
      "value": 0.8709,
      "artifact_id": "results-summary",
      "locator": "/decision/median_drop"
    }
  ],
  "evidence": [
    {
      "id": "claim-median-loss",
      "claim": "The summary records median loss 0.8709.",
      "supports": ["median-loss"],
      "contradicts": [],
      "source": "results/summary.json"
    }
  ],
  "relationships": []
}
```

### Entry shapes, ordering and validation

- `runs` accepts `id`, optional `name`, `started_at`, `params`, `metadata`, `conditions` and the
  batch-only shorthand fields `role`, `analysis_summary` and `provenance_pins`. The shorthand is
  merged into `metadata` under `role`, `analysis_summary` and `provenance_pins`; a conflicting
  existing value under the same metadata key is refused. See "Analysis-summary metadata
  convention" below for the persistent shape.
- `artifacts` names files that already exist inside the experiment folder with `id`, `path`, and
  optional `kind`, `run_id` and `metadata`. The path must be a safe manifest-relative spelling
  with no absolute root, `..`, `.` or empty component. The command reads the file through the
  protected bounded reader, computes `sha256` and `size_bytes` itself, and refuses the manifest
  itself, the workspace document (`rungraph.json`) and their backups at the experiment root,
  missing or non-regular files, escaping or symlinked parents,
  directories, and files over the 50 MiB reader limit. Caller-supplied digest and size fields are
  not accepted; they are not in the allowed key set.
- `results` accepts `id`, `run_id`, `name`, optional `value`, `artifact_id`, `locator`, `metadata`
  and `metric_definition`. A non-null locator may be a JSON Pointer string (empty or starting
  with `/`) naming a `.json` artifact, an exact existing `jsonl` locator object
  `{"kind": "jsonl", "line": 1, "pointer": "/val"}` on manifest schema 0.3 through 0.11, or an
  exact existing `csv-cell` locator object
  `{"kind": "csv-cell", "row": 1, "column": 2, "header": "val_rmse"}` on manifest schema 0.4
  through 0.11. TensorBoard and every other structured locator object are refused with a fixed
  unsupported-kind message; `jsonl` on schema 0.1 or 0.2 is refused with the fixed
  `migrate PATH --to 0.3` hint and `csv-cell` on schema 0.1, 0.2 or 0.3 is refused with the
  fixed `migrate PATH --to 0.4` hint. Extra or missing locator fields, a non-integer or
  out-of-range `line`, `row` or `column`, an invalid JSON Pointer, and an empty or oversized
  `header` receive fixed redacted messages with no submitted payload.
  A `jsonl` result value must be a JSON scalar (`null`, boolean, integer, finite number or
  string). An omitted value behaves like `null` during verification (it matches only a selected
  null) and stays omitted when written. A `csv-cell` result value is required and must be an
  integer or finite number, not a boolean; string, boolean, null, omitted and container values
  are refused at normalisation. `artifact_id` is required with a non-null locator.
  The pointer must resolve to a single scalar equal to the recorded `value` (using FlagMark's
  normal value comparator) before anything is written. A `jsonl` locator is verified against a
  `.jsonl` source through the existing strict JSONL profile (BOM and CRLF accepted, bare CR,
  NUL, invalid UTF-8, malformed selected lines and cap violations refused), one protected read
  and one reader per artifact, and the shared checker comparator and selection rules. A
  `csv-cell` locator is verified against a `.csv` source through the existing strict CSV profile
  (BOM, LF and CRLF accepted, quoted commas/newlines and doubled quotes accepted, bare CR, NUL,
  invalid UTF-8, empty/duplicate headers, ragged or blank records, quote errors and the 50 MiB
  file, 1 MiB record, 64 KiB field, 1,024-column, 1,000,000-row and 10,000,000-cell caps
  refused), one protected read and one CSV profile per artifact, the shared row, column, header
  and numeric-cell selection order, and the shared numeric comparator. A batch that adds at
  least one new `csv-cell` result is refused before write when the candidate manifest would
  exceed the 10,000-entry or 16 MiB header-metadata csv-cell verification limit; a pointer-only
  or JSONL-only batch on an already-capped manifest keeps its existing behavior. When the
  artifact has a `run_id`, the result's `run_id` must match it. Existing artifacts re-verify
  that current bytes still match their recorded digest; a structured locator on a missing,
  directory, volatile or digestless existing artifact is refused, as is an extension mismatch
  or a source profile, selection or value mismatch. Refusals use fixed messages with safe IDs
  and a bounded locator display and echo no source line, cell or header content. New artifacts
  are read once and their digest and size come from that protected snapshot; JSON-pointer
  locator validation and messages are unchanged. Results on existing artifacts also verify that
  their current bytes still match the recorded digest unless volatile; a missing file is refused
  even without a locator, and a pointer on an existing artifact with no recorded digest is
  refused.
- `evidence` accepts the existing claim shape (`id`, `claim`, optional `supports`, `contradicts`,
  `source`, `metadata`). Every support/contradicts ID must exist in the final manifest after the
  batch is applied, and the existing link-kind rules are enforced.
- `relationships` accepts `source`, `target`, `type` and optional `note`, with the existing ID
  references and link-kind rules.

Sections are applied in the fixed dependency order `runs`, `artifacts`, `results`, `evidence`,
`relationships`; ID-bearing entries within each section are placed in sorted ID order and
relationships are sorted by `source`, `target`, `type`, then their canonical JSON, so an
absent note, `null` note and empty-string note sort deterministically and have distinct bytes. The resulting manifest is therefore
independent of JSON object-key order and input array order. New entries are appended after
existing entries, which keeps their original order untouched.

All cross-references are checked against the final intended manifest before the single atomic
replacement. The write uses the existing POSIX cooperative writer admission lock where supported,
the stale-byte check and staged replacement. A real apply writes the previous manifest as the
next `.bak` generation from the loaded snapshot before the replacement; if the replacement then
fails, the manifest is unchanged and that backup remains. A dry run takes no lock, creates no
backup and writes nothing; a real apply re-checks everything under the lock. The batch file is
capped at 4 MiB and 10,000 entries. Non-finite numbers and text that cannot be encoded as UTF-8
are refused. Nested JSON object keys are sorted canonically (including object-valued result
values) so output bytes do not depend on object-key order.

### Reruns, dry run and machine output

Repeating a batch whose entire requested state already exists is a no-op: exit `0`, no write and
no backup. Individual entries that already exist unchanged are counted in `unchanged`; an ID that
exists with different content or in another section is refused instead of overwritten. Equality is
JSON-type strict, so a boolean is not treated as equal to the number `1` or `0`, and `1` is not
`1.0`. An unchanged result that names an artifact is still re-verified against the current source
artifact before the batch is accepted (including a locator value check when it has a locator),
and a changed or missing source file is therefore a conflict refusal, never silently accepted.

`--dry-run` reports the proposed additions and counts and writes nothing. `--json` emits one stable
document:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": true,
  "dry_run": true,
  "written": false,
  "changed": {"runs": 7, "artifacts": 0, "results": 17, "evidence": 3, "relationships": 0},
  "unchanged": {"runs": 0, "artifacts": 5, "results": 0, "evidence": 0, "relationships": 0},
  "backup": null,
  "exit_code": 0
}
```

A refusal before the replacement emits `{"format": "runevidence-author-batch-v1", "ok": false,
"error": "...", "exit_code": 2}` and writes nothing. The batch validation catches (artifact
construction and final manifest validation) and the structured locator refusals (unsupported
kind, schema version, shape, source state, profile, selection and value comparison) use fixed
messages and repeat no raw validation text, pydantic details, manifest content, paths, source
line, cell or header content or unsafe or oversized candidate IDs. If the staged replacement
itself fails after the backup generation was written, the manifest is unchanged and the failure
object adds
`"backup": "PATH"` naming the saved previous manifest; the text form says the manifest was not
replaced and names the backup. The text form on success prints one proposed line per new entity,
`Wrote PATH`, the backup path when written, and `Next: flagmark experiment validate PATH`; exit
codes remain `0` for success/no-op/dry run and `2` for a refusal or failure.

## Analysis-summary metadata convention

An aggregate or analysis output is still stored as an existing `Run`, `Result` and `Artifact`
without a schema change. To distinguish it honestly from a training execution, new runs written
through batch authoring (or directly authored with the same metadata shape) may record:

```json
{
  "id": "summary-run",
  "name": "Summary across four training lineages",
  "metadata": {
    "role": "analysis-summary",
    "analysis_summary": {
      "source_artifacts": ["results-summary"],
      "contributing_runs": ["train-a", "train-b"],
      "notes": "Median across the recorded training lineages."
    },
    "provenance_pins": [
      {"name": "analysis_code_sha256", "sha256": "0123...64hex", "artifact_id": "analysis-script"}
    ]
  }
}
```

- `role: "analysis-summary"` marks the run as an analysis/aggregation record rather than a
  training execution. It does not manufacture missing training-run IDs or claim execution.
- `analysis_summary.source_artifacts` names the aggregate source artifacts in the manifest;
  `analysis_summary.contributing_runs` may list only run IDs actually recorded in the manifest,
  and may be omitted when the contributing runs are unknown or absent. `notes` is optional free
  text. Batch authoring validates these references and rejects malformed shorthand.
- Each summary metric remains an ordinary `Result` whose `artifact_id` and `locator` point to its
  aggregate source file; the run's `metadata` never replaces that locator evidence.
- `provenance_pins` is a list of declared upstream digest pins (`name`, 64-hex `sha256`, optional
  `artifact_id` naming a present manifest artifact, optional `notes`). A pin without an artifact
  ID, or whose named artifact is absent or unverified, is a declared claim only. Only a pin whose
  named artifact bytes are present, actually checked and equal to the declared digest is
  recorded-and-byte-verified; batch authoring validates the pin shape and that any named
  `artifact_id` exists.
