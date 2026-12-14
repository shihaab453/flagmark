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
- **Safe authoring and recovery.** `init`, `validate`, `inspect`, `rehash`,
  `add`, `result`, `evidence`, `relationship`, `artifact`, `run`,
  `conditions`, `capture`, `rescan` and `migrate`, with backups where
  documented, stale-write checks, atomic replacement and the POSIX admission
  lock where the host supports it.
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
- **Schemas 0.2 to 0.11 as delivered.** Manifest schemas 0.1 through 0.11 are
  frozen, byte-pinned and supported. Schema 0.2 is stable and the schemas 0.2
  to 0.11 are delivered as documented in the
  [manifest and schema reference](manifest-and-schemas.md). Schema 0.1 remains
  the default for `init` and the adapters. The comparability verdict command
  remains experimental.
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

## Install status

The checkout install works today:

```bash
git clone https://github.com/shihaab453/rungraph.git
cd rungraph
python -m venv .venv
source .venv/bin/activate
pip install .
flagmark --version
```

Install an optional adapter from the same checkout alongside core:

```bash
pip install ./packages/runevidence-mlflow
```

The PyPI distributions `flagmark` and `flagmark-*` at version `0.2.0a1` are
planned for a later, separately approved publication. Nothing is on PyPI
today, so no PyPI install command is claimed to work yet. Once the
distributions are published, use explicit pins:

```bash
pip install flagmark==0.2.0a1
pip install flagmark-mlflow==0.2.0a1
```

Each adapter declares `flagmark>=0.2.0a1,<0.3.0`. Install the new distributions
in a clean environment, or uninstall old `runevidence` and `runevidence-*`
distributions first; do not install both cores in one environment.

## Known limitations

Read [Limits and platform behaviour](limits-and-platform.md) and the
[qualification record](qualification.md) before relying on a green result.
The main bounds are:

- FlagMark checks consistency with the recorded manifest. A clean result does
  not establish scientific truth, metric freshness, validity, or a fair
  comparison.
- Writer coordination uses POSIX directory `flock`. Windows keeps the unlocked
  writer behavior with byte-level stale-write checks.
- Keras, Lightning, Sacred and W&B adapters refuse on Windows; directory
  artifacts are bounded to Linux and fail closed elsewhere.
- Memory and file caps are documented, including bounded readers. Exceeding a
  cap refuses instead of returning a partial result.
- Python 3.11 and 3.13 are not directly verified, macOS is verified on Python
  3.12 only, and the comparability verdict CLI remains experimental.

**Intact bytes do not prove scientific truth or a fair comparison.**

## Support and issues

Repository, badge, citation and issue links stay on
`https://github.com/shihaab453/rungraph` until the repository cutover. Report
problems at <https://github.com/shihaab453/rungraph/issues> and report security
issues as described in [SECURITY.md](../SECURITY.md).

FlagMark is licensed under Apache-2.0. See [LICENSE](../LICENSE).
