# FlagMark CLI reference

FlagMark's public command is `flagmark`. Its two explicit scopes delegate to the
existing command-line entry points with the same arguments, exit codes, JSON
output, streams and disk effects:

- `flagmark experiment <args...>` runs the `runevidence` command with the same arguments.
- `flagmark workspace <args...>` runs the `rungraph` command with the same arguments.

Availability: for experiment commands that print a legacy command hint, the
published `0.2.0a2` packages still use the legacy `runevidence` hint and
`Next:` spellings under both entry points, except that `author-batch` already
printed `Next: flagmark experiment validate` under both entry points, and
workspace commands have no `Next:` hint lines. In the current source tree
(proposed `0.2.0a3`, unpublished), human-readable hint lines printed by
`flagmark experiment ...` use `flagmark experiment ...` command spellings, and
a future workspace hint uses `flagmark workspace ...`. Only fixed literal command tokens in
enumerated human hints, Next lines, footers and error texts are re-rendered; paths and IDs are
not rewritten or re-quoted. Legacy `runevidence` and `rungraph` output stays
byte-identical to its historical text. Machine-readable JSON is unchanged on
both entry points: finding `hint` and report `note` fields keep the legacy
command names. Argparse usage and error messages still show `usage: runevidence`
or `usage: rungraph`, and scoped `--help` is byte-identical to the legacy help.

The legacy `runevidence` and `rungraph` commands remain supported. Every command
table below shows both the legacy form and the `flagmark` form. The scope is
always explicit: there is no combined `flagmark validate` or `flagmark report`
command and no automatic guess between an experiment folder and a workspace.

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence manifests retain their original filenames and formats for compatibility.

See [Migrating to FlagMark](migration-to-flagmark.md) for what stays identical and the clean-environment upgrade steps.

## Guided walkthrough

You need Python 3.10 or newer and a terminal. Commands are shown for
PowerShell (Windows) and bash (macOS/Linux) where they differ.

### 1. Install (2 minutes)

Install the published `0.2.0a2` alpha from PyPI with an explicit pin in a fresh virtual
environment:

```bash
python -m venv .venv
```

Activate the virtual environment (a private folder of packages for this project, so nothing leaks into your system Python):

```powershell
.venv\Scripts\Activate.ps1        # PowerShell
```
```bash
source .venv/bin/activate         # bash
```

Then install FlagMark and check it works:

```bash
pip install "flagmark==0.2.0a2"
flagmark --version
```

The pinned command prints `flagmark 0.2.0a2`. FlagMark is licensed under
[Apache-2.0](../LICENSE). Optional adapters are separate packages published on
PyPI at `0.2.0a2` as `flagmark-<tool>`. Install an adapter alongside the pinned core:

```bash
pip install "flagmark==0.2.0a2" "flagmark-mlflow==0.2.0a2"
```

See [Adapters](#adapters) for each package and its layout. There is deliberately no
`all-adapters` extra: install each adapter distribution with its own pin.

#### Optional: install from a source checkout

Use a repository checkout only if you want to read or change FlagMark's source. The checkout
stays supported. These commands use an editable install for development, so edits take effect
without reinstalling:

```bash
git clone https://github.com/shihaab453/flagmark.git flagmark
cd flagmark
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\Activate.ps1
pip install -e .
flagmark --version
```

If you only want the command from GitHub without cloning, install it directly:

```bash
pip install "git+https://github.com/shihaab453/flagmark.git"
```

From the repository root, install core and one adapter together:

```bash
pip install -e . -e ./packages/runevidence-mlflow
```

Or install core and every adapter from the checkout with the checked-in list:

```bash
pip install -r requirements-adapters.txt
```

The published packages and the checkout still include the legacy `runevidence` and `rungraph`
commands. The walkthrough below uses the legacy `runevidence` form; every command also accepts
`flagmark experiment ...`. The example folders under `examples/` live in the repository checkout,
so a pip-only install can use the demo archive from the README instead.

### 2. Inspect the example experiment (1 minute)

`examples/generic-experiment/` is a tiny fake experiment: a dataset, two runs
(`baseline`, `tuned`) each with a config, a placeholder model file and a
metrics file, and a short write-up making two claims.

```bash
runevidence inspect examples/generic-experiment
```

You get a summary of runs, artifacts, results and claims, ending with:

```
Findings:
OK: 0 errors, 0 warnings (exit 0)
```

Open `examples/generic-experiment/runevidence.json` alongside it. That file is
the whole idea: every artifact has a relative `path` and a `sha256`, every
result says which run produced it and where its value lives
(`"locator": "/eval/accuracy"` is a JSON Pointer into the metrics file), and
every claim lists the IDs that support it.

### 3. Break it on purpose (3 minutes)

Work on a copy so the example stays clean.

```powershell
# PowerShell
Copy-Item -Recurse examples\generic-experiment $env:TEMP\exp
Remove-Item $env:TEMP\exp\data\test.csv
(Get-Content $env:TEMP\exp\runs\tuned\metrics.json) -replace '1.0,', '0.75,' | Set-Content $env:TEMP\exp\runs\tuned\metrics.json
runevidence validate $env:TEMP\exp
```
```bash
# bash
cp -r examples/generic-experiment /tmp/exp
rm /tmp/exp/data/test.csv
sed -i.bak 's/"accuracy": 1.0/"accuracy": 0.75/' /tmp/exp/runs/tuned/metrics.json && rm /tmp/exp/runs/tuned/metrics.json.bak
runevidence validate /tmp/exp
```

Output (abridged):

```
ERROR missing-file [test-data]: Artifact 'test-data' is missing: 'data/test.csv' does not exist
ERROR hash-mismatch [tuned-metrics]: Artifact 'tuned-metrics' changed since it was recorded: sha256 33fa63b7a5ac... recorded, ... on disk.
ERROR result-value-mismatch [tuned-accuracy]: Result 'tuned-accuracy' (test_accuracy) records 1.0 but runs/tuned/metrics.json at /eval/accuracy contains 0.75
ERROR claim-at-risk [claim-tuned-perfect]: Claim 'claim-tuned-perfect' rests on evidence that is missing or changed: test-data, tuned-accuracy, tuned-metrics
      hint: Claim: 'The tuned run reaches 100% test accuracy.'
ERROR claim-at-risk [claim-tuning-helps]: ...
FAIL: 5 errors, 0 warnings (exit 1)
```

Read it top to bottom: root causes first (a file is gone, a file changed,
and the number you reported is no longer the number in the file), then their
consequences (which claims you can no longer back up). The missing test set
puts both claims at risk because both runs were evaluated on it.

### 4. Move the folder (1 minute)

Paths in the manifest are relative to the manifest's folder, so a moved,
zipped or emailed experiment still validates:

```bash
runevidence validate examples/generic-experiment     # from the repo root
cd examples && runevidence validate generic-experiment && cd ..   # from anywhere else
```

If someone writes an absolute path such as `C:/Users/me/exp/data/train.csv`,
FlagMark warns (`absolute-path`), and once the folder moves it reports the
file as missing **and** points at where it is now:
`hint: A file matching it exists at 'data/train.csv'; update the path to that.`
The same warning and relocation hint apply to that drive spelling in a
locator-less 0.1/0.2 manifest even on Linux: it is still read relative to the
manifest folder, never the current directory. An artifact named by a 0.3 or 0.4
locator is read through the protected snapshot instead, which reports
`missing-file` and never opens a lookalike file it was not told about.

### 5. Use it on your own folder (3 minutes)

```bash
runevidence init path/to/my-experiment --name "My experiment"
```

The built-in `generic` adapter hashes every file and turns each
`runs/<name>/` subfolder into a run (for Hydra's `outputs/` and `multirun/`
folders, use the [Hydra adapter](#adapters) instead). It does not guess which numbers or claims
matter. Add those yourself to the generated `runevidence.json`:

```json
"results": [
  {"id": "acc", "run_id": "run-a", "name": "accuracy", "value": 0.91,
   "artifact_id": "runs-a-metrics.json", "locator": "/accuracy"}
],
"evidence": [
  {"id": "claim-1", "claim": "Model A beats 0.9 accuracy.", "supports": ["acc"]}
]
```

Then `runevidence validate path/to/my-experiment`. Commit the manifest next to
your results; re-run validate before you publish anything.

### 6. When you change things on purpose

A failing check is not always a mistake. You retrained a model, wrote a new
report, or your training log carries a timestamp. Three commands record that
the change was intended, so you never hand-edit digests:

```bash
cd path/to/my-experiment

# You reran the "tuned" run: accept its new files (all files the run produced).
runevidence rehash . run-tuned --dry-run   # preview first
runevidence rehash . run-tuned

# Logs change on every run: check only that they exist, not their bytes.
runevidence rehash . "runs/*/train.log" --volatile

# A new file appeared: track it without re-running init.
runevidence add . REPORT.md --kind report
```

`rehash` targets can be artifact IDs, run IDs (every file that run produced),
file or folder paths, or globs over manifest paths (quote them; `*` also
crosses folders). It needs targets or `--all`, so nothing is accepted by
accident. It refuses (and writes nothing) if a target file is missing.

Each target must select the same artifacts under every interpretation that
matches. For example, if `report` is an artifact ID and also a folder holding
other tracked files, the command refuses it with an ambiguity error (exit 2).
Choose explicitly with `id:report`, `run:run-tuned`, `path:REPORT.md`,
`folder:report/` or `glob:runs/*/train.log`. Quote globs to keep the shell from
expanding them. `path:` selects exact file paths; `folder:` selects files
inside a folder. Paths and folders can be relative to the manifest or the
current folder. If those locations match different artifact sets, use an
absolute path. Multiple targets combine their selected sets, but each target
must be unambiguous on its own. Existing unambiguous targets keep working;
an ID starting with a reserved prefix needs `id:`, for example
`id:path:report` selects the artifact whose ID is `path:report`.

When a re-recorded file is the source of a result with a supported,
resolvable scalar JSON locator (`artifact_id` + `locator`) and that file's
digest changed, `rehash` also updates the recorded value from the file and
prints `old -> new`. This includes recording a digest again with
`--no-volatile` for a source that was volatile. Only JSON locators that
resolve to a single scalar are refreshed; other result metadata is not.
Results without a locator never refresh, whatever the file's bytes. It then
lists every claim that rests on what changed: **re-read those claims**, because
a claim like "tuned beats baseline" may no longer be true even though every
check now passes. Refresh requires the current digest to differ from the
recorded digest (or no digest to have been kept while volatile). A wrong
value next to an unchanged, hash-checked file stays an error.

Structured `jsonl`, `csv-cell`, `tensorboard` and TF2 media locators have no
general rehash refresh rule; TensorBoard locators are the one opt-in exception,
below. A manifest that contains them can still rehash any artifact those
locators do not read. An artifact read through any other structured locator is
refused with `LOCATOR_REFRESH_UNSUPPORTED`, because accepting its bytes while
keeping the recorded value would be a false pass; restore the file or
regenerate the manifest with the adapter.

Schema 0.5 through 0.11 TensorBoard locators have one opt-in exception:
`rehash PATH ID --refresh-locators` verifies every recorded locator against one
protected read, using the same schema-keyed scanner as `validate`, then updates
only the artifact digest and size. It handles all nine kinds: scalar, string,
histogram, image, audio, tensor, TF2 image, TF2 audio and TF2 histogram. Every
locator is identified by `(tag, step, occurrence)`, plus a zero-based `element`
in `0..63` for TF2 image and audio; occurrence counts per artifact, per counting
family and per exact `(tag, step)` in wire order. Scalars keep the delivered
tolerance comparison (float32 `1e-6`, float64 `1e-9`, `abs_tol 1e-12`, NaN
equals NaN). The other eight kinds are compared exactly, the same way `validate`
compares them: decoded string text, the full recorded object for histograms,
media, tensors and TF2 media, and the `kind` plus bucket list for TF2
histograms. The result values must already match; use `result edit` first for
an intentional value change. Only explicit exact IDs are accepted, and `--all`,
volatile and directory targets are refused. So is a target that also reads a
`jsonl`, `csv-cell`, JSON-pointer or locator-less result, because that value
would go unverified. Those refusals print the fixed sentence `the artifact
reads a <kind> result, which this command does not refresh`, naming the first
such result in manifest order. Unrelated artifacts are still accepted. After
the per-file lines, notes and claims, it prints one indented per-kind tally in
a fixed order, for example `Checked 4 results: 3 tensorboard, 1
tensorboard-string`; a dry run prints `Would check` instead, only nonzero kinds
appear, and both counts are singular at one.

**RE-10: MLflow metric summaries are verified and refreshed.** For MLflow
text metric results on schema 0.1/0.2, `validate` re-reads the summary through
the installed `mlflow` adapter and compares value, step and timestamp exactly;
a difference is `result-value-mismatch`. `rehash` refreshes a selected summary
from the bytes it accepts, and repairs a summary that already disagrees with an
unchanged file, so no `init --force` is needed. If no installed adapter claims
the result, `validate` reports `result-unverified` instead of passing silently.
A volatile metric file is not read: `validate` warns and `rehash` leaves the
summary alone; `--no-volatile` records the digest and refreshes it. Schemas
0.3–0.11 keep their existing `result-unverified` warning and are not refreshed
this way. See [MLflow metric summaries](adapters.md#mlflow-metric-summaries-re-10).

A **volatile** artifact (`"volatile": true`) is checked for existence only. No
digest is kept for it, so `validate` never reports its bytes as changed.
Result locators into volatile JSON files are still checked against their
recorded values and can put claims at risk. Deleting it is still an error. Mark files
volatile when you run `init` (`--volatile "*.log"`), when you `add` them, or
afterwards with `rehash --volatile`. Undo with `rehash --no-volatile`.
When a volatile source has a result with a locator, `rehash` leaves that
result value as it is and prints a note; results without a locator never
refresh. Use `--no-volatile` to record the current digest and, for supported
scalar JSON-located results, the current value.

`add` takes files or folders (a folder adds every file inside that is not
tracked yet). Paths are relative to where you run the command. If the
neighbouring files all belong to one run, the new file joins that run. Use
`--run RUN_ID` or `--no-run` to choose yourself.

`rehash` and `add` rewrite only the values they change in `runevidence.json`.
Other results, claims, links and field order are preserved. Indentation is normalized.
Both commands plan from one validated manifest snapshot and compare its exact
bytes with the on-disk manifest after staging a complete replacement. If the
manifest changed, they refuse the save (exit 2) and leave the competing edit
intact. Review the current manifest and retry. `migrate` likewise re-reads the
target immediately before creating its backup, and `conditions` uses the same
stale checks on its write path; `save_raw` checks the exact
bytes again. Where the host provides POSIX directory flock (`fcntl.flock`),
these five commands also take one non-blocking admission lock for the manifest
folder before they load it (and, for `init --force`, through the backup and the
save). A second FlagMark CLI writer refuses with exit `2` and
`ERROR (BUSY)` instead of waiting. There the lock is mandatory: if it cannot be
taken at all, the command refuses with exit `2` and `ERROR (LOCK_UNAVAILABLE)`
and writes nothing. Hosts without directory flock (for example Windows) are
outside this guarantee and keep the pre-retrofit unlocked writer behavior; they
are not serialized, and no Windows parity is claimed. This is cooperative
serialization, not compare-and-swap: editors, scripts, older FlagMark
versions and other writers do not take the lock, so they can still race between
the final comparison and replacement.
Commit before you run them if you want an easy undo.

For a worked example on a real training run (scikit-learn, two models, real
metrics), see `examples/dogfood-sklearn/` and its write-up in
[docs/dogfood-sklearn-20261025.md](dogfood-sklearn-20261025.md). Its
`model.pkl` files are pickles: FlagMark only hashes them, and you should
never unpickle files you did not create yourself.

A second worked example, `examples/dogfood-mlp-sweep/`, uses a different
layout: a preprocessing stage feeding a Hydra-style learning-rate sweep
(`multirun/<date>/<time>/<job>/`) with per-epoch checkpoints and one
diverged job. Write-up: [docs/dogfood-mlp-sweep-20261025.md](dogfood-mlp-sweep-20261025.md).

---


## Commands

| Command | What it does |
| --- | --- |
| `runevidence validate PATH` / `flagmark experiment validate PATH` | Run every check, print only problems. |
| `runevidence validate-batch --json MANIFEST...` / `flagmark experiment validate-batch --json MANIFEST...` | Validate several manifests in order and print a counts-only summary for each, plus an aggregate (`--strict`, `--redact-manifest-path`, `--directory-artifacts`). See [Batch summaries](#batch-summaries). |
| `runevidence inspect PATH` / `flagmark experiment inspect PATH` | Summarize the manifest, then run every check, also listing files the manifest does not track (`--markdown` for a shareable report). |
| `runevidence comparability BASELINE TARGET --baseline-result ID --target-result ID [--json]` / `flagmark experiment comparability BASELINE TARGET --baseline-result ID --target-result ID [--json]` | Experimental read-only comparison of five mandatory recorded conditions across two manifests (no artifact checks; exit `0` comparable, `1` different, `2` unavailable). `--preflight` is a text-only read-only readiness listing/pair check (no JSON; exit `0` list/ready, `1` not ready, `2` load/unknown/invalid). See [Comparability (verdict CLI experimental)](#comparability-verdict-cli-experimental). |
| `runevidence assess BASELINE TARGET --baseline-result ID --target-result ID [--json] [--directory-artifacts]` / `flagmark experiment assess BASELINE TARGET --baseline-result ID --target-result ID [--json] [--directory-artifacts]` | Read-only combined verdict: recorded-condition comparability, artifact integrity, and whether each selected result value was actually verified. Exit `0` permitted (all three), `1` not permitted, `2` load failure. |
| `runevidence init [PATH]` / `flagmark experiment init [PATH]` | Scan a folder and write a starter `runevidence.json` (`--adapter`, `--name`, `--id`, `--force`, `--accept-loss`, `--tags PATTERN`, `--include-strings`, `--include-histograms`, `--volatile GLOB`). With `--force`, the old manifest is kept as a backup, because a fresh scan does not carry over hand-written results and claims; replacing a manifest that holds authored data or does not parse requires `--accept-loss`, which binds the acknowledged snapshot to the write. See [Backups from `init --force`](#backups-from-init---force). |
| `runevidence migrate PATH --to 0.2\|0.3\|0.4\|0.5\|0.6\|0.7\|0.8\|0.9\|0.10\|0.11 [--dry-run] [--json]` / `flagmark experiment migrate PATH --to 0.2\|0.3\|0.4\|0.5\|0.6\|0.7\|0.8\|0.9\|0.10\|0.11 [--dry-run] [--json]` | Declare an existing valid manifest as the chosen schema without changing any recorded value. Exits `0` on success, no-op or dry run; `2` on refusal or failure. There is no inference and no downgrade. See [Migrating a manifest to 0.2](manifest-and-schemas.md#migrating-a-manifest-to-02), [Schema 0.4 CSV cell locators](manifest-and-schemas.md#schema-04-csv-cell-locators-slice-c) and [Schema 0.5 TensorBoard scalar locators](manifest-and-schemas.md#schema-05-tensorboard-scalar-locators-slice-d). |
| `runevidence conditions PATH --run RUN_ID [--patch FILE\|-] [--clear FIELD]... [--dry-run] [--json]` / `flagmark experiment conditions PATH --run RUN_ID [--patch FILE\|-] [--clear FIELD]... [--dry-run] [--json]` | Set or clear recorded run conditions on a schema 0.2 or later manifest from a local JSON patch; no condition values on the command line. Exits `0` on success, no-op or dry run; `2` on refusal or failure. See [Authoring run conditions](manifest-and-schemas.md#authoring-run-conditions). |
| `runevidence capture PATH --run RUN_ID [--dry-run] [--json]` / `flagmark experiment capture PATH --run RUN_ID [--dry-run] [--json]` | Record the run's git `HEAD` as `source_revision` and a small environment snapshot (Python, platform, machine, dirty state). Requires schema 0.2+ and a git repository. |
| `runevidence rehash PATH TARGET... \| --all` / `flagmark experiment rehash PATH TARGET... \| --all` | Accept intended changes: re-record digest and size, and re-read values only for supported, resolvable scalar JSON-located results in changed files (`--volatile`, `--no-volatile`, `--dry-run`). `--refresh-locators` on explicit exact IDs verifies all nine recorded schema-0.5 to 0.11 TensorBoard locator kinds with the schema's scanner and re-records only artifact bytes; values must already match. A target that also reads a `jsonl`, `csv-cell`, JSON-pointer or locator-less result is refused; unrelated artifacts are accepted. `--directory` re-records one exact directory artifact ID. |
| `runevidence add PATH FILE...` / `flagmark experiment add PATH FILE...` | Track new files or folders without re-running `init` (`--id`, `--kind`, `--run`, `--no-run`, `--volatile`, `--dry-run`). `add PATH DIR --directory --id ID` records one folder as a directory artifact. |
| `runevidence author-batch PATH --file BATCH.json [--dry-run] [--json]` / `flagmark experiment author-batch PATH --file BATCH.json [--dry-run] [--json]` | Transactionally add multiple runs, existing-file artifacts, results, claims and relationships from one strict JSON object. Reads artifacts through the protected bounded reader, validates JSON-pointer locators, existing `jsonl` locator objects on schema 0.3 through 0.11 and existing `csv-cell` locator objects on schema 0.4 through 0.11 (strict JSONL and CSV profiles, shared selection and value comparison, source digest checks and the candidate csv-cell manifest cap check for added csv-cell results; other structured locator kinds remain refused) and all final references before the one atomic write, saves a backup generation, refuses duplicate/conflicting IDs and leaves the manifest untouched on any failure; repeating the same batch is a no-op. Dry run writes nothing. See [Authoring JSON files](authoring-files.md#transactional-batch-authoring-flagmark-experiment-author-batch-path---file-batchjson). |
| `runevidence result add\|edit\|remove PATH --file RESULT\|--id ID [--dry-run] [--json]` / `flagmark experiment result add\|edit\|remove PATH --file RESULT\|--id ID [--dry-run] [--json]` | Add, edit or remove a recorded result. References must resolve; the edited manifest is validated and written atomically with a stale-byte check. |
| `runevidence pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]` / `flagmark experiment pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]` | Current source tree (proposed `0.2.0a3`, unpublished; not in published `0.2.0a2`). Opt-in local provenance-pin binding: preview attaching one existing recorded artifact to one declared `metadata.provenance_pins` entry after verifying the present bytes match both recorded and declared digests, or with explicit `--apply` take the writer admission lock where supported, verify a reviewed five-key plan bound to the exact manifest SHA-256, update only that pin's `artifact_id`, validate the candidate, reuse or create the next backup generation and perform one staged atomic replacement. Default preview and `--dry-run` take no lock, write nothing and create no backup; `--apply` and `--dry-run` are mutually exclusive grammar errors. Only target-artifact bytes are checked via the existing protected snapshot and check path; a wrong declared digest refuses `PIN_DIGEST_MISMATCH`, stale artifact bytes `ARTIFACT_STALE`, non-verifiable artifacts (including directory, volatile, digest-less, missing, unreadable or capped targets) `ARTIFACT_NOT_VERIFIABLE`, already-bound different IDs `ALREADY_BOUND` and malformed pins `INVALID_PIN`. Success JSON is `runevidence-provenance-pin-bind-v1` with `local_verification: "artifact_bytes_match_declared_pin_digest"`, `scientific_validity: "not_evaluated"` and honest `backup`/`backup_created` reporting; refusals use fixed redacted codes and exit `2`. Exit `0` or `2` only. See [Local provenance-pin binding](claim-review-and-assurance.md#local-provenance-pin-binding). |
| `runevidence evidence add\|edit\|remove PATH --file CLAIM\|--id ID [--dry-run] [--json]` / `flagmark experiment evidence add\|edit\|remove PATH --file CLAIM\|--id ID [--dry-run] [--json]` | Add, edit or remove a claim/evidence entry and its `supports`/`contradicts` IDs. |
| `runevidence claim-correct PATH --plan PLAN.json [--apply] [--dry-run] [--json]` / `flagmark experiment claim-correct PATH --plan PLAN.json [--apply] [--dry-run] [--json]` | Current source tree (proposed `0.2.0a3`, unpublished; not in published `0.2.0a2`). Opt-in deliberate claim-text correction: preview one human-supplied replacement claim text bound to the exact reviewed manifest SHA-256, or with explicit `--apply` take the folder admission lock where supported, verify the current manifest bytes, reuse existing evidence-edit validation, save or reuse the next backup generation and perform one staged atomic replacement. Default preview and `--dry-run` take no lock, write nothing and create no backup; `--apply` and `--dry-run` are mutually exclusive grammar errors. Reusing an applied plan without refreshing the expected digest refuses `STALE_MANIFEST`; a matching-digest no-op writes nothing. Success JSON is `runevidence-claim-correct-v1` with `human_review: "human_supplied_claim_text"`, `evidence_verification: "not_performed"`, `scientific_validity: "not_evaluated"` and `backup_created`; refusals use fixed redacted codes such as `INVALID_PLAN`, `STALE_MANIFEST`, `CLAIM_NOT_FOUND`, `AMBIGUOUS_CLAIM`, `INVALID_EDIT`, `BUSY`, `LOCK_UNAVAILABLE`, `BACKUP_FAILED` and `SAVE_FAILED`. Exit `0` or `2` only. See [Deliberate claim-text correction](claim-review-and-assurance.md#deliberate-claim-text-correction). |
| `runevidence relationship add\|remove PATH --file REL\|--index N [--dry-run] [--json]` / `flagmark experiment relationship add\|remove PATH --file REL\|--index N [--dry-run] [--json]` | Add or remove a recorded relationship. |
| `runevidence artifact edit\|remove PATH --file ARTIFACT\|--id ID [--dry-run] [--json]` / `flagmark experiment artifact edit\|remove PATH --file ARTIFACT\|--id ID [--dry-run] [--json]` | Edit recorded artifact metadata, or untrack an artifact whose file should no longer be recorded. Removal refuses while a result, condition selector, claim or relationship still names it. `--with-results` also removes the results whose `artifact_id` is that artifact in the same edit; it refuses if any of those results is cited. |
| `runevidence schema [-o FILE\|--output FILE]` / `flagmark experiment schema [-o FILE\|--output FILE]` | Print the 0.1 manifest JSON Schema (also committed at `schema/runevidence.schema.json`). The separate 0.2 schema is `schema/runevidence-0.2.schema.json`. |
| `runevidence db-export PATH --output FILE` / `flagmark experiment db-export PATH --output FILE` | Export one validated manifest to a derived SQLite query cache (`--force`, `--json`). A new path is created. JSON remains the authority. An existing authority document, a target that is not a regular file and a target that cannot be read are refused with exit `2`, with or without `--force`. An existing target is opened and may be read and parsed before the generic `already exists` refusal, so `--force` replaces only a readable, non-authority regular file. |
| `runevidence db-check PATH --db FILE` / `flagmark experiment db-check PATH --db FILE` | Compare a derived SQLite cache with the manifest snapshot (`--json`); exit 1 on drift. |
| `runevidence db-query --db FILE --sql SELECT` / `flagmark experiment db-query --db FILE --sql SELECT` | Run one read-only SELECT/WITH query against the derived cache (`--limit`, JSON); writes are refused. |
| `runevidence db-import --db FILE --output FILE` / `flagmark experiment db-import --db FILE --output FILE` | Rebuild a JSON manifest from a derived cache (`--force`, `--json`); the imported JSON is validated before writing. A new path is authored from the cache. A replaced output must be the document the cache was exported from, and the document rebuilt from the cache must be content-equal to it; otherwise the import refuses with a fixed message and writes nothing, so `--force` alone never authorizes replacement. A replaced output is kept as a new `.bak` generation verified equal to the replaced bytes, and the write takes the normal admission lock where supported. |
| `runevidence adapters` / `flagmark experiment adapters` | List installed adapters (`--json` for names, descriptions and modules). The optional packages are Hydra, MLflow, TensorBoard, Sacred, Keras, Lightning and W&B summary. Add `--diagnose [--json] [--adapter NAME]` (current source tree, proposed `0.2.0a3`, unpublished; not in published `0.2.0a2`) for read-only diagnosis of installed `runevidence.adapters` entry points: fixed text or one `runevidence-adapters-diagnosis-v1` JSON document with statuses `healthy`, `missing-dependency`, `import-failed`, `malformed-entry-point`, `invalid-adapter`, `built-in-conflict`, `duplicate-name` and `absent`; exit `0` all healthy, `1` any problem or selected absent, `2` for fixed `diagnose-required`, `invalid-adapter-name`, `too-many-entry-points` (256 cap) or `entry-point-enumeration-failed` errors; fixed envelopes, safe labels and no raw detail mode. Default output bytes and exits are unchanged; diagnosis imports plugins only at the same import boundary as normal discovery, writes nothing and never auto-installs. See [Diagnosing adapter discovery](adapters.md#diagnosing-adapter-discovery). |
| `runevidence adapter-tags PATH --adapter NAME [--json]` / `flagmark experiment adapter-tags PATH --adapter NAME [--json]` | Read-only scalar tag inventory for one folder: every distinct supported scalar tag with its entry count and a literal `init --tags` pattern. Prints one listing in text or `--json` in one `runevidence-adapter-tags-v1` document; never reads or writes a manifest, produces no schema or result, and does not assess claim validity. See the [TensorBoard guide](tensorboard-guide.md). |
| `runevidence rescan PATH [--adapter NAME] [--tags PATTERN]... [--include-strings] [--include-histograms] [--include-images] [--include-audio] [--include-tensors] [--include-tf2-media] [--include-tf2-histograms] [--accept-values] [--prune-stale] [--accept-digest] [--dry-run] [--json]` / `flagmark experiment rescan PATH [--adapter NAME] [--tags PATTERN]... [--include-strings] [--include-histograms] [--include-images] [--include-audio] [--include-tensors] [--include-tf2-media] [--include-tf2-histograms] [--accept-values] [--prune-stale] [--accept-digest] [--dry-run] [--json]` | Merge new observations into an existing schema 0.5 to 0.11 manifest without losing authored runs, results, claims or relationships: appended entries, refreshed digests, opt-in value acceptance, and uncited stale-result pruning, all under one writer lock and one atomic replacement. Every run reports ten classes plus `skipped` (`added`, `unchanged`, `changed`, digest and type conflicts, `stale`, `out_of_scope`, `orphaned`, `authored_preserved`, `not_found`); `--json` prints one `runevidence-rescan-v1` document whose counts equal its arrays. A changed artifact digest is refreshed when every result on it was compared; `--accept-digest` also accepts one that leaves a result uncompared. The `--include-*` flags must select the manifest's declared schema, and `--tags` narrows the comparison only: a result outside either selection is kept as out of scope instead of being dropped. A refusal exits `2` with one fixed line, nothing written and no backup; `--dry-run` reports the same plan without a lock, a backup or a write. No schema change and no migration. See [Resumed runs and rescan](tensorboard-guide.md#resumed-runs-and-rescan). |

### Analysis and review commands

These routes read recorded assertions only. They do not hash artifact bytes or re-read source
values; run `flagmark experiment validate` (or legacy `runevidence validate`) separately before
relying on the evidence. Every route below accepts `--json` unless noted, and exits `2` on a
load or usage failure.

| Command | What it does |
| --- | --- |
| `runevidence compare PATH --base RUN_ID --target RUN_ID` / `flagmark experiment compare PATH --base RUN_ID --target RUN_ID` | Compare recorded parameters and results of two runs in one manifest (no artifact checks; `--latest` compares the highest `<name> @ <step>` value per run). |
| `runevidence leaderboard PATH --metric NAME --direction max\|min` / `flagmark experiment leaderboard PATH --metric NAME --direction max\|min` | Rank runs by one recorded numeric metric; `--top` limits the list (1-1000); `--latest` ranks the highest `<name> @ <step>` value per run. |
| `runevidence matrix PATH` / `flagmark experiment matrix PATH` | Show recorded metrics side by side for selected runs (`--run`, `--metric`); `--latest` collapses `<name> @ <step>` names to one column. |
| `runevidence stats PATH` / `flagmark experiment stats PATH` | Per-metric row/missing/non-numeric/ambiguous counts plus min, max, mean, median and population standard deviation (`--metric`, `--latest`, `--text`, `--json`). |
| `runevidence run PATH --id RUN_ID` / `flagmark experiment run PATH --id RUN_ID` | Show one run's recorded results, artifacts and claims. Author one run with `--add`, `--edit`, `--remove` and `--file RUN.json` (with `--dry-run`/`--json`), merging only name, start time, params, metadata and conditions. |
| `runevidence runs PATH` / `flagmark experiment runs PATH` | List every recorded run with name, start time, params, conditions and per-run artifact/result counts (`--metadata`, `--summaries`, `--json`). |
| `runevidence claim PATH --id CLAIM_ID` / `flagmark experiment claim PATH --id CLAIM_ID` | Show one claim's recorded support and contradiction targets. |
| `runevidence lineage PATH --id CLAIM_ID` / `flagmark experiment lineage PATH --id CLAIM_ID` | Trace a claim's recorded upstream provenance, naming unresolved nodes and cycles. |
| `runevidence impact PATH --id OBJECT_ID` / `flagmark experiment impact PATH --id OBJECT_ID` | Find claims potentially affected by one recorded object, with the dependency path. |
| `runevidence coverage PATH` / `flagmark experiment coverage PATH` | Review structural claim support, contradictions and provenance gaps (`--only-flagged`). |
| `runevidence coverage-gate PATH [--flag NAME]...` / `flagmark experiment coverage-gate PATH [--flag NAME]...` | CI gate on selected structural coverage flags (`--flag` is repeatable; default: any flag); exit `1` when a selected flag is present. |
| `runevidence fingerprint PATH [--expect SHA256]` / `flagmark experiment fingerprint PATH [--expect SHA256]` | Hash normalized recorded assertions (not artifact contents); schema 0.1 uses `recorded-manifest-v1` and schema 0.2 uses `recorded-manifest-v2`. |
| `runevidence fingerprint-compare A B [--explain] [--show-notes]` / `flagmark experiment fingerprint-compare A B [--explain] [--show-notes]` | Check recorded semantic equality of two manifests of the same fingerprint format; exit `0` same, `1` different, `2` invalid. `--explain` lists the deterministic changes; `--show-notes` includes raw relationship notes and requires `--explain`. |
| `runevidence coverage-diff A B [--only-regressions]` / `flagmark experiment coverage-diff A B [--only-regressions]` | Compare structural claim review flags between two recorded manifests; `--only-regressions` shows new flags on surviving or newly added claims. |
| `runevidence review-diff A B [--only-new-flags]` / `flagmark experiment review-diff A B [--only-new-flags]` | Unify recorded claim impact and structural flag changes for review; `--only-new-flags` shows candidates introducing structural flags. |
| `runevidence impact-diff A B` / `flagmark experiment impact-diff A B` | Compare recorded snapshots and list the claims that need review. |
| `runevidence review-gate A B [--policy new-flags\|new-flags-or-removals\|any-review]` / `flagmark experiment review-gate A B [--policy new-flags\|new-flags-or-removals\|any-review]` | CI policy gate over recorded review changes; exit `1` when policy is violated. The default policy is `new-flags`. |
| `runevidence claim-review PATH [--before BEFORE] [--json] [--gate]` / `flagmark experiment claim-review PATH [--before BEFORE] [--json] [--gate]` | Read-only post-change claim review: checks current artifact integrity/source values and reports claims needing human text review with exact claim text, source, old/new result values, changed artifact digests and heuristic literal hints. `--before` supplies authoritative old/new recorded values; `--gate` exits `1` on outstanding review or failed integrity. See [Claim review and provenance assurance](claim-review-and-assurance.md). |
| `runevidence assurance PATH [--json]` / `flagmark experiment assurance PATH [--json]` | Read-only assurance summary categorising byte-verified present artifacts, verified locator values, declared-unverified provenance pins, analysis-summary metadata and unsupported/unknown upstream evidence. See [Claim review and provenance assurance](claim-review-and-assurance.md). |
| `runevidence assurance-gate PATH --policy POLICY [--policy POLICY ...] [--run RUN_ID ...]\|--result RESULT_ID ...\|--artifact ARTIFACT_ID ...\|--claim CLAIM_ID ...] [--json]` / `flagmark experiment assurance-gate PATH --policy POLICY [--policy POLICY ...] [--run RUN_ID ...]\|--result RESULT_ID ...\|--artifact ARTIFACT_ID ...\|--claim CLAIM_ID ...] [--json]` | Current source tree (proposed `0.2.0a3`, unpublished; not in published `0.2.0a2`). Opt-in read-only CI policy gate over the existing assurance categories. Fixed policies are `verified-results`, `verified-artifacts` and `verified-provenance-pins`; `--policy` is required and repeatable, and selectors are optional exact IDs from one family only. Exit `0` when every requested policy passes on non-empty selected rows with no manifest integrity errors; exit `1` for selected policy failures or a manifest integrity error; exit `2` when the gate cannot evaluate the request. `--json` emits `runevidence-assurance-gate-v1` or `runevidence-assurance-gate-error-v1`. See [Assurance policy gate](claim-review-and-assurance.md#assurance-policy-gate). |

Fingerprint formats are frozen per schema: see
[docs/fingerprint-formats.md](fingerprint-formats.md) for both algorithms,
the exact grammar, presence tags, caps, the stability contract and migration
notes.

### Workspace commands

`rungraph` reads a workspace root containing a `rungraph.json` and one or more experiment
folders. The workspace layer is version 0.1 and part of the alpha surface; the
[workspace guide](rungraph-workspace.md)
documents the document format, claim states and exit codes.

The bounded document read described in this section is delivered by
[docs/pre-cap-read-rfc.md](pre-cap-read-rfc.md):
the loader reads at most 16,777,217 bytes through the one seam and refuses an over-cap document at
that read.

| Command | What it does |
| --- | --- |
| `rungraph discover ROOT` / `flagmark workspace discover ROOT` | List every manifest under a root with stable or provisional member IDs (`--check`, `--directory-artifacts`, `--json`). Exit `2` on empty discovery, duplicates, nested members, unreadable manifests or limits. |
| `rungraph init ROOT` / `flagmark workspace init ROOT` | Write `rungraph.json` from discovery (`--id`, `--name`, `--force`, `--dry-run`, `--json`). Refuses an empty discovery or an invalid ID/name. The write-side cap in [docs/write-side-cap-rfc.md](write-side-cap-rfc.md) adds a 16 MiB document refusal (raw file bytes on load, canonical UTF-8 bytes on write) before the lock, backup or write, and refuses an over-cap `--dry-run` instead of printing a plan; a document `init` cannot encode, from any non-UTF-8 string in the document, such as a discovered path, a declared manifest filename (including one preserved under `--force`), the `--name` value, or the default directory basename, keeps the delivered dry-run plan and exit where the plan can be printed, which holds under the default stdout encoding (a strict UTF-8 stdout that cannot print a surrogate in the plan reports the delivered output-layer error with exit `1` instead, not a size refusal), while the real write raises that `UnicodeEncodeError` as a separate residual. `init` builds its document from discovery and carries no workspace metadata, so a 300-deep `set-workspace` metadata value is not an `init` case. A successful `--force` copy is kept if the subsequent write fails (a `copy2` failure can leave a partial `.bak`); an over-cap refusal happens before the copy and creates no new backup. An existing over-cap document blocks discovery, plain `init` and `--force`: `--force` exits `2` with `discovery: no manifests found`, plain `init` exits `2` with `init`/`discovery` and the loader text, and neither reports `exists`; move it aside and rerun `init`, then restore claims, relationships, and any custom id or name by hand. |
| `rungraph validate ROOT` / `flagmark workspace validate ROOT` | Validate every member and the workspace layer (`--strict`, `--directory-artifacts`, `--json`). Exit `1` on evidence errors or strict warnings, `2` on load or usage failure. |
| `rungraph graph ROOT` / `flagmark workspace graph ROOT` | Print the graph as JSON or DOT (`--format json\|dot`), optionally with recorded object data on JSON nodes (`--detail`), and fail on unresolved references with `--fail-on-unresolved`. |
| `rungraph report ROOT` / `flagmark workspace report ROOT` | Consolidated evidence, claim states and impact (`--baseline`, `--strict`, `--directory-artifacts`, `--json`, `--markdown`). |
| `rungraph db-export ROOT --output FILE` / `flagmark workspace db-export ROOT --output FILE` | Export a workspace to a derived SQLite cache (`--force`, `--json`). A new path is created. JSON remains the authority. An existing authority document, a target that is not a regular file and a target that cannot be read are refused with exit `2`, with or without `--force`. An existing target is opened and may be read and parsed before the generic `already exists` refusal, so `--force` replaces only a readable, non-authority regular file. |
| `rungraph db-check ROOT --db FILE` / `flagmark workspace db-check ROOT --db FILE` | Compare a workspace SQLite cache with the document (`--json`); exit 1 on drift. |
| `rungraph db-import --db FILE --output FILE` / `flagmark workspace db-import --db FILE --output FILE` | Rebuild a workspace JSON document from a cache (`--force`, `--json`); the result is validated before writing. A replaced output must be the workspace document the cache was exported from, and the document rebuilt from the cache must be content-equal to it; otherwise the import refuses with a fixed message and writes nothing. A replaced output is kept as a new `.bak` generation verified equal to the replaced bytes, and the write is locked. |
| `rungraph runs ROOT` / `flagmark workspace runs ROOT` | Recorded runs across members with params, conditions and per-run artifact/result counts (`--member`, `--metadata`, `--summaries`, `--json`). |
| `rungraph impact ROOT --from NODE` / `flagmark workspace impact ROOT --from NODE` | Claims affected by one node, with the dependency path; JSON output. Exit `2` for an unknown node. |
| `rungraph compare ROOT --metric NAME` / `flagmark workspace compare ROOT --metric NAME` | Recorded values for one metric across members with each pair's condition status (`--run`, `--latest`, `--text`, `--json`). |
| `rungraph matrix ROOT` / `flagmark workspace matrix ROOT` | Member-by-metric matrix of recorded values (`--latest`, `--text`, `--json`). |
| `rungraph leaderboard ROOT --metric NAME --direction max\|min` / `flagmark workspace leaderboard ROOT --metric NAME --direction max\|min` | Rank finite numeric values with ties sharing a rank (`--top`, `--latest`, `--text`, `--json`). |
| `rungraph stats ROOT` / `flagmark workspace stats ROOT` | Per-metric counts and distribution statistics: rows, numeric, missing, non-numeric, ambiguous, min, max, mean, median and population standard deviation (`--metric`, `--latest`, `--text`, `--json`). |
| `rungraph patch ROOT --file PATCH` / `flagmark workspace patch ROOT --file PATCH` | Apply an all-or-nothing `rungraph-patch` 0.1 document (`--expected-sha256`, `--dry-run`, `--json`). The write-side cap, designed in [docs/write-side-cap-rfc.md](write-side-cap-rfc.md), refuses a result over the 16 MiB write cap (canonical UTF-8 bytes) with the loader's message and exit `2`; the non-dry path keeps the in-cap stale check first, while a document over the cap at either patch read (the initial read or the under-lock read) is refused with the size text at that read, even when the patch would shrink the result below the cap, and `--dry-run` refuses an over-cap result instead of printing a plan. |
| `rungraph member add\|remove\|move\|rename ROOT ...` / `flagmark workspace member add\|remove\|move\|rename ROOT ...` | Edit membership without regenerating the document (`--id`, `--path`, `--manifest`, `--role`, `--new-id`, `--expected-sha256`, `--dry-run`, `--json`). |
| `rungraph claim add\|edit\|remove ROOT ...` / `flagmark workspace claim add\|edit\|remove ROOT ...` | Edit workspace claims (`--file`, `--id`, `--expected-sha256`, `--dry-run`, `--json`). |
| `rungraph relationship add\|remove ROOT ...` / `flagmark workspace relationship add\|remove ROOT ...` | Edit workspace relationships (`--file`, `--id`, `--expected-sha256`, `--dry-run`, `--json`). |

The write-side cap covers the `member`, `claim` and `relationship`
results as well as `init` and `patch`: a result over the 16 MiB write cap refuses with the loader's
message and exit `2`; `init` reports `command: "init"` with `error.code: "workspace"`, and `patch`,
`member`, `claim` and `relationship` report their command name with `error.code: "refused"`. A
`--dry-run` refuses an over-cap result instead of printing a plan. `init` can fail to encode any
non-UTF-8 string in the document, such as a discovered path, a declared manifest filename
(including one preserved under `--force`), the `--name` value, or the default directory basename,
and the authoring commands can fail to serialize or
encode a value such as 300-deep metadata or an escaped lone surrogate. For `init`, the unencodable
string keeps the delivered dry-run plan and exit under the default stdout encoding, and the real
write raises that `UnicodeEncodeError` as a separate residual; a plan that itself carries the
surrogate can fail to print on a strict UTF-8 stdout, which is the delivered output-layer error
with exit `1`, not a size refusal, and the cap adds no new error, text, code or exit for it. `init`
carries no workspace metadata, so the 300-deep
serialization case is not an `init` one. For the authoring commands, a value that fails to
serialize or encode keeps the delivered dry-run output and exit, and the real write raises that
`ValueError` or `UnicodeEncodeError` as a separate residual.

`PATH` can be the experiment folder or the manifest file. `validate` and
`inspect` accept `--json` (machine-readable) and `--strict` (warnings fail too).
With `--json`, either command also accepts `--redact-manifest-path`: the
report's `manifest` field and manifest-load finding `path` fields become
`"<redacted>"`. Recognized missing and unreadable manifest load errors also
use path-independent messages and hints. Without the flag, output is unchanged.
`--redact-manifest-path` is JSON-only (it requires `--json`); text output still
prints the manifest path in its header, as before. This does not sanitize the
whole report: other diagnostics, artifact paths, identifiers, adapter
diagnostics and exception contexts may still contain sensitive information.

`validate` and `inspect` also accept `--directory-artifacts`, an experimental
read-only opt-in for checking `artifact_type: "directory"` records with the
existing directory finding codes. It scans the recorded folder without writing
anything. On Linux it supports `ext4` only; another filesystem is reported as
`directory-unsafe` (`unsupported-filesystem`). Directory findings carry the
artifact ID and the recorded artifact path (the manifest text as written). A
recorded path that does not pass the strict relative portable-path profile is
rejected before scanning and may be echoed as written; that is user manifest
text, not the resolved scan root, which is never echoed. Directory diagnostics
never include the absolute scan root, `/proc` paths, member names, OS error
text, inode/device/mount IDs or a newly computed digest. Output is not
path-free: on top of directory findings, `inspect` keeps its existing
untracked-file findings, which may list member relative paths exactly as they
do without the flag, including after a failed directory scan; those are
existing `untracked-file` findings, not directory diagnostics. Without the
flag, a directory record is still reported as `not-a-file`. The flag is not
accepted by any authoring route, and it does not add directory writing or a
new command.

`validate --json --summary-only` prints only counts, for CI logs that should
not show finding details:

```json
{
  "summary_version": 1,
  "total_findings": 2,
  "by_severity": {"error": 1, "warning": 1},
  "by_code": {"missing-file": 1, "no-digest": 1},
  "exit_code": 1
}
```

Counts match the ordinary `validate --json` report, including manifest load
errors (exit `2`), and `exit_code` follows the same default and `--strict`
rules. Keys in `by_severity` and `by_code` are sorted; both list only
severities and codes that occurred (no zero counts), so a run with no
findings gives `{}` for each. Summary-only output omits dedicated
manifest-path and finding-detail fields (paths, messages, subjects and hints).
Its `by_code` and `by_severity` keys derive from finding code and severity
values, normally the declared enums; the summary helper does not independently
validate those values or sanitize arbitrary text within them.
`--redact-manifest-path` does not change the summary. `--summary-only` requires
`--json` and is accepted only by `validate`.

### Batch summaries

`validate-batch --json MANIFEST [MANIFEST ...]` checks each input in the
order given, one at a time, and prints the same counts-only summary that
`validate MANIFEST --json --summary-only` would print for it on its own
(`--directory-artifacts` applies the same opt-in to every input):

```json
{
  "batch_version": 1,
  "results": [
    {"manifest": "exp-a", "summary": {"summary_version": 1, "total_findings": 0,
      "by_severity": {}, "by_code": {}, "exit_code": 0}},
    {"manifest": "exp-b/runevidence.json", "summary": {"summary_version": 1,
      "total_findings": 1, "by_severity": {"error": 1},
      "by_code": {"manifest-not-found": 1}, "exit_code": 2}}
  ],
  "aggregate": {
    "total_manifests": 2,
    "total_findings": 1,
    "by_severity": {"error": 1},
    "by_code": {"manifest-not-found": 1},
    "exit_code": 2
  }
}
```

There is one result per input, so a repeated input is checked and listed
again. A manifest that is missing, unreadable or schema-invalid gets its exit
`2` summary and the batch continues with the next input. `manifest` echoes
the input as typed; with `--redact-manifest-path` it is `"<redacted>"`.
`aggregate` adds up every result: `by_severity` and `by_code` are sorted and
list only values that occurred. The process exits with the highest individual
exit code, which is also `aggregate.exit_code`. `--strict` applies to every
input. `--json` and at least one input are required. The batch prints no
finding details, runs no extra checks and writes nothing.

For schema validation findings, `issue_location` is a JSON Pointer when a
safe structural location is known, or `null` otherwise. For scalar union
branch errors it identifies the containing field, an ancestor of the branch
error. Schema validation messages use these safe locations and categories
instead of submitted identifiers, keys, or Pydantic error text. Their wording
has changed; consumers should use the code and structured fields rather than
parse messages. Manifest file paths and other diagnostics may still contain
sensitive information, so the complete output is not guaranteed private.

### Comparability (verdict CLI experimental)

```text
runevidence comparability BASELINE TARGET \
  --baseline-result ID --target-result ID [--json]
runevidence comparability BASELINE TARGET --preflight \
  [--baseline-result ID --target-result ID]
```

Schema 0.2, `migrate` and `conditions` are stable; this comparison verdict CLI
remains experimental. `--preflight` is a separate read-only readiness mode: it
loads both manifests, writes nothing and prints fixed text only. With no
selectors it lists both sides' result candidates in manifest order (20 per
side, then a fixed `N more not shown` line; duplicate-ID sides are shown as
`unavailable: DUPLICATE_ID` and still exit `0`). With both selectors it reports
exactly that pair using the bridge's own mapping/bounds and the core's own
validation/projection; exactly one selector is `INVALID_ARGUMENTS`. Readiness
requires all five mandatory dimensions to be `present` and usable (not
`recorded-unknown`, `missing`, ambiguous or conflicting), the dataset
attachment to be mappable and
the pair checks to pass (including `SAME_RUN_ID` and core `NUMBER_LIMIT`).
Exit `0` means the list worked or the pair is ready; `1` means not ready or a
bridge mapping/bound refusal; `2` means a load failure, unknown result ID or
invalid arguments. `--preflight --json` is a fixed text refusal. Result IDs
come only from the loaded manifests (a >1024-character ID is replaced by a
fixed placeholder and counted) and are never echoed from the command line. A
ready pair can still compare as `INSUFFICIENT_EVIDENCE` for a case/whitespace
difference; the preflight footer says so. Readiness does not establish matching
values, artifact integrity or a successful comparison, and does not assess
omitted candidates or pairwise compatibility.

Compares five mandatory recorded conditions (dataset identity and version,
evaluation split, metric definition and evaluation protocol) and four optional
ones (preprocessing, source revision, model checkpoint and environment) across
two manifests. Both operands are manifest files or folders. Both selectors are
exact result IDs; they are not trimmed or case-folded. No artifact file is
opened, hashed or validated, and no manifest is written. This is not artifact
integrity, causal equivalence, reproducibility, statistical equivalence or
scientific validation.

Privacy: read [the Stage 2 privacy and CLI
contract](comparability-stage2-privacy-cli-rfc.md)
before using real manifests. The command loads both complete manifests locally.
The comparison verdict output omits raw evidence values, IDs, names, paths,
hashes and metadata keys. The read-only preflight is the documented exception
for result IDs (see above); its error output stays ID-free. It reveals
condition presence, states, equality or difference, counts,
display-name difference and fixed rejection categories. Repeated comparisons
can reveal sensitive information, so treat output as sensitive. Trusted local
use only: this does not cover hostile Python objects, constructed or mutated
models, shared comparison services or cross-tenant use.

| Code | Meaning |
| --- | --- |
| `0` | `COMPARABLE_RECORDED_CONDITIONS`: all five mandatory recorded dimensions matched. |
| `1` | `NOT_COMPARABLE_RECORDED_CONDITIONS`: a mandatory recorded dimension differs. This is not an artifact-validation failure. |
| `2` | `INSUFFICIENT_EVIDENCE`, core-rejected input, manifest load failure, mapping failure, invalid arguments or internal error. Insufficient evidence can follow a completed evaluation. |

With `--json`, output is one versioned envelope (`format`,
`application_status`, `core`, `notice`); `core` is the frozen prototype
projection, unchanged. Validated outcomes that fail print exactly one fixed
application-error document; interpreter or resource failures outside the
validated outcome boundary (for example, process termination) may end without
that document. Parser diagnostics and submitted paths, IDs and tokens are never
echoed. For recognized invocations, `--json` is taken from the raw arguments,
so a grammar failure still prints a JSON error when requested. `--strict`,
`--redact-manifest-path` and `--summary-only` are not accepted.

> Experimental read-only CLI for a frozen prototype core. Preserved core
> integration flags are legacy core status, not current CLI availability.
> COMPARABLE_RECORDED_CONDITIONS means only that five mandatory recorded
> dimensions matched. It does not establish artifact integrity, causal
> equivalence, reproducibility, statistical equivalence or correct recording.
> Missing evidence, identical run-ID strings across manifests, unsupported
> shapes and bounds may prevent comparison. This is not production
> qualification.

### Evidence-aware comparison (`assess`)

```bash
runevidence assess BASELINE TARGET --baseline-result ID --target-result ID [--json]
```

`assess` runs the experimental comparability verdict on the selected result pair and the
ordinary evidence checks on both manifests. It reports three separate facts: whether the five
mandatory recorded conditions matched, whether each side's recorded files are intact, and
whether **each selected result value was actually verified against its source**. The
assessment is `PERMITTED` only when all three hold. Missing or changed artifacts, failed or
unsupported value checks, a selected result without a source locator (including legacy 0.1/0.2
results that are not verifiable MLflow summaries), and non-comparable conditions all make it
`NOT PERMITTED`.

The JSON document names `results.baseline` and `results.target` with a state of `verified`,
`unverified`, `failed` or `missing` and a fixed reason code; `values_verified` is true only
when both are `verified`. `failed` means a completed comparison found a different value;
unreadable, skipped, unusable or unsupported sources are `unverified`, never `failed`.
`conditions_error` names a closed comparability failure code when the conditions verdict is
unavailable, including `INSUFFICIENT_EVIDENCE` for ordinary missing evidence and
`INTERNAL_ERROR` for an unexpected internal failure. The text output prints the same three facts. A recorded-only comparison is still
available through `comparability`/`compare`; `assess` does not claim that a recorded value was
checked when it was not. The verdict is consistency evidence, not scientific truth or a fair
comparison.

### Exit codes

Exit codes are how scripts and CI (automated checks that run on a push to main
and on every pull request) know whether something passed without reading the
text.

| Code | Meaning |
| --- | --- |
| `0` | No errors. Warnings may exist unless `--strict`. |
| `1` | The evidence has problems: errors, or warnings under `--strict`. |
| `2` | The check could not produce a pass/difference decision, either because it could not run or because a completed check returned an unavailable or inconclusive result: manifest missing, not valid JSON, or does not match the schema; bad arguments; `init` refused to overwrite, or could not write its backup or the new manifest (the old manifest is left as it was); `rehash` or `add` could not make the change (nothing was written; the `--directory` forms can exit `2` after a backup or a completed replacement, with a phase-specific line saying so); `migrate` refused the migration or could not write the migrated manifest (this command did not replace the manifest; another writer may have changed it); `conditions` refused the update or could not write the updated manifest (the manifest was not replaced; a completed backup may remain, and another writer may have changed it); `rescan` refused the merge, or could not write the merged manifest after its backup (the manifest was not replaced; a completed backup may remain, and another writer may have changed it); on a host with POSIX directory flock, a built-in writer found the folder admission lock held by another FlagMark writer (`BUSY`), or the mandatory lock could not be taken (`LOCK_UNAVAILABLE`); nothing was written in either case. |

For `comparability`, exit `2` includes `INSUFFICIENT_EVIDENCE` after a completed
evaluation, core-rejected input, manifest load or mapping failures, internal
errors and invalid arguments. It is not only a failure to check.

`validate`, `inspect` and `adapters` never write anything. `schema -o FILE`
writes the schema to that file. `init`, `migrate`, `conditions`, `rehash`,
`add` and `rescan` write the manifest; `init --force`, `migrate`, `conditions`
and a real `rescan` also keep the previous manifest as a backup.

### Backups from `init --force`

Every forced `init` keeps the manifest it is about to replace as a new
backup generation next to it: `runevidence.json.bak` first, then
`runevidence.json.bak.2`, `runevidence.json.bak.3`, and so on. The highest
number is the newest. An existing backup is never overwritten, and
FlagMark never deletes backups, so repeated runs cannot destroy the only
copy of a hand-edited manifest. Delete old generations yourself when you no
longer need them. The newest backup is reused only when it is a regular file,
not the manifest or an alias of it, with identical bytes; otherwise the next
generation is created.

If `runevidence.json` is a symbolic link, `init --force` backs up the bytes the
link currently names as `runevidence.json.bak` next to the link and replaces the
link itself with the new manifest. The link target and its folder are never
written.

The schema-0.2+ refusal messages say to move the manifest aside before
re-initializing. Move it **outside** the experiment folder, or rename it to the
canonical backup names `runevidence.json.bak`, `runevidence.json.bak.2`, and so
on: a copy with any other name inside the folder is ordinary content and will
be hashed as an artifact by the next `init`. For a declared 0.5 to 0.11
manifest, `rescan` is the route that adds new observations without rewriting
the file, and `migrate` changes only the declared version.

Replacing a manifest that still holds data needs `--accept-loss`. This gate
applies to a schema 0.1 manifest and to a file that does not parse; a manifest
that declares schema 0.2 to 0.11 keeps its existing refusal above. `init
--force` still overwrites, but it first builds a loss report: every old
result, claim and relationship, each artifact it would drop (by path) or
rename (by ID), each dropped run, and every edited `name`/`params`/`metadata`,
`run_id`/`kind`/`metadata`, `volatile` flag and project field. Without
`--accept-loss` it prints that report and exits `2` before any backup, so a
refused `--force` leaves the folder byte-identical. A manifest that does not
parse is reported by its byte count and sha256 and also needs the flag. An
empty manifest, one with no runs, artifacts, results, evidence or
relationships and no project description or tags, proceeds as before.
`--accept-loss` without `--force` is a usage error.

With `--accept-loss`, `init` backs up, replaces the file and prints the same
loss lines as warnings, so you can copy back anything you still need. The
acknowledgement is bound to the snapshot it describes: `init` reads the old
bytes once, computes the report from them, and the replacement re-checks those
bytes before `os.replace`, so a concurrent change is refused instead of
replacing bytes you never saw.

The backup is written and read back before the manifest is touched, and the
new manifest is staged beside the old one before replacing it. If either
step fails, `init` exits 2 and the existing manifest is left as it was; a
partly written backup is removed. Backups at the experiment root are never
tracked as artifacts or reported as untracked files. To restore one, copy
it over `runevidence.json`. `migrate` uses the same backup generation and reuse
scheme; see [Migrating a manifest to 0.2](manifest-and-schemas.md#migrating-a-manifest-to-02).


## What it checks

| Code | Severity | Meaning |
| --- | --- | --- |
| `missing-file` | error | Artifact path does not exist (with a hint if the file seems to have moved). |
| `not-a-file` | error | Path is a folder, not a file. |
| `hash-mismatch` | error | File bytes differ from the recorded sha256. |
| `size-mismatch` | error | Recorded size differs, with a matching digest or with no recorded digest. Emitted once per artifact. |
| `path-escapes-root` | error | Path leaves the experiment folder (`../`). |
| `absolute-path` | warning | Path will break when the folder moves. |
| `non-posix-path` | warning | Backslashes; use `/` so it works on every OS. |
| `path-case-mismatch` | warning | Only resolves because this filesystem ignores case. |
| `no-digest` | warning | No sha256 recorded, so changes cannot be detected. Record one with `rehash`, or mark the file `volatile` if that is intended. |
| `untracked-file` | info | In the folder but not in the manifest (`inspect` only). |
| `duplicate-id` | error | Same ID used twice. |
| `dangling-reference` | error | A link points at an ID that does not exist. |
| `invalid-relationship` | error | A link joins the wrong kinds (e.g. a run "produced by" an artifact). |
| `condition-reference-missing` | error | A run condition selector names an artifact that is not in the manifest. |
| `condition-reference-wrong-kind` | error | A run condition selector names an artifact whose kind is not the expected dataset/checkpoint kind. |
| `condition-reference-unsupported` | error | A run condition selector names a directory artifact, which comparison does not support. |
| `condition-reference-not-consumed` | error | A run condition selector's artifact has no `input_to` relationship to that run. |
| `conflicting-provenance` | error / warning | One file or result attributed to two runs; or a result read from another run's file. |
| `conflicting-evidence` | error | A claim both supports and contradicts the same thing; or one run reports two values for one metric. |
| `derivation-cycle` | error | `derived_from` loops. The search is iterative, so long valid chains (tested with 5,000 steps) are checked instead of crashing. |
| `unsupported-claim` | warning / error | A claim cites nothing; or none of its citations are valid. |
| `claim-at-risk` | error | A claim depends on a result, file or run input that is missing or changed. Lineage is followed upstream (`derived_from`, `input_to`, producing runs), so raw data two steps back counts; indirect causes are shown as `id (via ...)`. |
| `result-value-mismatch` | error | Recorded value differs from the value at its locator in the file. Numbers match within a small tolerance (relative 1e-9); an integer too large to convert to a float is compared exactly instead. `NaN` matches `NaN`, so a diverged run can be recorded faithfully. |
| `result-unverifiable` | warning | A legacy 0.1/0.2 locator cannot be checked (not JSON, cannot be parsed, not found, no artifact). |
| `locator-kind-mismatch` | error | A 0.3/0.4 locator targets the wrong artifact extension (`string` needs `.json`, `jsonl` needs `.jsonl`, `csv-cell` needs `.csv`). |
| `locator-mismatch` | error | A 0.3 line/pointer or a 0.4 row/column/header is blank, out of range, or absent. For `csv-cell`, a selected header must match the parsed header at that column. |
| `locator-unreadable` | error | The protected read failed (permission or other errno), or the snapshot/selected value does not satisfy the strict profile (encoding, duplicate keys, overflow, CSV dialect, caps, parse). |
| `locator-unreadable` (csv-cell cap) | error | A 0.4 manifest exceeds the csv-cell eligibility limits (10,000 `csv-cell` results or 16 MiB of `header` metadata). One finding per eligible artifact; no cell is read. |
| `locator-unsupported-value` | error | A 0.3 or 0.4 locator resolves to an array or object, not a scalar; or a 0.4 `csv-cell` result records a string, boolean or null instead of a number. |
| `artifact-changed` | error | The protected snapshot identity changed before or during the read, or a parent component was no longer the verified directory. |
| `locator-no-digest` | error | A result locates a value in an artifact with no recorded sha256. |
| `locator-unverified` | error | A result locates a value in a volatile artifact. |
| `result-unverified` | warning | A 0.3 or 0.4 result has no locator, so its value was not checked. |
| `claim-unverified` | warning | A claim cites only 0.3 or 0.4 results with no locator. |
| `locator-verifier-unavailable` | error | Defensive code for an unimplemented locator kind; `jsonl` and `csv-cell` are implemented. |

Directory findings appear only with `validate --directory-artifacts` or
`inspect --directory-artifacts`:

| Code | Severity | Meaning |
| --- | --- | --- |
| `missing-directory` / `not-a-directory` | error | The recorded directory root is absent or names a file. |
| `directory-hash-mismatch` / `directory-size-mismatch` | error | The recorded directory digest or size changed. |
| `directory-no-digest` | warning | No directory digest is recorded, so changes cannot be detected. |
| `directory-unsafe` | error | The root or a member breaks the scanner policy, including an unsupported platform or filesystem. |
| `directory-unreadable` / `directory-unstable` / `directory-limit-exceeded` / `directory-path-collision` | error | The scan could not read a stable, bounded tree. |
| `directory-locator-unsupported` | error | A result uses a locator on a directory artifact. |

### Recording a directory (`add --directory` / `rehash --directory`)

These two text-only forms record one folder as one `artifact_type: "directory"`
record. They are available on Linux with a release-qualified `ext4` manifest
folder; another platform or filesystem is refused before scanning. The forms
are `add PATH DIR --directory --id ID [--kind KIND] [--run RUN | --no-run]
[--dry-run]` and `rehash PATH ID --directory [--dry-run]`. Exactly one folder
and one explicit ID are required for add; rehash takes exactly one exact
directory artifact ID (bare or `id:`) and refuses `--all`, selectors, globs and
`--volatile`. No `--json` and no digest/size/metadata override exist.

`DIR` is interpreted lexically against the current working directory, without
resolving symbolic links, and must stay inside the manifest folder. An absolute
`DIR` is accepted only when that lexical path is inside. This deliberately fails
closed for a symlinked alias of the manifest folder or a symlinked directory
inside it: use the resolved/canonical path or a relative path instead. There is
no manifest-relative fallback.

A real write takes the manifest-folder admission lock, loads and checks the
manifest under it, runs the metadata/source-durability preflight, a first
native scan, a checked rebuild second scan, a private staging cell, one fresh
backup generation, an atomic replacement and a parent `fsync`. `--dry-run` takes
no lock, creates no cell/backup/temp, performs no source/parent `fsync`, requires
only read access and prints the would-be digest and member count (plus the
old and new size for `rehash`). Real and dry-run refusals both use the same
fixed reason lines; the legacy manifest-load report is never used here, so a
missing, unreadable or invalid manifest prints no path, `strerror` or parser
message. A
`rehash --directory` with an unchanged digest writes nothing. An add success
line prints the recorded artifact path, digest, member count and size; a rehash
success line prints the old and new digest/size and the member count but no
artifact path. Both print the manifest path, any backup path and the next-step
`flagmark experiment validate PATH --directory-artifacts` under `flagmark`
(legacy `runevidence validate PATH --directory-artifacts` under `runevidence`).
This is guarded
publication, not compare-and-swap: editors, scripts and other nonparticipating
writers are not locked out, the tree is not frozen, and the tree can change
between the last scan and replacement. No Windows/macOS, ACL, batch, tree-freeze
or CAS guarantee is claimed. See `docs/directory-authoring-s4-rfc.md`.


## FlagMark workspaces

`rungraph` composes several `runevidence.json` manifests into one project-level view.
It never rewrites a member manifest; the authoring commands write the workspace document
`rungraph.json`.

```bash
rungraph discover path/to/project
rungraph init path/to/project --id study --name "Study"
rungraph validate path/to/project
rungraph report path/to/project
rungraph runs path/to/project
rungraph impact path/to/project --from artifact:prov-experiments-a#test-data
rungraph compare path/to/project --metric accuracy
```

`rungraph.json` names the members and may carry cross-member claims and relationships. `discover`
and `init` derive each member ID from its path and print it, so a member at `experiments/a` is
`prov-experiments-a` and the example above uses that ID. A member's
optional `manifest` filename is used for loading, checking, graphing and comparison, and member
folders may not be symlinked or resolve outside the workspace. A member that cannot be re-read,
or whose manifest changed after it loaded, is an error, not a silent pass: every claim that
depends on it becomes `at-risk` and the command exits `1`.
`examples/workspace-study/` is a two-member workspace with a cross-member claim. See
[docs/rungraph-workspace.md](rungraph-workspace.md)
for the document, claim states, graph, impact, comparison and limits.


## Adapters

FlagMark has a built-in `generic` adapter and optional adapter packages for
Hydra, MLflow, TensorBoard, Sacred, Keras, Lightning and W&B summary folders.
See [the adapter guide](adapters.md) for each adapter's data layout, install
command, recording rules, caps and limits, and for how to write an adapter for
another tool. The TensorBoard surface is covered in the
[TensorBoard guide](tensorboard-guide.md); the schema details are in
[the manifest and schema reference](manifest-and-schemas.md). Examples live
under `examples/` for `lightning-logs`, `keras-history`, `sacred-file-store`,
`hydra-sweep`, `mlflow-file-store`, `tensorboard-scalars` and `wandb-summary`.

## Development

```bash
pip install -e ".[dev]" -e ./packages/runevidence-hydra -e ./packages/runevidence-mlflow -e ./packages/runevidence-sacred -e ./packages/runevidence-keras -e ./packages/runevidence-lightning
python -m pytest
```

Tests run offline in a few seconds. Contributions are welcome: see
[CONTRIBUTING.md](../CONTRIBUTING.md).

## Related reference

- [Release notes for 0.2.0a2](release-notes-0.2.0a2.md)
- [Migrating to FlagMark](migration-to-flagmark.md)
- [Manifest and schema reference](manifest-and-schemas.md)
- [Limits, platform behaviour and machine-readable output](limits-and-platform.md)
- [Adapter guide](adapters.md)
- [TensorBoard guide](tensorboard-guide.md)
- [Workspace guide](rungraph-workspace.md)
- [Fingerprint formats](fingerprint-formats.md)
