# FlagMark 0.2.0a3 release notes (proposed draft, not published)

> **Draft and proposal only.** These notes describe a possible next pre-release,
> `0.2.0a3`. Nothing here has been tagged, published to PyPI or TestPyPI, or
> attached to a GitHub Release. In this notes-only branch, all eight package
> versions remain `0.2.0a2` in `pyproject.toml`, adapter metadata and dependency
> ranges. Publication requires the owner version bump, tag and gated approval
> described below. PyPI and TestPyPI contain no `0.2.0a3` files as of
> 2026-12-21.

FlagMark `0.2.0a2` remains the current public alpha. These draft notes cover
all merged work after `v0.2.0a2` through `main` at
`e7c2b53e9f521a1aa786cbeecbfe1138d10aa4c0` (PR #375). The complete merged pull
request inventory, per-change commit links, skipped work and qualification
evidence are recorded in the
[0.2.0a3 engineering appendix](release-notes-0.2.0a3-engineering-appendix.md).

## What changed at a glance

`0.2.0a3` is a focused pre-release proposal that makes evidence review,
bounded authoring and CI verification easier to use, while keeping existing
manifests, workspaces and output formats compatible. It proposes:

- **Assurance and claim workflows.** An opt-in assurance policy gate,
  `flagmark experiment assurance-gate`, runs a read-only CI gate over the
  existing assurance categories. `flagmark experiment claim-correct` applies one
  exact human-supplied claim text replacement bound to the reviewed manifest
  digest, and `flagmark experiment pin-bind` records one explicit local
  provenance-pin agreement without fetching remote files. These give reviewers
  a scriptable policy result, a deliberate prose-correction path and an explicit
  local pin binding without changing existing validation defaults. See
  [Claim review and provenance assurance](claim-review-and-assurance.md).
- **Clearer bounded authoring.** Authoring and batch refusals carry bounded,
  named error context, and `author-batch` accepts structured JSONL and
  `csv-cell` locator objects alongside JSON Pointer strings. This makes batch
  manifests easier to author and failures easier to diagnose. See
  [Authoring files](authoring-files.md).
- **Adapter diagnosis and FlagMark wording.** `flagmark experiment adapters
  --diagnose` inspects installed `runevidence.adapters` entry points read-only
  and reports healthy, missing, malformed or conflicting adapters. Human hints
  printed under `flagmark` invocations now use FlagMark command spellings,
  while legacy `runevidence` output and JSON `hint` and `note` fields stay
  unchanged. See [Writing a FlagMark adapter](adapters.md).
- **GitHub Actions verification.** A copy-paste CI recipe and the opt-in
  composite `.github/actions/flagmark-verify` Action run the read-only validator
  through a fixed Python launcher and emit bounded, sanitized Markdown
  summaries. This gives CI users a documented path with explicit isolation,
  input and output boundaries. See
  [Running FlagMark in GitHub Actions CI](ci-verification.md).
- **Streaming, compact state and scale safeguards.** Workspace JSON and text
  outputs stream or group more work in place, graph detail, report baseline and
  report impact retain compact state, and discover and init cap
  member-manifest reads. This reduces peak work on large inputs without
  widening the documented memory, cap or platform guarantees.

### Not included in this proposal

- Q18 source-value capture was skipped after measurement showed its gain was
  trivial relative to the schema and surface cost.
- Q29 CI timing optimisation was skipped after measurement found no safe
  meaningful optimisation that preserves all six required contexts; CI timing
  and the residual timeout risk remain unchanged.
- Q30 scale residuals are parked without a reopening trigger; no code or
  configuration changed.
- Q31 old pull requests are disposition only: PR #277 and PR #241 remain parked
  and unchanged, with no merge path proposed.

## Install and published status

`0.2.0a3` is proposed and unpublished. Do not install it: no `0.2.0a3` files
exist on PyPI or TestPyPI, and all eight package versions in the repository
still read `0.2.0a2`. `0.2.0a2` remains the current public alpha.

Install the current public alpha from PyPI:

```bash
pip install "flagmark==0.2.0a2"
flagmark --version
```

Optional adapters install at the same version alongside the pinned core, for
example:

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
Earlier release details remain available in the
[0.2.0a2 release notes](release-notes-0.2.0a2.md).

## Compatibility and identity

- Frozen schemas 0.1 through 0.11, JSON document formats, directory,
  fingerprint and locator formats, exit-code meanings and the evidence
  authority boundary are unchanged. JSON and workspace documents remain the
  sole authority; SQLite remains a derived read-only cache.
- Existing manifests and workspaces open and validate without conversion. See
  [Migrating to FlagMark](migration-to-flagmark.md) and the
  [0.2.0a2 release notes](release-notes-0.2.0a2.md).
- The `runevidence` and `rungraph` compatibility commands remain supported.
  Python import namespaces `runevidence` and `runevidence_<adapter>`, the
  `runevidence.adapters` entry-point group and the eight distribution names
  are unchanged.
- New commands add new JSON envelopes (`runevidence-claim-correct-v1`,
  `runevidence-provenance-pin-bind-v1`,
  `runevidence-assurance-gate-v1` and
  `runevidence-adapters-diagnosis-v1`) rather than changing existing ones.
  Existing default CLI output, exit codes and file writes are unchanged except
  the documented FlagMark-scope human hint wording and the opt-in Action
  summary contract. The Action log now carries validation JSON plus a Markdown
  summary; callers that grepped the old log for `OK: 0 errors` should read the
  Action summary, the validation JSON or run the CLI directly.
- Proposed identity for the next pre-release, only after the owner bump:
  distributions `flagmark` plus `flagmark-hydra`, `flagmark-mlflow`,
  `flagmark-tensorboard`, `flagmark-sacred`, `flagmark-keras`,
  `flagmark-lightning` and `flagmark-wandb`, all at `0.2.0a3`, with each
  adapter requiring `flagmark>=0.2.0a3,<0.3.0`. Until that bump lands, all
  package metadata still says `0.2.0a2`.

## Remaining limitations

- **Consistency, not truth.** Validation and assurance prove consistency with
  the recorded manifest and local bytes only. They do not prove scientific
  validity, freshness, fair comparison or training provenance, and always
  report scientific validity as not evaluated where specified.
- **Writer concurrency is platform-bounded.** POSIX hosts with directory
  `flock` serialize cooperating built-in writers. Hosts without it, including
  Windows, keep the legacy unlocked writer behavior, and non-cooperating
  writers can still race. Directory artifacts are Linux/ext4 only; Keras,
  Lightning, Sacred and W&B require POSIX directory-descriptor reads and
  refuse on Windows, while generic, Hydra, MLflow and TensorBoard remain
  available.
- **Policy and review surfaces are intentionally scoped.** `claim-review`
  heuristics may miss or misidentify stale prose; `claim-correct` only binds a
  human-supplied exact text edit; `pin-bind` only records local byte agreement
  and never fetches upstream files; `assurance-gate` is experiment-scope only
  and has no workspace-level policy gate in v1. Existing validation, assurance
  and Action diagnostic outputs remain non-gating.
- **Action limits.** The composite Action is opt-in and not referenced by this
  repository's workflows. Workspace scope skips the assurance diagnostic.
  GitHub-hosted run pages resolve relative Markdown hrefs against the run URL
  rather than the repository tree, so the summary renders sanitized plain
  relative path text for finding, claim and member paths and emits no relative
  links, as documented in
  [Running FlagMark in GitHub Actions CI](ci-verification.md).
- **Input and platform limits remain documented.** Streamed and compact-state
  work did not widen the documented memory, cap, recursion, CSV, JSONL or
  MLflow-history guarantees. See
  [Limits and platform behaviour](limits-and-platform.md) and the
  [qualification record](qualification.md).
- **Python and host coverage.** Python 3.10 or newer is required. The required
  CI matrix covers Ubuntu and Windows on Python 3.10 and 3.14 with newest
  dependencies, plus Ubuntu and Windows on Python 3.10 with minimum
  dependencies; macOS is an advisory Python 3.12 check, Python 3.14 minimum
  dependencies are not directly verified, and Python 3.11 and 3.13 have a
  bounded Linux compatibility smoke only.

## Owner actions before any publication

1. Decide whether the proposed `0.2.0a3` pre-release is wanted after reviewing
   this draft and the final `e7c2b53e` verification evidence.
2. On a release branch, bump all eight package versions to `0.2.0a3` in
   `pyproject.toml`, adapter `pyproject.toml` files, package `__version__`
   values and adapter dependency ranges (`flagmark>=0.2.0a3,<0.3.0`), and update
   the documented version pins, README, tutorial, recipe and contract tests.
   Add the final non-draft release notes and links if publication is approved.
3. Run the full local verification suite, counts refresh check, build and
   `twine check --strict`, clean local install, adapter discovery and workflow
   tests on that release commit.
4. Tag `v0.2.0a3` at the reviewed commit and push the tag to start the release
   workflow. `0.2.0a2` already exists on PyPI and cannot be republished; the
   workflow requires the tag to match all eight package versions.
5. Confirm `0.2.0a3` is still absent from TestPyPI and PyPI, then approve the
   three TestPyPI publish batches in order (batch 1 `flagmark`,
   `flagmark-hydra`, `flagmark-mlflow`; batch 2 `flagmark-tensorboard`,
   `flagmark-sacred`, `flagmark-keras`; batch 3 `flagmark-lightning`,
   `flagmark-wandb`), waiting for each verify job before the next batch.
6. Approve the three PyPI publish batches in order only after all three
   TestPyPI verify jobs pass. The workflow uses OIDC (`id-token: write`) in
   sixteen reviewed environments, each limited to `v*` tags, with no stored
   credentials and no admin bypass.
7. Wait for all three PyPI verify jobs to pass, confirm all sixteen published
   PyPI file digests match the local build, and only then publish the GitHub
   prerelease with the approved notes and record the outcome privately. No
   step here is automatic.

The pre-bump preflight builds and comparison evidence for this draft are
recorded in the
[0.2.0a3 engineering appendix](release-notes-0.2.0a3-engineering-appendix.md).

## Support and issues

Report problems at <https://github.com/shihaab453/flagmark/issues> and report
security issues as described in [SECURITY.md](../SECURITY.md).

FlagMark is licensed under Apache-2.0. See [LICENSE](../LICENSE).
