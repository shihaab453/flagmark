<img src="https://raw.githubusercontent.com/shihaab453/flagmark/main/assets/icon.svg" width="64" height="64" alt="">

# FlagMark

[![CI](https://github.com/shihaab453/flagmark/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shihaab453/flagmark/actions/workflows/ci.yml?query=branch%3Amain)

**Verify the evidence behind your research.**

FlagMark checks whether the recorded evidence in an ML experiment folder still
holds. It reads a small manifest (`runevidence.json`) next to your files and
verifies offline that recorded artifacts exist with the same bytes, recorded
metric values still match their JSON, CSV or TensorBoard sources, and claims
rest on evidence that is present and unchanged. It works with any ML stack
because it only looks at files: it never trains, launches jobs, phones home or
loads model weights.

## See it catch a mismatch

Install the pinned core first ([Install](#install)), then download the small
example archive, validate it, change one recorded metric, and validate again.
The archive works with a pip-only install and needs no repository checkout:

```bash
curl -L -o /tmp/flagmark-demo.tar.gz \
  https://github.com/shihaab453/flagmark/releases/download/v0.2.0a1/flagmark-demo-0.2.0a1.tar.gz
tar -xzf /tmp/flagmark-demo.tar.gz -C /tmp
flagmark experiment validate /tmp/flagmark-example
```

Output:

```text
Checking /tmp/flagmark-example/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Change the tuned run's recorded accuracy from `1.0` to `0.75`, then rerun the
same command:

```bash
python -c 'from pathlib import Path; p = Path("/tmp/flagmark-example/runs/tuned/metrics.json"); p.write_text(p.read_text().replace("\"accuracy\": 1.0", "\"accuracy\": 0.75"))'
flagmark experiment validate /tmp/flagmark-example
```

Output (captured from the published `0.2.0a1` package):

```text
Checking /tmp/flagmark-example/runevidence.json
ERROR hash-mismatch [tuned-metrics]: Artifact 'tuned-metrics' changed since it was recorded: sha256 33fa63b7a5ac... recorded, faa3e97e6acf... on disk. Size also changed: 76 -> 77 bytes.
      hint: If the change is intended, accept it with `runevidence rehash <folder> tuned-metrics`; otherwise restore the original file.
ERROR result-value-mismatch [tuned-accuracy]: Result 'tuned-accuracy' (test_accuracy) records 1.0 but runs/tuned/metrics.json at /eval/accuracy contains 0.75
ERROR claim-at-risk [claim-tuned-perfect]: Claim 'claim-tuned-perfect' rests on evidence that is missing or changed: tuned-accuracy, tuned-metrics
      hint: Claim: 'The tuned run reaches 100% test accuracy.'
ERROR claim-at-risk [claim-tuning-helps]: Claim 'claim-tuning-helps' rests on evidence that is missing or changed: tuned-accuracy, tuned-metrics
      hint: Claim: 'Tuning improves accuracy over the baseline.'
FAIL: 4 errors, 0 warnings (exit 1)
```

The capture above is from the published `0.2.0a1` package. The published
`0.2.0a2` package still prints the same legacy hint spelling
(`runevidence rehash <folder> tuned-metrics`) under both
`flagmark experiment validate` and `runevidence validate`. The current source
tree (proposed `0.2.0a3`) switches the remaining enumerated legacy human hint
and `Next:` spellings to FlagMark wording under `flagmark` invocations, so it
prints `flagmark experiment rehash <folder> tuned-metrics`; the legacy
`runevidence` command keeps its historical text.

Read it top to bottom: `hash-mismatch` says the metrics file's bytes changed,
`result-value-mismatch` shows the recorded value `1.0` against the `0.75` now
in the file, and `claim-at-risk` names the two claims that relied on that
result or artifact. If the change was intended, `flagmark experiment rehash`
accepts selected new bytes and refreshes supported recorded values; re-read the
reported claims again, because their wording may no longer be true.

On Windows PowerShell, download and extract with
`Invoke-WebRequest -Uri https://github.com/shihaab453/flagmark/releases/download/v0.2.0a1/flagmark-demo-0.2.0a1.tar.gz -OutFile $env:TEMP\flagmark-demo.tar.gz`
and `tar -xzf $env:TEMP\flagmark-demo.tar.gz -C $env:TEMP`, validate
`$env:TEMP\flagmark-example`, and edit `runs\tuned\metrics.json` changing
`1.0` to `0.75`.

The demo archive is deliberately the pinned `v0.2.0a1` release asset and
remains compatible with the `0.2.0a2` packages installed above.

From a repository checkout, `examples/generic-experiment` is the same folder
as `flagmark-example` in the archive.

## Bulk authoring and claim review

FlagMark 0.2.0a2 adds `flagmark experiment author-batch` for transactional multi-entry
authoring, plus read-only `claim-review` and `assurance` reports. The
[Celeste-RL tutorial](https://github.com/shihaab453/flagmark/blob/main/docs/tutorial-celeste-rl.md)
builds a real public research fixture from five pinned Celeste-RL files with one batch command,
then demonstrates stale claim prose after an intended metric change and declared-versus-verified
provenance pins. That tutorial uses `scripts/make_celeste_fixture.py`, which lives in the
FlagMark repository checkout and is not shipped in the published wheel; pip-only readers need a
repository checkout for that generator step.

The current source tree (proposed `0.2.0a3`, unpublished) also includes these commands, none of
which is in the published `0.2.0a2` package:

- `flagmark experiment claim-correct PATH --plan PLAN.json` for deliberate human-supplied claim
  prose updates after `rehash`: it previews by default and with `--apply` checks the reviewed
  manifest digest, saves a backup generation and replaces exactly one claim text while leaving
  `scientific_validity` as `not_evaluated`; see
  [Deliberate claim-text correction](https://github.com/shihaab453/flagmark/blob/main/docs/claim-review-and-assurance.md#deliberate-claim-text-correction).
- `flagmark experiment pin-bind PATH --plan PLAN.json` for local provenance-pin binding; see
  [Local provenance-pin binding](https://github.com/shihaab453/flagmark/blob/main/docs/claim-review-and-assurance.md#local-provenance-pin-binding).
- `flagmark experiment assurance-gate PATH --policy POLICY`, an opt-in read-only CI policy gate
  over the same assurance categories; see
  [Claim review and provenance assurance](https://github.com/shihaab453/flagmark/blob/main/docs/claim-review-and-assurance.md#assurance-policy-gate).

## Install

Prerequisite: Python 3.10 or newer and a terminal.

Install the published `0.2.0a2` alpha from PyPI with an explicit pin:

```bash
pip install "flagmark==0.2.0a2"
flagmark --version
```

Optional adapters are separate `flagmark-*` distributions at the same version.
Install one or more alongside the pinned core, for example:

```bash
pip install "flagmark-mlflow==0.2.0a2"
```

The full list of adapter pins:

```bash
pip install "flagmark-hydra==0.2.0a2"
pip install "flagmark-mlflow==0.2.0a2"
pip install "flagmark-tensorboard==0.2.0a2"
pip install "flagmark-sacred==0.2.0a2"
pip install "flagmark-keras==0.2.0a2"
pip install "flagmark-lightning==0.2.0a2"
pip install "flagmark-wandb==0.2.0a2"
```

Alternatively, install from a checkout:

```bash
git clone https://github.com/shihaab453/flagmark.git
cd flagmark
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\Activate.ps1
pip install .
flagmark --version
```

Install an optional adapter from the same checkout alongside core:

```bash
pip install ./packages/runevidence-mlflow
```

Or install core and the adapters listed in the checked-in requirements file:

```bash
pip install -r requirements-adapters.txt
```

Adapters are separate packages in `packages/` (`runevidence-hydra`,
`runevidence-mlflow`, `runevidence-tensorboard`, `runevidence-sacred`,
`runevidence-keras`, `runevidence-lightning`, `runevidence-wandb`) and are
published on PyPI as `flagmark-hydra`, `flagmark-mlflow`,
`flagmark-tensorboard`, `flagmark-sacred`, `flagmark-keras`,
`flagmark-lightning` and `flagmark-wandb` at `0.2.0a2`. There is deliberately
no `all-adapters` extra: each adapter is installed with its own pin.

If an installed adapter does not appear, `flagmark experiment adapters --diagnose` (current
source tree, proposed `0.2.0a3`; not in the published `0.2.0a2` package) reports whether it is
missing, failed to import or conflicts with a built-in name.
See [Diagnosing adapter discovery](docs/adapters.md#diagnosing-adapter-discovery).

Published alpha distributions: `flagmark`, `flagmark-hydra`,
`flagmark-mlflow`, `flagmark-tensorboard`, `flagmark-sacred`,
`flagmark-keras`, `flagmark-lightning` and `flagmark-wandb` are published on
PyPI at `0.2.0a2`. The legacy `runevidence` distribution is local-only and
unpublished; it exists only in pre-rename checkouts or existing local wheels.
The legacy `runevidence` and `rungraph` commands, the checkout `pip install .`
(which produces `flagmark`) and the local adapter package paths remain
supported.

## How FlagMark complements MLflow, W&B and DVC

FlagMark is not a replacement for an experiment tracker, dashboard or data
versioning tool. MLflow, W&B and DVC record and organize experiments, metrics,
artifacts, datasets and model lineage while you train and iterate. FlagMark
checks the integrity of the evidence trail you already recorded: are the
recorded files still the same bytes, do the reported values still match their
sources, and do the claims rest on evidence that is present and unchanged.

They work well together. Keep using MLflow, W&B or DVC to log and version
experiments; add a FlagMark adapter where one reads the tool's local files
(MLflow file stores, W&B summary folders, TensorBoard event files, Hydra,
Sacred, Keras, Lightning), or record your own `runevidence.json`; then validate
before sharing results or publishing a report. Validation is offline and
read-only, and FlagMark does not train, launch jobs, serve dashboards or store
your data.

## How it works

A `runevidence.json` manifest records each artifact's relative path and sha256,
the runs that produced it, named results with locators into their source files,
claims written in plain words and their supporting evidence. A `rungraph.json`
workspace document composes several experiment manifests and adds
cross-member claims and relationships. `flagmark experiment ...` delegates to
the legacy `runevidence` command and `flagmark workspace ...` delegates to
`rungraph`, with the same arguments, exit codes, JSON output and file effects.
In the current source tree (proposed `0.2.0a3`), human hint lines under `flagmark` use
`flagmark experiment ...` or `flagmark workspace ...` spellings where a command emits them; the
legacy commands keep their exact historical text. The published `0.2.0a2` package generally still
prints the legacy `runevidence` spellings under both commands, except that `author-batch` already
printed `Next: flagmark experiment validate` under both entry points, and workspace commands have
no `Next:` hint lines to reword. Both legacy commands remain supported. Schema 0.2 is stable;
the comparability verdict CLI remains experimental, with a read-only readiness
preflight.

Documentation:

- [Full CLI reference, routes, flags and exit codes](https://github.com/shihaab453/flagmark/blob/main/docs/cli-reference.md)
- [Running FlagMark in GitHub Actions CI (recipe and composite Action)](https://github.com/shihaab453/flagmark/blob/main/docs/ci-verification.md)
- [Celeste-RL tutorial: bulk authoring a real research summary](https://github.com/shihaab453/flagmark/blob/main/docs/tutorial-celeste-rl.md)
- [Authoring JSON files and transactional batch authoring](https://github.com/shihaab453/flagmark/blob/main/docs/authoring-files.md)
- [Claim review and provenance assurance](https://github.com/shihaab453/flagmark/blob/main/docs/claim-review-and-assurance.md)
- [Release notes for 0.2.0a2](https://github.com/shihaab453/flagmark/blob/main/docs/release-notes-0.2.0a2.md)
- [Migrating to FlagMark](https://github.com/shihaab453/flagmark/blob/main/docs/migration-to-flagmark.md)
- [Manifest and schema reference, schemas 0.1 to 0.11](https://github.com/shihaab453/flagmark/blob/main/docs/manifest-and-schemas.md)
- [Limits, platform behaviour, machine-readable output and non-goals](https://github.com/shihaab453/flagmark/blob/main/docs/limits-and-platform.md)
- [Adapters and how to write one](https://github.com/shihaab453/flagmark/blob/main/docs/adapters.md)
- [TensorBoard guide](https://github.com/shihaab453/flagmark/blob/main/docs/tensorboard-guide.md)
- [Workspace guide](https://github.com/shihaab453/flagmark/blob/main/docs/rungraph-workspace.md)
- [Fingerprint formats](https://github.com/shihaab453/flagmark/blob/main/docs/fingerprint-formats.md)
- [Platform support](https://github.com/shihaab453/flagmark/blob/main/docs/platform.md)
- [Qualification record](https://github.com/shihaab453/flagmark/blob/main/docs/qualification.md)
- [Product completion contract](https://github.com/shihaab453/flagmark/blob/main/docs/product-completion.md)
- [FlagMark migration inventory](https://github.com/shihaab453/flagmark/blob/main/docs/flagmark-migration-inventory.md)

## The two `flagmark` scopes

One experiment folder uses `flagmark experiment` (the `flagmark-example` folder
from the demo archive above):

```bash
flagmark experiment validate /tmp/flagmark-example
```

```text
Checking /tmp/flagmark-example/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Several experiment folders in a workspace use `flagmark workspace` (the
`flagmark-workspace-example` folder from the same archive):

```bash
flagmark workspace validate /tmp/flagmark-workspace-example
```

From a repository checkout, the same workspace lives at `examples/workspace-study`:

```bash
flagmark workspace validate examples/workspace-study
```

```text
baseline (baseline): 0 errors, 0 warnings
tuned (tuned): 0 errors, 0 warnings
claim claim-baseline: supported
claim claim-tuned: supported
claim tuned-higher: supported
OK: exit 0
```

The scope is always explicit: there is no combined `flagmark validate` or
`flagmark report` convenience command. The legacy `runevidence` and `rungraph`
commands remain supported and documented beside the `flagmark` forms in the
[CLI reference](https://github.com/shihaab453/flagmark/blob/main/docs/cli-reference.md).

## Compatibility

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence manifests retain their original filenames and formats for compatibility.

## License

Apache-2.0. See [LICENSE](https://github.com/shihaab453/flagmark/blob/main/LICENSE) for the full text.
