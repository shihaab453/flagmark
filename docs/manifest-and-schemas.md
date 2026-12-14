# Manifest and schema reference

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence manifests retain their original filenames and formats for compatibility.

## The manifest

| Section | Holds | Key fields |
| --- | --- | --- |
| `project` | What the folder is about | `id`, `name`, `description`, `tags` |
| `runs` | Executions of any kind | `id`, `name`, `started_at`, `params` |
| `artifacts` | Files on disk | `id`, `path` (relative, forward slashes), `sha256`, `size_bytes`, `volatile` (existence only), `kind`, `run_id` (producer) |
| `results` | Named values a run produced | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator` (JSON Pointer, or a 0.3/0.4/0.5 structured locator) |
| `evidence` | Claims in plain words | `id`, `claim`, `supports`, `contradicts`, `source` |
| `relationships` | Extra typed edges | `source`, `target`, `type`: `produced_by`, `input_to`, `result_of`, `reported_in`, `derived_from`, `supports`, `contradicts` |

All IDs share one namespace. Unknown fields are rejected (so a typo like
`sha265` is caught); put anything custom in `metadata` (every entity) or
`params` (runs). The full contract is `schema/runevidence.schema.json`.

### Schema 0.2

Schema 0.2 is stable: later changes may not change the accepted manifest
interpretation, the documented outcomes or the authoring/refusal behavior
without a new schema version and an explicit migration. The comparison verdict
CLI remains experimental. Schema 0.1 is the default and existing behavior is
unchanged. A manifest opts
into 0.2 only with `"schema_version": "0.2"`; an omitted version means 0.1, a
0.1 manifest rejects every 0.2-only key (including one set to `null`), and
future versions are rejected. The new optional fields are `conditions` on runs
(split, protocol, dataset and checkpoint selectors, source revision and
environment), `metric_definition` on results and `dataset_id` on artifacts.
The two published schemas are `schema/runevidence.schema.json` (0.1, what
`runevidence schema` prints) and `schema/runevidence-0.2.schema.json` (0.2).

`validate` and `inspect` report sanitized selector-reference findings
(`condition-reference-missing`, `-wrong-kind`, `-unsupported` and
`-not-consumed`) for every declared selector, including runs you do not
compare. See `examples/comparability-recorded-0.2/` for a worked example and
[docs/comparability-schema-0.2.md](comparability-schema-0.2.md)
for the field, reference and comparison rules. `init` and the adapters still
write 0.1, and nothing infers 0.2 from field presence. To opt in, run
`runevidence migrate PATH --to 0.2` before adding any first-class 0.2 field
(or change `schema_version` by hand for an unusual layout): a 0.2-only key in a
0.1 manifest is a schema error. `init --force` refuses a declared 0.2
manifest before backup or save; move it aside, run `init`, then migrate and
reapply the first-class values. Treat migrated 0.2 manifests as hand-authored
for `artifact.dataset_id` and `result.metric_definition`; `run.conditions` can
be authored with the `conditions` command or by hand. See the
[executable authoring example](comparability-authoring-example.md) for the
full migrate, hand-edit, validate, preflight and compare sequence.

### Schema 0.3 verified locators (slice B)

Schema 0.3 supports verified string JSON pointers and structured JSONL object
locators. A targeted artifact is read once through a protected snapshot shared
by the file check and every locator; the parent path is walked one component at
a time with no-follow directory descriptors, and the strict JSONL and
whole-document JSON profiles reject invalid encodings, duplicates, overflow and
excessive nesting. `validate`/`inspect` report fixed locator codes, and an
absent locator in 0.3 is `result-unverified` (warning). CSV/`csv-cell` is not
part of slice B; schema 0.4 adds it (see below). Schemas 0.1 and 0.2 are
unchanged. See [docs/schema-0.3-locators.md](schema-0.3-locators.md).

Only artifacts named by a 0.3, 0.4 or 0.5 locator use the protected snapshot. All other
artifacts, including every artifact in a 0.1 or 0.2 manifest, are hashed with an
ordinary open that follows symbolic links after a separate containment check,
so a concurrent swap of a parent directory can make validate hash, and report
the digest and size of, a file outside the folder.

### Schema 0.4 CSV cell locators (slice C)

Schema 0.4 is an explicit opt-in that adds one locator kind, `csv-cell`, to the
0.3 string and `jsonl` forms. A result can locate one numeric cell in a `.csv`
artifact:

```json
{
  "id": "rmse",
  "run_id": "tuned",
  "name": "val_rmse",
  "value": 0.5,
  "artifact_id": "metrics",
  "locator": {"kind": "csv-cell", "row": 41, "column": 4, "header": "val_rmse"}
}
```

`row` is one-based over data records (row 1 is the first record after the
header; the header is never selectable), `column` is one-based over the parsed
header, and `header` is the required exact parsed-header assertion at that
column (`1` to `65,536` code points; at most `65,536` UTF-8 bytes at runtime).
`kind` and extension must agree: `csv-cell` needs a `.csv` path, case
insensitively. Any non-null 0.4 locator requires `artifact_id`. Unknown kinds,
bad ranges, an empty header, a lone surrogate, and a non-string/non-object
locator are `schema-invalid` load refusals (exit `2`).

The verifier is strict and POSIX-first: a comma-only RFC 4180-derived profile
with no sniffing, parsed records, LF/CRLF terminators (a bare CR is refused
anywhere), quoted-field rules, no blank-boundary or ragged records, UTF-8 with
one leading BOM stripped, and an ASCII-only numeric grammar. It never uses the
stdlib `csv` module, never splits on Unicode line boundaries, and reads the
artifact once through the slice-B protected snapshot. Structural caps are per
artifact: 50 MiB file, 1 MiB record, 64 KiB field, 1,024 columns, 1,000,000 data
rows and 10,000,000 cells. Two eligibility caps are per manifest and counted
without reading files: 10,000 `csv-cell` results and 16 MiB of total `header`
metadata; a capped manifest emits one `locator-unreadable` cap finding per
eligible artifact, marks it broken, and reads no cell. Outcomes reuse the
existing locator codes (`locator-kind-mismatch`, `locator-mismatch`,
`locator-unreadable`, `locator-unsupported-value`,
`result-value-mismatch`) plus `directory-locator-unsupported`,
`result-unverified` (warning), `claim-unverified` and `claim-at-risk`.

Human output shows a csv-cell as `csv-cell:<row>,<column>` and never the
recorded header; `--json` keeps the structured locator including `header`. A
finding never includes cell text, header text, raw row text, OS error text or
parser exception text. 0.3 human output is byte-identical. Use
`runevidence migrate PATH --to 0.4` to opt in: 0.1/0.2 sources run the
manifest-only locator precheck before any write
(`LOCATOR_MIGRATION_UNSUPPORTED`), and 0.3 sources get a version-only bump.
There is no downgrade (`DOWNGRADE_UNSUPPORTED`). A 0.4-capable `init --force`
refuses an existing 0.4 manifest before writing (`INIT_0_4_REFUSAL`); a
pre-0.4 binary does not know 0.4 and instead backs it up and replaces it with
0.1, so keep 0.4 manifests away from older builds. The `schema` command still
prints 0.1; the 0.4 schema is `schema/runevidence-0.4.schema.json`. Schemas
0.1/0.2/0.3 are unchanged and 0.3 still refuses `csv-cell`. See
[docs/schema-0.4-csv-cell.md](schema-0.4-csv-cell.md).

### Schema 0.5 TensorBoard scalar locators (slice D)

Schema 0.5 is an explicit opt-in that adds one locator kind, `tensorboard`, to
the 0.3/0.4 string, `jsonl` and `csv-cell` forms. A result locates one numeric
scalar in a `.tfevents` artifact:

```json
{
  "id": "val_loss",
  "run_id": "tuned",
  "name": "validation loss",
  "value": 0.25,
  "artifact_id": "events",
  "locator": {"kind": "tensorboard", "tag": "loss/val", "step": 40, "occurrence": 0}
}
```

`tag` is the exact event tag (1 to 4,096 code points and at most 4,096 UTF-8
bytes; no normalization or glob), `step` is a signed 64-bit integer (an absent
on-disk step is `0`), and `occurrence` is required: the zero-based position
among supported scalars with that exact `(tag, step)` in file order. `kind`
must match the artifact: `tensorboard` needs a basename containing
`.tfevents`, case-insensitively. Any non-null 0.5 locator requires
`artifact_id`. Unknown kinds, bad ranges, an empty tag, a lone surrogate, and
a non-string/non-object locator are `schema-invalid` load refusals (exit `2`).

The verifier is dependency-free and strict: TFRecord framing with masked
CRC32C, a bounded protobuf subset (wire types 0/1/2/5, oneof/last-wins/merge
semantics), rank-0 or rank-1[1] `DT_FLOAT`/`DT_DOUBLE` scalars in `tensor_content`
or `float_val`/`double_val` form plus legacy `simple_value`, and a 16 MiB cap
on the merged `summary` payload of one Event. Structural caps are per kind: a
50 MiB file for JSON/JSONL/CSV and 128 MiB for TensorBoard, each verifier
keeping its own cap on a shared snapshot. Two eligibility caps are per
manifest and counted without reading files: 10,000 `tensorboard` results and
16 MiB of tag metadata, independent of the csv-cell caps. A capped kind emits
one `locator-unreadable` cap finding per eligible artifact, marks the artifact
broken, and reads no scalar for that kind; other kinds on the same artifact
still verify.

Human output shows a tensorboard locator as
`tensorboard:step=<step>,occurrence=<n>` and never the recorded tag; `--json`
keeps the structured locator including `tag`. A finding never includes the
tag, a scalar value, protobuf/CRC text or OS error text. Use
`runevidence migrate PATH --to 0.5` to opt in: 0.3/0.4 sources get a
version-only bump, 0.1/0.2 sources run the manifest-only locator precheck
before any write (`LOCATOR_MIGRATION_UNSUPPORTED`), and 0.5 → 0.4/0.3/0.2 is
`DOWNGRADE_UNSUPPORTED`. A 0.5-capable `init --force` refuses an existing 0.5
manifest before writing (`INIT_0_5_REFUSAL`); a pre-0.5 binary backs it up and
replaces it with 0.1, so keep 0.5 manifests away from older builds. The
optional `packages/runevidence-tensorboard` adapter turns event files into
one run per directory, one artifact per file and one result per selected
scalar, with fixed `tb-` ids and conditional result names; `init --tags`
filters tags with a bounded glob, and an event artifact cannot be
`--volatile`. The
`schema` command still prints 0.1; the 0.5 schema is
`schema/runevidence-0.5.schema.json`. Schemas 0.1-0.4 are unchanged and 0.4
remains byte-frozen. See
[docs/schema-0.5-tensorboard.md](schema-0.5-tensorboard.md).

Schema 0.6 adds opt-in TensorBoard **string tensors** (`init --include-strings`):
scalar-shaped `DT_STRING` summaries become `tensorboard-string` results with
exact comparison, per-artifact occurrence and a 64 KiB/value cap. 0.5 stays
frozen; see [docs/schema-0.6-tensorboard-strings.md](schema-0.6-tensorboard-strings.md).

Schema 0.7 adds opt-in legacy TensorBoard **histograms**
(`init --include-histograms`): structured `HistogramValue` results with exact
comparison, per-artifact occurrence and a 1,024-bucket cap. See
[docs/schema-0.7-tensorboard-histograms.md](schema-0.7-tensorboard-histograms.md).

Schema 0.8 adds opt-in legacy TensorBoard **media references**
(`init --include-images`, `init --include-audio`): digest-only `ImageValue` and
`AudioValue` results for PNG images and RIFF/WAVE audio, with exact
re-verification against the event file and compact display. See
[docs/schema-0.8-tensorboard-media.md](schema-0.8-tensorboard-media.md).


Schema 0.10 adds opt-in **TF2 image and audio summaries**
(`init --include-tf2-media`): `tf.summary.image`/`tf.summary.audio` string
tensors become digest references with a per-payload `element` index. See
[docs/schema-0.10-tf2-media.md](schema-0.10-tf2-media.md).

Schema 0.11 adds opt-in **TF2 `[k,3]` histograms** (`init --include-tf2-histograms`):
`tf.summary.histogram` writes a float64 tensor of `[left, right, count]` rows, recorded as
structured `tf2-histogram` values with a `tensorboard-tf2-histogram` locator. A `DT_FLOAT`
`[k,3]` tensor, or a `[k,3]` double without the flag, keeps the plain-tensor behavior.
See [docs/schema-0.11-tf2-histograms.md](schema-0.11-tf2-histograms.md).

Schema 0.9 adds opt-in **numeric tensor digests** (`init --include-tensors`):
canonical `TensorValue` results for float32/float64/int32/int64 arrays, with exact
re-verification and compact display. See
[docs/schema-0.9-tensorboard-tensors.md](schema-0.9-tensorboard-tensors.md).

### TensorBoard: the complete surface

One page covers every TensorBoard slice, the flags that select each schema, what
is recorded, verification, caps and deliberate limits:
[docs/tensorboard-guide.md](tensorboard-guide.md).

### Migrating a manifest to 0.2

| Command | Supported targets |
| --- | --- |
| `runevidence migrate PATH --to 0.2\|0.3\|0.4\|0.5\|0.6\|0.7\|0.8\|0.9\|0.10\|0.11 [--dry-run] [--json]` / `flagmark experiment migrate PATH --to 0.2\|0.3\|0.4\|0.5\|0.6\|0.7\|0.8\|0.9\|0.10\|0.11 [--dry-run] [--json]` | Every declared schema from 0.2 to 0.11. |

```bash
runevidence migrate PATH --to 0.2 [--dry-run] [--json]
```

`migrate` declares an existing valid manifest as 0.2. It is a stable authoring
path. It is explicit: nothing infers 0.2 from field presence, and `--to 0.2`,
`--to 0.3` and `--to 0.4` are the only supported targets (this section covers
0.2; 0.4 adds csv-cell and is described above).
The only value it changes is the top-level `schema_version`, which is written
first; every other decoded value, type, presence and object-key order is
preserved, apart from the canonical writer's normalization of number spelling
and formatting (for example `1e2` becomes `100.0`, an underflowing value stays
`0.0`, a float `-0.0` keeps its sign, and indentation is normalized). The
original bytes survive only in the backup generation.

On a real run, `migrate` creates `runevidence.json.bak` (then `.bak.2`,
`.bak.3`, ...; the highest number is newest) next to the manifest and never
overwrites or deletes an earlier generation. A new backup is created with the
manifest's POSIX permission bits, narrowed by the process umask; ACLs,
ownership and extended attributes are not copied or verified. The newest
generation is reused only when it is a regular non-symlink file, not the
manifest or an alias of it, with identical bytes and POSIX permission bits no
wider than the manifest's; otherwise the next generation is created. A dry
run still loads, proves preservation and performs the stale read, but writes
nothing and does not enumerate backups. A manifest that already declares the
requested target is a successful no-op (exit `0`, no backup, no write).

`init --force` refuses a manifest that declares schema 0.2, 0.3 or 0.4, valid
or not, before adapter discovery, backup or save; nothing is written. It prints
a fixed value-free message telling you to move the manifest aside, run `init`,
then `migrate --to 0.2` (or `--to 0.3` / `--to 0.4`) and reapply the
first-class values from the moved file.
A manifest whose raw JSON does not parse keeps the older backup-then-regenerate
path, because no 0.2/0.3/0.4 declaration can be read from it. A pre-0.4 binary
does not recognize 0.4 and therefore backs the manifest up and replaces it with
0.1; that older-build behavior is a documented limitation, not a 0.4 refusal.

Exit `0` means the manifest was migrated, would be migrated, or already
declared the requested target version (`--to 0.2`, `--to 0.3` or `--to 0.4`).
Exit `2` means this command did not replace the manifest; another writer may
have changed it, a source locator made 0.3 or 0.4 unsafe, or the requested
change was a downgrade. Output names one closed code:
`RESERVED_PATH`, `MANIFEST_LOAD_FAILED`, `SERIALIZATION_FAILED`,
`READ_FAILED`, `STALE_MANIFEST`, `WRITE_FAILED`,
`LOCATOR_MIGRATION_UNSUPPORTED`, `DOWNGRADE_UNSUPPORTED`, `INTERNAL_ERROR`, or
the CLI-level `INVALID_ARGUMENTS` / `UNSUPPORTED_TARGET`. Text output may show
the resolved manifest and backup paths; `--json` output is path-free and
contains no IDs, values or hashes.

An empty 0.2 manifest is only a compatibility declaration, not comparability
readiness, and it verifies no artifact. The mandatory order is:

1. `runevidence init` (or an adapter) writes a 0.1 manifest.
2. `runevidence migrate PATH --to 0.2`.
3. Author `run.conditions` with `runevidence conditions` (or by hand), then
   hand-add `artifact.dataset_id` and `result.metric_definition`.

Adding a 0.2-only field while the manifest still declares 0.1 is a schema
error. A reader that only understands 0.1 rejects every 0.2 manifest, even an
empty one. `migrate` reads no artifact, calls no adapter and uses no network
or environment state.

### Capturing source and environment

```bash
runevidence capture path/to/experiment --run run-tuned
```

`capture` records `HEAD` and whether the tree is dirty, plus Python, platform and machine
names, in the run's `conditions`. It never reads environment variables or credentials. A
folder that is not a git repository, a schema 0.1 manifest and an unknown run are refused with
nothing written; `--dry-run` prints the plan. Re-capturing merges the environment keys and
overwrites `source_revision`.

### Authoring results, claims and relationships

```bash
runevidence result add path/to/experiment --file result.json
runevidence evidence add path/to/experiment --file claim.json
runevidence relationship add path/to/experiment --file relationship.json
runevidence artifact edit path/to/experiment --file artifact.json
runevidence artifact remove path/to/experiment --id tuned-metrics
runevidence artifact remove path/to/experiment --id tuned-metrics --with-results
```

Each command loads one validated manifest, applies one JSON object, checks that every
referenced run/artifact/result/claim exists and that each link uses an endpoint kind its
relationship allows (for example, a claim cannot support another claim), validates the whole
edited manifest and writes it atomically with a stale-byte check. `--dry-run` prints the plan and writes nothing; a refusal
writes nothing. Removing a result, claim or artifact needs `--id`; removing a relationship needs its
zero-based `--index` in the recorded `relationships` array. Removing an artifact untracks it
but leaves the file on disk, and it refuses while a result, condition selector, claim or
relationship still names it. `artifact remove --with-results` removes the artifact and every
result whose `artifact_id` is that artifact in one edit; it refuses if any of those results is
cited by a claim or relationship. Conditions, claims or relationships naming the artifact
always refuse. The input shapes are listed in
[Authoring JSON files](authoring-files.md).

### Authoring run conditions

```bash
runevidence conditions PATH --run RUN_ID [--patch FILE|-] [--clear FIELD]... [--dry-run] [--json]
```

`conditions` is a stable authoring path. It sets or clears the six
`runs[i].conditions` children on a manifest that already declares schema 0.2 or later
(0.2-0.11);
run `migrate` first. A 0.1 target is
refused with instructions to migrate, and nothing is changed automatically. The
patch is one strict JSON object from a local file or `-`
for stdin; condition values never appear on the command line. At least one of
`--patch` or `--clear` is required. `--patch ./-` names a file called `-`; only
the exact token `-` means stdin.

Patch keys are exactly the six children: `evaluation_split`,
`evaluation_protocol`, `evaluation_dataset_artifact_id`,
`model_checkpoint_artifact_id`, `source_revision` and `environment`:

```json
{
  "evaluation_split": "test",
  "evaluation_dataset_artifact_id": "test-data",
  "source_revision": "9f2c1ab"
}
```

```bash
runevidence conditions path/to/experiment --run baseline-run \
  --patch conditions.json --dry-run
```

- An absent patch key changes nothing; a present key sets that child.
- `null` records an explicit UNKNOWN for `evaluation_split`,
  `evaluation_protocol`, `source_revision` and `environment`. It is invalid
  for either selector and for a nested `evaluation_protocol.version`;
  `evaluation_protocol: {}` is invalid too.
- `environment` must be a non-empty JSON object or `null`. `environment: {}`
  is refused even though the schema accepts it, because comparison rejects an
  empty environment.
- `--clear FIELD` removes that child and restores the legacy fallback. If all
  six children are absent after an operation, the `conditions` key itself is
  removed; `conditions: null` is never written. A clear of an absent child
  from an existing `conditions: {}` removes the empty parent and counts as a
  change.
- A selector must name an existing, non-directory artifact of the right kind
  (`dataset` or `checkpoint`) attached to the selected run by an `input_to`
  relationship. The command never synthesizes an edge, never falls back to
  legacy selection and reads no artifact bytes.

Every supplied value is bounded before writing:

| Bound | Limit |
| --- | --- |
| Patch raw bytes, file or stdin | 65,536 bytes |
| Container depth, including the root patch object | 9 levels |
| String values and object keys | 1,024 characters |
| `environment` container depth, including its root | 8 levels |
| `environment` compact JSON | 16,384 bytes |
| `environment` value | non-empty object |
| Integer magnitude | 9,007,199,254,740,991 |
| Float magnitude | 1e100 |
| Every supplied object or array width | 128 members |
| Nodes in each supplied value's subtree | 4,096 |

Strings and keys must be UTF-8-encodable. These limits apply to each
patch-supplied value; the comparison core's total input bytes and node count
across all dimensions and both sides remain comparison-time concerns. See
[RFC section 3.3](comparability-stage3d3-conditions-rfc.md#33-bounds)
and
[RFC section 5.3](comparability-stage3d3-conditions-rfc.md#53-comparison-time-bounds-at-authoring).

For a changed edit, `--dry-run` also performs the stale read; a no-op dry run
returns before it. It writes nothing. A real changed run creates or reuses one
`.bak` generation before replacing the manifest. The command performs no
inference and reads no artifact, repository, network or environment state. It
does not run `validate`, `inspect` or `comparability`, does not verify artifact
identity or reproducibility, and does not make a run comparable; use those
commands as the review path. Exit `0` means written, no-op or dry run; exit `2`
means refused or failed. Text output may show the resolved manifest and backup
paths; `--json` is path-free and value-free; its success document may repeat
only the supplied run ID and field names.

