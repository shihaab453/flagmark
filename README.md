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

Copy the small example, validate it, change one recorded metric, and validate
again:

```bash
cp -r examples/generic-experiment /tmp/flagmark-demo
flagmark experiment validate /tmp/flagmark-demo
```

Output:

```text
Checking /tmp/flagmark-demo/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Change the tuned run's recorded accuracy from `1.0` to `0.75`, then rerun the
same command:

```bash
python -c 'from pathlib import Path; p = Path("/tmp/flagmark-demo/runs/tuned/metrics.json"); p.write_text(p.read_text().replace("\"accuracy\": 1.0", "\"accuracy\": 0.75"))'
flagmark experiment validate /tmp/flagmark-demo
```

Output (captured from a run on a checkout):

```text
Checking /tmp/flagmark-demo/runevidence.json
ERROR hash-mismatch [tuned-metrics]: Artifact 'tuned-metrics' changed since it was recorded: sha256 33fa63b7a5ac... recorded, faa3e97e6acf... on disk. Size also changed: 76 -> 77 bytes.
      hint: If the change is intended, accept it with `runevidence rehash <folder> tuned-metrics`; otherwise restore the original file.
ERROR result-value-mismatch [tuned-accuracy]: Result 'tuned-accuracy' (test_accuracy) records 1.0 but runs/tuned/metrics.json at /eval/accuracy contains 0.75
ERROR claim-at-risk [claim-tuned-perfect]: Claim 'claim-tuned-perfect' rests on evidence that is missing or changed: tuned-accuracy, tuned-metrics
      hint: Claim: 'The tuned run reaches 100% test accuracy.'
ERROR claim-at-risk [claim-tuning-helps]: Claim 'claim-tuning-helps' rests on evidence that is missing or changed: tuned-accuracy, tuned-metrics
      hint: Claim: 'Tuning improves accuracy over the baseline.'
FAIL: 4 errors, 0 warnings (exit 1)
```

Read it top to bottom: `hash-mismatch` says the metrics file's bytes changed,
`result-value-mismatch` shows the recorded value `1.0` against the `0.75` now
in the file, and `claim-at-risk` names the two claims that relied on that
result or artifact. If the change was intended, `flagmark experiment rehash`
accepts selected new bytes and refreshes supported recorded values; re-read the
reported claims again, because their wording may no longer be true.

On Windows PowerShell, replace the copy and edit commands with
`Copy-Item -Recurse examples\generic-experiment $env:TEMP\flagmark-demo` and a
text edit of `runs\tuned\metrics.json` changing `1.0` to `0.75`.

## Install

Prerequisite: Python 3.10 or newer and a terminal.

Install the published `0.2.0a1` alpha from PyPI with an explicit pin:

```bash
pip install "flagmark==0.2.0a1"
flagmark --version
```

Optional adapters are separate `flagmark-*` distributions at the same version.
Install one or more alongside the pinned core, for example:

```bash
pip install "flagmark-mlflow==0.2.0a1"
```

The full list of adapter pins:

```bash
pip install "flagmark-hydra==0.2.0a1"
pip install "flagmark-mlflow==0.2.0a1"
pip install "flagmark-tensorboard==0.2.0a1"
pip install "flagmark-sacred==0.2.0a1"
pip install "flagmark-keras==0.2.0a1"
pip install "flagmark-lightning==0.2.0a1"
pip install "flagmark-wandb==0.2.0a1"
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
`flagmark-lightning` and `flagmark-wandb` at `0.2.0a1`. There is deliberately
no `all-adapters` extra: each adapter is installed with its own pin.

Published alpha distributions: `flagmark`, `flagmark-hydra`,
`flagmark-mlflow`, `flagmark-tensorboard`, `flagmark-sacred`,
`flagmark-keras`, `flagmark-lightning` and `flagmark-wandb` are published on
PyPI at `0.2.0a1`. The legacy `runevidence` distribution is local-only and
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
`rungraph`, with unchanged arguments, exit codes, output and file effects; both
legacy commands remain supported. Schema 0.2 is stable; the comparability
verdict CLI remains experimental, with a read-only readiness preflight.

Documentation:

- [Full CLI reference, routes, flags and exit codes](https://github.com/shihaab453/flagmark/blob/main/docs/cli-reference.md)
- [Release notes for 0.2.0a1](https://github.com/shihaab453/flagmark/blob/main/docs/release-notes-0.2.0a1.md)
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

One experiment folder uses `flagmark experiment`:

```bash
cp -r examples/generic-experiment /tmp/flagmark-example
flagmark experiment validate /tmp/flagmark-example
```

```text
Checking /tmp/flagmark-example/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Several experiment folders in a workspace use `flagmark workspace`:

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
