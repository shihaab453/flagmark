# FlagMark 0.2.0a2 release notes

FlagMark 0.2.0a2 is the second FlagMark alpha. It is explicitly a limited
alpha, not a 1.0 release or a general availability promise. The public command
is `flagmark`, and the version is `0.2.0a2`.

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence
manifests, workspaces and frozen schemas 0.1 through 0.11 remain compatible;
JSON and workspace documents remain the sole authority, and SQLite remains a
derived read-only query cache.

## What is new since 0.2.0a1

- **Transactional batch authoring.** `flagmark experiment author-batch` plans
  and applies additive runs, artifacts, results, evidence, relationships and
  `metadata.role: "analysis-summary"` records under one lock and one atomic
  manifest replacement. Dry runs, `--json` plans, idempotent reruns and
  conflicting-content refusals are documented in
  [Authoring files and transactional batch authoring](authoring-files.md).
- **Claim review and assurance.** Read-only `flagmark experiment
  claim-review` reports claims whose prose may need a human update after an
  intended metric or artifact change, and `flagmark experiment assurance`
  separates byte-verified artifacts and locator-verified values from declared
  provenance pins and unsupported values. See
  [Claim review and provenance assurance](claim-review-and-assurance.md).
- **Newcomer tutorial and fixture generator.** The
  [Celeste-RL tutorial](tutorial-celeste-rl.md) builds a pinned public fixture
  from five aggregate and report files, applies one batch command and walks
  through intended-change review and provenance assurance. The fixture
  generator is `scripts/make_celeste_fixture.py`.
- **Workspace document exclusion from artifact discovery.** Artifact discovery,
  including the MLflow and TensorBoard adapters, now skips `rungraph.json`,
  `rungraph.json.bak` and `rungraph.json.bak.2` (and later backup generations)
  at the experiment root, so experiment scans do not record the workspace
  document. A `rungraph.json` inside a subfolder is ordinary data. See
  [Writing a FlagMark adapter](adapters.md).
- **Lower peak memory for bounded reads.** TensorBoard tag inventory and CSV
  or JSON snapshot checks now keep one `bytearray` buffer instead of a second
  immutable copy. On the recorded host the 128 MiB TensorBoard tag inventory
  dropped from 255.9 to 129.9 MiB extra peak, and the 50 MiB CSV check from
  99.7 to 53.8 MiB. Details are in
  [Scale and memory measurement](scale-measurement.md).

## Identity and distributions

- Brand: **FlagMark**.
- Tagline: **Verify the evidence behind your research.**
- Command: `flagmark`, with the explicit scopes `flagmark experiment ...` and
  `flagmark workspace ...`.
- Version: `0.2.0a2`.
- Distributions: `flagmark` for the core, and the seven optional adapter
  distributions `flagmark-hydra`, `flagmark-mlflow`, `flagmark-tensorboard`,
  `flagmark-sacred`, `flagmark-keras`, `flagmark-lightning` and
  `flagmark-wandb`, all at `0.2.0a2`.
- Compatibility commands: `runevidence` and `rungraph` remain supported with
  their existing arguments, output, exit codes and disk effects.
- Python import namespaces `runevidence` and `runevidence_<adapter>` and the
  `runevidence.adapters` adapter entry-point group are unchanged.

## Install

Install the pinned core from PyPI:

```bash
pip install "flagmark==0.2.0a2"
flagmark --version
```

Install optional adapters alongside the pinned core, each at the same version:

```bash
pip install "flagmark-hydra==0.2.0a2"
pip install "flagmark-mlflow==0.2.0a2"
pip install "flagmark-tensorboard==0.2.0a2"
pip install "flagmark-sacred==0.2.0a2"
pip install "flagmark-keras==0.2.0a2"
pip install "flagmark-lightning==0.2.0a2"
pip install "flagmark-wandb==0.2.0a2"
```

Each adapter requires `flagmark>=0.2.0a2,<0.3.0`. The legacy `runevidence` and
`runevidence-*` distributions remain local-only and are not published on PyPI.

## Compatibility and known limits

- Frozen schemas 0.1 through 0.11, JSON formats, directory, fingerprint and
  locator formats, exit-code meanings and safety guarantees are unchanged.
- Existing manifests and workspaces open and validate without conversion; see
  [Migrating to FlagMark](migration-to-flagmark.md).
- Earlier release details remain available in
  [FlagMark 0.2.0a1 release notes](release-notes-0.2.0a1.md).
- Validation proves consistency with the recorded manifest, not scientific
  truth or a fair comparison. Platform and memory limits are documented in
  [Limits and platform behaviour](limits-and-platform.md) and the
  [qualification record](qualification.md).

## Support and issues

Report problems at <https://github.com/shihaab453/flagmark/issues> and report
security issues as described in [SECURITY.md](../SECURITY.md).

FlagMark is licensed under Apache-2.0. See [LICENSE](../LICENSE).
