# FlagMark 0.2.0a1 release notes

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence
manifests retain their original filenames and formats for compatibility.

**Verify the evidence behind your research.**

FlagMark 0.2.0a1 is the first FlagMark alpha. It is explicitly a limited alpha,
not a 1.0 release or a general availability promise. The public command is
`flagmark`, and the version is `0.2.0a1`.

## Alpha identity and distributions

- Brand: **FlagMark**.
- Tagline: **Verify the evidence behind your research.**
- Command: `flagmark`, with the explicit scopes `flagmark experiment ...` and
  `flagmark workspace ...`.
- Version: `0.2.0a1`.
- Distributions: `flagmark` for the core, and the seven optional adapter
  distributions `flagmark-hydra`, `flagmark-mlflow`, `flagmark-tensorboard`,
  `flagmark-sacred`, `flagmark-keras`, `flagmark-lightning` and
  `flagmark-wandb`.
- Compatibility commands: `runevidence` and `rungraph` remain supported with
  their existing arguments, output, exit codes and disk effects.

## What this alpha provides

- **Core evidence checks.** Manifest-based checks for missing, changed and
  moved files using raw-byte SHA-256; source-value checks for JSON pointers,
  JSONL objects, CSV cells and the TensorBoard locator kinds; duplicate ID,
  provenance, claim and relationship checks; comparability assessment and
  evidence-aware comparison; fingerprint, diff, coverage and impact analysis;
  Markdown reports; and batch validation.
- **Read-only validation and inspection.** `validate` and `inspect` check the
  folder and report findings without writing a manifest. The other read-only
  checks and analysis routes stay as documented in the CLI reference.
- **Safe authoring and recovery.** `init`, `rehash`, `add`, `result`,
  `evidence`, `relationship`, `artifact`, `run`, `conditions`, `capture`,
  `rescan` and `migrate`, with backups where documented, stale-write checks,
  atomic replacement and the POSIX admission lock where the host supports it.
- **Seven optional adapters.** Hydra, MLflow local file stores, TensorBoard,
  Sacred, Keras, Lightning and W&B local summaries. Each registers in the
  `runevidence.adapters` entry-point group and is installed as a separate
  distribution. Platform refusals are recorded in
  [Limits and platform behaviour](limits-and-platform.md).
- **Workspace composition.** The `flagmark workspace` scope (legacy
  `rungraph`) reads and writes `rungraph.json` and covers discovery,
  initialization, validation, the cross-member graph, reports, impact,
  comparison, matrices, leaderboards, statistics, run inventories and safe
  authoring.
- **Schemas 0.1 to 0.11 supported.** Manifest schemas 0.1 through 0.11 are
  frozen, byte-pinned and supported, and schemas 0.2 to 0.11 are delivered as
  documented in the [manifest and schema reference](manifest-and-schemas.md).
  Schema 0.2 is stable. `init` without an adapter writes schema 0.1. Adapter
  defaults differ: generic, hydra and mlflow write schema 0.1; sacred and wandb
  write schema 0.3; keras and lightning write schema 0.4; tensorboard writes
  schema 0.5 by default, with its documented flags selecting schemas 0.6 to
  0.11. The comparability verdict command remains experimental.
- **Derived SQLite cache.** `db-export`, `db-check`, `db-query` and
  `db-import` work over a derived read-only query cache. JSON and workspace
  documents remain the sole authority; there is no cutover, dual-write or
  automatic migration.
- **Explicit command scopes.** `flagmark experiment <args...>` delegates to the
  `runevidence` command and `flagmark workspace <args...>` delegates to
  `rungraph`. There is no combined `flagmark validate` or `flagmark report`
  command, and no automatic guess between an experiment folder and a workspace.

## Compatibility and migration

The public product name, command and distribution names changed. Persisted
evidence, filenames and machine interfaces did not. In particular:

- `runevidence.json`, `rungraph.json` and their backup generations keep their
  names, discovery rules and formats.
- Frozen schemas 0.1 through 0.11, JSON `format` discriminators, directory,
  fingerprint, locator and patch formats, and exit-code meanings are unchanged.
- Python import namespaces `runevidence` and `runevidence_<adapter>` and the
  `runevidence.adapters` entry-point group are unchanged.
- The `runevidence` and `rungraph` commands remain supported.
- Existing safety guarantees against symlinks, hardlinks, stale writes,
  ambiguous ownership, cap overflows and false-clean validation are unchanged.

See [Migrating to FlagMark](migration-to-flagmark.md) for the full list of what
stays identical, what changed and the clean-environment upgrade steps. No
manifest or workspace is rewritten, and no schema migration or automatic
conversion occurs.

## Install

FlagMark `0.2.0a1` is published on PyPI as `flagmark`, with the seven adapter
distributions `flagmark-hydra`, `flagmark-mlflow`, `flagmark-tensorboard`,
`flagmark-sacred`, `flagmark-keras`, `flagmark-lightning` and `flagmark-wandb`
at the same version. Install with explicit pins:

```bash
pip install "flagmark==0.2.0a1"
flagmark --version
```

Install optional adapters alongside the pinned core:

```bash
pip install "flagmark-hydra==0.2.0a1"
pip install "flagmark-mlflow==0.2.0a1"
pip install "flagmark-tensorboard==0.2.0a1"
pip install "flagmark-sacred==0.2.0a1"
pip install "flagmark-keras==0.2.0a1"
pip install "flagmark-lightning==0.2.0a1"
pip install "flagmark-wandb==0.2.0a1"
```

Bare installs of these pre-release names are resolver-dependent, so explicit
pins are recommended. Each adapter declares `flagmark>=0.2.0a1,<0.3.0`. Install
the new distributions in a clean environment, or uninstall old `runevidence`
and `runevidence-*` distributions first; do not install both cores in one
environment. The legacy `runevidence` and `runevidence-*` distributions remain
unpublished and are local-only.

Alternatively, install from a checkout, which stays supported:

```bash
git clone https://github.com/shihaab453/flagmark.git
cd flagmark
python -m venv .venv
source .venv/bin/activate
pip install .
flagmark --version
```

Install an optional adapter from the same checkout alongside core:

```bash
pip install ./packages/runevidence-mlflow
```

## Known limitations

Read [Limits and platform behaviour](limits-and-platform.md) and the
[qualification record](qualification.md) before relying on a green result.
The main bounds are:

- FlagMark checks consistency with the recorded manifest. A clean result does
  not establish scientific truth, metric freshness, validity, or a fair
  comparison.
- Writer coordination uses POSIX directory `flock`. Windows keeps the unlocked
  writer behavior with byte-level stale-write checks.
- Keras, Lightning, Sacred and W&B adapters refuse on Windows. Directory
  artifacts support read-only `validate` and `inspect` on Linux only, and
  guarded authoring on Linux/ext4 only; other filesystems fail closed and
  Windows is not claimed.
- Memory and file caps are documented, including bounded readers. Exceeding a
  cap refuses instead of returning a partial result.
- **Integer digit limit.** Python's configurable integer digit limit applies
  to JSON numbers. A longer number makes a manifest `manifest-unreadable`, and
  makes a locator-backed result `result-unverifiable` (a warning) on schemas
  0.1/0.2 or `locator-unreadable` on schema 0.3 and later, where integers over
  512 digits are refused. Whether the schema accepts very large integers as
  result values on every supported Pydantic version has not been separately
  verified. See [Limits and platform behaviour](limits-and-platform.md).
- Python 3.14 with the pinned minimum dependencies, Python 3.11 and Python 3.13
  are not directly verified. macOS is verified on Python 3.12 only, and the
  comparability verdict CLI remains experimental.

**Intact bytes do not prove scientific truth or a fair comparison.**

## Support and issues

Repository, badge, citation and issue links use
`https://github.com/shihaab453/flagmark`; old `https://github.com/shihaab453/rungraph`
URLs redirect to it. Report problems at
<https://github.com/shihaab453/flagmark/issues> and report security issues as
described in [SECURITY.md](../SECURITY.md).

FlagMark is licensed under Apache-2.0. See [LICENSE](../LICENSE).
