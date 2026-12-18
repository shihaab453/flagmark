# Migrating to FlagMark

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence
manifests retain their original filenames and formats for compatibility.

This page explains what changed in the first FlagMark alpha and how to move an
existing environment or workflow to it. The short version: the public name,
the `flagmark` command and the distribution names changed, while persisted
evidence, schemas, formats, Python imports, adapter discovery, legacy commands
and safety guarantees stayed the same. No manifest or workspace is rewritten
and no automatic conversion occurs.

## What stays identical

| Area | Unchanged behavior |
| --- | --- |
| Evidence manifest | `runevidence.json`, its backup names `runevidence.json.bak` and `.bak.N`, and its discovery rules. There is no `flagmark.json`. |
| Workspace document | `rungraph.json`, its backup generations and its discovery rules. |
| Frozen schemas | Schema files and byte pins for 0.1 through 0.11, schema semantics, digests, versions and `$id` URNs. |
| JSON formats | `format` discriminators such as `runevidence-*` and `rungraph-*`, directory and fingerprint formats, comparison formats, locator kinds and patch formats. |
| Python imports | The `runevidence` package and adapter packages `runevidence_<adapter>` keep their module names. |
| Adapter discovery | The `runevidence.adapters` entry-point group and existing entry names `hydra`, `mlflow`, `tensorboard`, `sacred`, `keras`, `lightning` and `wandb`. |
| Legacy commands | `runevidence` and `rungraph` remain supported with the same arguments, outputs, exit codes and disk effects. |
| Exit codes and JSON output | Command exit-code meanings and machine-readable output contracts are unchanged. |
| SQLite hold | JSON and workspace documents remain the sole authority. SQLite is a derived read-only cache with no cutover, dual-write or automatic migration. |
| Safety guarantees | Symlink and hardlink refusals, stale-write checks, ambiguous-ownership refusals, cap refusals, platform fail-closed routes and no false-clean validation are unchanged. |

Existing manifests and workspaces should open and validate unchanged. Commands
that accept the new form, such as `flagmark experiment validate` and
`flagmark workspace validate`, are thin dispatchers over the same code and
preserve exit status and side effects.

Because the `flagmark` command delegates without rewriting text output, some
human-readable write, check and footer messages still name the legacy
`runevidence` form, for example `Next: runevidence validate PATH` or a
`runevidence rehash` hint. Use `flagmark experiment validate PATH` or
`flagmark experiment rehash PATH ...`; the hint text is preserved for
compatibility with the legacy command. Machine-readable JSON formats and exit
codes are unchanged.

## What changed

- **Public product name.** RunEvidence / RunGraph is now presented publicly as
  FlagMark, with the tagline "Verify the evidence behind your research."
- **New `flagmark` command.** `flagmark experiment <args...>` delegates to the
  `runevidence` command, and `flagmark workspace <args...>` delegates to
  `rungraph`. The scope is always explicit; there is no combined
  `flagmark validate` or `flagmark report` command. `flagmark --version` prints
  `flagmark 0.2.0a1`, and `flagmark --help` explains the two scopes.
- **Distribution names.** The core distribution is `flagmark` and the seven
  adapter distributions are `flagmark-hydra`, `flagmark-mlflow`,
  `flagmark-tensorboard`, `flagmark-sacred`, `flagmark-keras`,
  `flagmark-lightning` and `flagmark-wandb`, all at version `0.2.0a1`. Each
  adapter requires `flagmark>=0.2.0a1,<0.3.0` and no adapter requires the old
  `runevidence` distribution.
- **New README.** The README is now a short FlagMark front door with a working
  checkout install, a mismatch demonstration and links to the long-form
  reference pages under `docs/`.
- **Repository URLs.** The repository is now
  `https://github.com/shihaab453/flagmark`; repository, badge, citation and
  issue URLs use the new name, and old `shihaab453/rungraph` URLs redirect to
  it.

## Clean-environment migration steps

Use a fresh environment where possible. This avoids mixing the old
`runevidence` core distribution with the new `flagmark` core, both of which
supply the `runevidence` Python package.

### Option A: fresh virtual environment

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\Activate.ps1
```

Install the published release from PyPI with explicit version pins:

```bash
pip install "flagmark==0.2.0a1"
flagmark --version
```

Or install from a checkout, which stays supported:

```bash
pip install .
flagmark --version
```

### Option B: reuse an environment that has the old distributions

Uninstall the old core and every old adapter distribution first:

```bash
python -m pip uninstall runevidence runevidence-hydra runevidence-mlflow runevidence-tensorboard runevidence-sacred runevidence-keras runevidence-lightning runevidence-wandb
```

Then install FlagMark as in Option A. Do not install both cores, `runevidence`
and `flagmark`, in the same environment. An old `runevidence-*` adapter also
still declares the old core requirement, so remove old adapters before
installing the new `flagmark-*` adapters.

## Installing adapters

Adapters are separate packages, published on PyPI as `flagmark-<tool>` at
`0.2.0a1`. Install each new adapter alongside the pinned core in a clean
environment, or uninstall the old `runevidence` and `runevidence-*`
distributions first:

```bash
pip install "flagmark==0.2.0a1" "flagmark-hydra==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-mlflow==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-tensorboard==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-sacred==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-keras==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-lightning==0.2.0a1"
pip install "flagmark==0.2.0a1" "flagmark-wandb==0.2.0a1"
```

From a checkout, install core and one adapter together, for example:

```bash
pip install . ./packages/runevidence-mlflow
```

Or install core and all seven adapters with the checked-in requirements file:

```bash
pip install -r requirements-adapters.txt
```

There is deliberately no `all-adapters` extra. Check discovery with
`flagmark experiment adapters` or the legacy `runevidence adapters`. The
entry-point group stays `runevidence.adapters`, and the adapter modules keep
their `runevidence_<adapter>` import names.

## What does not happen

- No manifest or workspace rewrite. `runevidence.json` and `rungraph.json` stay
  in place with their existing names, contents and backup generations.
- No schema migration or automatic conversion. Schema versions and frozen
  schema files are unchanged. `flagmark experiment migrate` remains the
  explicit, separate schema declaration command it was before.
- No silent retagging of persisted evidence, JSON `format` discriminators or
  directory and fingerprint identifiers.
- No SQLite cutover, dual-write or cache promotion. JSON and workspace documents
  remain the sole authority.

Validation still checks consistency with the recorded manifest. Intact bytes
do not prove scientific truth or a fair comparison. See
[Limits and platform behaviour](limits-and-platform.md) and the
[qualification record](qualification.md) for the documented bounds.
