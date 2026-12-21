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
`e7c2b53e9f521a1aa786cbeecbfe1138d10aa4c0` (PR #375).

## What is new since 0.2.0a2

### Local assurance, claim text and provenance-pin workflows

- **Opt-in assurance policy gate.** `flagmark experiment assurance-gate PATH
  --policy POLICY` runs a read-only CI policy gate over the existing assurance
  categories. It supports the fixed policies `verified-results`,
  `verified-artifacts` and `verified-provenance-pins`, optional exact ID
  selectors, exit `0` for a passing gate, `1` for policy or integrity findings
  and `2` when the gate cannot evaluate. See
  [Claim review and provenance assurance](claim-review-and-assurance.md).
  Landed in PRs [#354](https://github.com/shihaab453/flagmark/pull/354)
  (`0d7f0ada6a787f9ca5e5e9643d0f39b217de36c8`) and
  [#356](https://github.com/shihaab453/flagmark/pull/356)
  (`1f3ebf33960243270cae2026f9f0ce29fde0db47`).
- **Deliberate claim-text correction.** `flagmark experiment claim-correct PATH
  --plan PLAN.json` previews or applies one exact human-supplied claim text
  replacement bound to the reviewed manifest SHA-256. Preview writes nothing,
  and `--apply` uses the existing locked writer, backup generation and atomic
  replacement. Landed in PRs
  [#355](https://github.com/shihaab453/flagmark/pull/355)
  (`4493a6f7372f6a8463b4c0c71dded3d169fc26e6`) and
  [#359](https://github.com/shihaab453/flagmark/pull/359)
  (`1ca24d269c90413f2590b06f02ad0f1bff0ec132`).
- **Explicit local provenance-pin binding.** `flagmark experiment pin-bind PATH
  --plan PLAN.json` previews or applies one binding from a recorded artifact to
  one declared `metadata.provenance_pins` entry, bound to the exact reviewed
  manifest digest. It never fetches remote files or rewrites declared digests.
  Landed with the extended tutorial in PRs
  [#367](https://github.com/shihaab453/flagmark/pull/367)
  (`837d101efd00d69cf98ddc8bfdccd61b20ee5b77`),
  [#368](https://github.com/shihaab453/flagmark/pull/368)
  (`462d4c017be8541b7b1bd2e576adb3d89ce698eb`) and
  [#370](https://github.com/shihaab453/flagmark/pull/370)
  (`d56a75991580742f0e9e3ba744b572f1abdd7f2c`).

### Bounded authoring and structured locators

- **Bounded authoring and batch error context.** Authoring and batch refusals
  now carry bounded, named context for validator and batch errors. Landed in
  PRs [#348](https://github.com/shihaab453/flagmark/pull/348)
  (`578990620185426d1dadc8473caaa6c2e7df5793`) and
  [#352](https://github.com/shihaab453/flagmark/pull/352)
  (`e9c50f70121c3f013e666091ab0198610dedf6e0`).
- **JSONL and `csv-cell` locator objects in `author-batch`.** Batch authoring
  accepts structured JSONL and CSV-cell locator objects in addition to JSON
  Pointer strings, with schema-aware refusals and migration hints. See
  [Authoring files](authoring-files.md). Landed in PRs
  [#360](https://github.com/shihaab453/flagmark/pull/360)
  (`3939b7f9cacc298a70ad1d93de4402de8cbb429b`),
  [#361](https://github.com/shihaab453/flagmark/pull/361)
  (`e12112166ffa4e8fe478434dea2f236ccf0e590d`) and
  [#362](https://github.com/shihaab453/flagmark/pull/362)
  (`ac5a6c2fe98edb71920ed2fec85037403e70ad81`).

### Diagnostics and FlagMark output wording

- **Opt-in adapter diagnosis.** `flagmark experiment adapters --diagnose
  [--json] [--adapter NAME]` inspects installed `runevidence.adapters` entry
  points read-only and reports healthy, missing, malformed or conflicting
  adapters without installing anything. See
  [Writing a FlagMark adapter](adapters.md). Landed in PRs
  [#357](https://github.com/shihaab453/flagmark/pull/357)
  (`48204df1c2d89648a26d61ad1942950f0d6b9c73`) and
  [#372](https://github.com/shihaab453/flagmark/pull/372)
  (`ff384f174cff502bf7e024828113dbbccb22a9e5`).
- **FlagMark human hints under `flagmark` invocations.** Human-readable hint
  and next-step text printed by `flagmark experiment ...` uses FlagMark command
  spellings (for example `flagmark experiment rehash`), while legacy
  `runevidence` output keeps its historical spellings and JSON `hint` and
  `note` fields stay byte-identical. Landed in PRs
  [#366](https://github.com/shihaab453/flagmark/pull/366)
  (`fb2471ab94824f3fc7475a05ca2c9eecef418949`) and
  [#371](https://github.com/shihaab453/flagmark/pull/371)
  (`ab09ad449d41bf1479dae85823ea98db2c2f6a43`).

### CI verification recipe and composite Action

- **Copy-paste GitHub Actions verification recipe.** An opt-in example workflow
  pins FlagMark for one explicit experiment or workspace path, with documented
  isolation, input and output boundaries. See
  [Running FlagMark in GitHub Actions CI](ci-verification.md). Landed in PRs
  [#349](https://github.com/shihaab453/flagmark/pull/349)
  (`79708bbe7b10a0bafa23655aa0986e8c4715f358`) and
  [#353](https://github.com/shihaab453/flagmark/pull/353)
  (`840e65ef4d7bacddfec58fb6dc20098028c1c02c`).
- **Composite FlagMark verification Action and bounded summary.** The shipped
  `.github/actions/flagmark-verify` Action runs the read-only validator through
  a fixed Python launcher, emits bounded and sanitized Markdown summaries,
  hardens broken-pipe exit handling and stays opt-in outside this repository's
  workflows. Landed in PRs
  [#358](https://github.com/shihaab453/flagmark/pull/358)
  (`37c614b9a304ef65df2bb39c62f89ce48f33f311`),
  [#364](https://github.com/shihaab453/flagmark/pull/364)
  (`eddaed20deff30219fc4f29b0f9d56c9e62324cc`),
  [#365](https://github.com/shihaab453/flagmark/pull/365)
  (`ebd14b0c5fbaf8796e672c0e05887cc383eeb9f0`) and
  [#369](https://github.com/shihaab453/flagmark/pull/369)
  (`975ab8bc77c113be4e9050c8d48d9005d6639ed8`).

### Streaming, compact-state and scale work

The post-`0.2.0a2` scale and streaming series landed before and during the
2026-12-20 priority queue:

- Workspace JSON and text outputs stream or group more work in place:
  streamed `runs --json` and large-string handling in PRs
  [#321](https://github.com/shihaab453/flagmark/pull/321)
  (`05a94b3c5f3cd9eb432e41884adac1c0903cadd6`) and
  [#338](https://github.com/shihaab453/flagmark/pull/338)
  (`95303d85100980bf57c97032be39fc5ed549e392`); one-pass workspace runs text
  in [#325](https://github.com/shihaab453/flagmark/pull/325)
  (`f7c589156f57cc800a6859453e46701d31c75efd`); matrix cell JSON, workspace
  matrix text and latest-row grouping in PRs
  [#323](https://github.com/shihaab453/flagmark/pull/323)
  (`35c64ffd0ebfd3763472978eeb0bb7df1edf18f6`),
  [#331](https://github.com/shihaab453/flagmark/pull/331)
  (`53abd24890a1c391efc1513ff84cb70e70e3014d`) and
  [#333](https://github.com/shihaab453/flagmark/pull/333)
  (`4583ebef9198c8ff3773e212f2f8ed6f427c825b`); single-manifest matrix JSON
  streaming gated to Python before 3.13 in PRs
  [#335](https://github.com/shihaab453/flagmark/pull/335)
  (`2b952083ae507af63b8ef0f46ac841cd8bba8f3f`) and
  [#336](https://github.com/shihaab453/flagmark/pull/336)
  (`d7b49cf5c9c612a7bfc08b38721d4381578e293d`); and bounded
  single-manifest runs text JSON prefixes in PRs
  [#339](https://github.com/shihaab453/flagmark/pull/339)
  (`8291777c7cac6627811e3bd9899553f3820ca4f2`) and
  [#340](https://github.com/shihaab453/flagmark/pull/340)
  (`9056ba51b4927fa569f6390007e9c4a96eb39efc`).
- Compact graph detail state retention in PR
  [#327](https://github.com/shihaab453/flagmark/pull/327)
  (`125949b2651f3cd697a85fb05f6f9ef807c0507e`), compact report baseline target
  state in PR [#329](https://github.com/shihaab453/flagmark/pull/329)
  (`2fbf7f87f56f89584986eb1ac19bb6484d0bfc80`) and report impact state-closure
  reuse in PR [#346](https://github.com/shihaab453/flagmark/pull/346)
  (`33625ebcf7c6cc7498f8a610e7307869eebd8574`).
- Discover and init member-manifest read caps in PR
  [#343](https://github.com/shihaab453/flagmark/pull/343)
  (`24747c680c8a9a475c8dc4754b5d7d45ac6dafe6`), discover preflight coverage
  tests in PR [#341](https://github.com/shihaab453/flagmark/pull/341)
  (`ddc44f366b82dd4e9dbbd94557886c3122e8d4bd`), and precision documentation
  follow-ups in PR [#344](https://github.com/shihaab453/flagmark/pull/344)
  (`8542518fbad0f880a841002b5e0cf0f79817c6c0`).
- Documentation, release-state corrections and test coverage landed in PRs
  [#347](https://github.com/shihaab453/flagmark/pull/347)
  (`854561fbd0b4d369ab583941d424c4ff680c14ba`),
  [#350](https://github.com/shihaab453/flagmark/pull/350)
  (`cb0cdcfb61fb1c6c543ae19acbac12997744929d`),
  [#351](https://github.com/shihaab453/flagmark/pull/351)
  (`2ed096d588147a91717d664712a1b850fd36f5a5`),
  [#373](https://github.com/shihaab453/flagmark/pull/373)
  (`f2be3c988a7e9abab6a7e2a48fad9ec7d2ce0191`, Windows PowerShell walkthrough
  for the Celeste tutorial), [#374](https://github.com/shihaab453/flagmark/pull/374)
  (`dab306b44d79eb969c77fefd96536822b3ad0b5a`, end-to-end feature acceptance
  matrix) and [#375](https://github.com/shihaab453/flagmark/pull/375)
  (`e7c2b53e9f521a1aa786cbeecbfe1138d10aa4c0`, batch writer atomicity crash and
  race coverage).
- Design and RFC pages are recorded in PRs
  [#320](https://github.com/shihaab453/flagmark/pull/320),
  [#322](https://github.com/shihaab453/flagmark/pull/322),
  [#324](https://github.com/shihaab453/flagmark/pull/324),
  [#326](https://github.com/shihaab453/flagmark/pull/326),
  [#328](https://github.com/shihaab453/flagmark/pull/328),
  [#330](https://github.com/shihaab453/flagmark/pull/330),
  [#332](https://github.com/shihaab453/flagmark/pull/332),
  [#334](https://github.com/shihaab453/flagmark/pull/334),
  [#337](https://github.com/shihaab453/flagmark/pull/337),
  [#339](https://github.com/shihaab453/flagmark/pull/339),
  [#342](https://github.com/shihaab453/flagmark/pull/342),
  [#345](https://github.com/shihaab453/flagmark/pull/345),
  [#348](https://github.com/shihaab453/flagmark/pull/348),
  [#349](https://github.com/shihaab453/flagmark/pull/349),
  [#354](https://github.com/shihaab453/flagmark/pull/354),
  [#355](https://github.com/shihaab453/flagmark/pull/355),
  [#357](https://github.com/shihaab453/flagmark/pull/357),
  [#360](https://github.com/shihaab453/flagmark/pull/360),
  [#363](https://github.com/shihaab453/flagmark/pull/363),
  [#365](https://github.com/shihaab453/flagmark/pull/365),
  [#366](https://github.com/shihaab453/flagmark/pull/366) and
  [#368](https://github.com/shihaab453/flagmark/pull/368).

## Work deliberately skipped or parked

- **Q18 source-value capture: skipped, not justified.** The Q17 measurement and
  RFC ([PR #363](https://github.com/shihaab453/flagmark/pull/363),
  `fb76b74c62145b59ec5ac30bab32826556889ee4`) found the measured gain trivial
  relative to the schema and surface cost, so Q18 was not implemented.
- **Q29 CI timing optimisation: skipped after measurement.** The private
  three-run measurement found pip caching already enabled, tests dominating
  wall time and no safe meaningful optimisation that preserves all six required
  contexts. CI timing and the residual timeout risk remain unchanged.
- **Q30 scale residuals: parked without a reopening trigger.** No code or
  configuration changed.
- **Q31 old pull requests: disposition only.** PR #277 and PR #241 remain
  parked and unchanged, with no merge path proposed by the disposition review.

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
  repository's workflows. Workspace scope skips the assurance diagnostic, and
  relative link behavior on hosted run pages remains subject to a pending
  hosted check as documented in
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

## Tested state for this draft

- Preflight builds were made from a clean clone at final `main`
  `e7c2b53e9f521a1aa786cbeecbfe1138d10aa4c0` with `build==1.6.1` and
  `twine==7.0.0` on Ubuntu 24.04.4 LTS, x86_64, Python 3.12.3.
- All sixteen files (eight sdists and eight wheels) built and passed
  `python -m twine check --strict` with exit `0`; SHA-256 values are recorded in
  the owner handoff evidence. They are pre-bump `0.2.0a2` artifacts and are not
  release hashes.
- A fresh clean venv installed all eight local wheels with `pip check` clean,
  versions `flagmark 0.2.0a2` and `runevidence 0.2.0a2`, and all eight adapters
  discovered. Clean, drift and restore demos passed on the generic example and
  the `dogfood-mlp-sweep` example. The Celeste-RL tutorial fixture, batch
  authoring, validation, claim review and assurance passed from the pinned
  public Celeste-RL commit. The composite Action metadata, launcher, summary
  and recipe contract tests passed locally.
- A second fresh venv installed published `0.2.0a2` packages from PyPI. The
  adapter JSON list was byte-identical, generic and Celeste JSON/exit behavior
  matched, and the only comparable text differences were the new FlagMark hint
  and next-step spellings. New commands available only in this tree are
  `claim-correct`, `pin-bind`, `assurance-gate` and `adapters --diagnose`.
  The local preflight still reports `0.2.0a2`; bumping all eight packages is an
  owner action.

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

## Support and issues

Report problems at <https://github.com/shihaab453/flagmark/issues> and report
security issues as described in [SECURITY.md](../SECURITY.md).

FlagMark is licensed under Apache-2.0. See [LICENSE](../LICENSE).

## Complete merged pull request inventory

Merged pull requests from #320 through #375, with the exact merge commit or
squash commit in this checkout.

| PR | Merged commit | Title |
| --- | --- | --- |
| [#320](https://github.com/shihaab453/flagmark/pull/320) | `d36e89793374fb3e0a31d222ead074a4e8743832` | docs: add runs output streaming design RFC |
| [#321](https://github.com/shihaab453/flagmark/pull/321) | `05a94b3c5f3cd9eb432e41884adac1c0903cadd6` | feat: stream runs JSON output and retain one member at a time |
| [#322](https://github.com/shihaab453/flagmark/pull/322) | `55247d102c6f3b7cceaf611318ec205560d98dd9` | docs: add workspace matrix cell streaming design RFC |
| [#323](https://github.com/shihaab453/flagmark/pull/323) | `35c64ffd0ebfd3763472978eeb0bb7df1edf18f6` | feat: stream matrix JSON cells with one shared generator |
| [#324](https://github.com/shihaab453/flagmark/pull/324) | `f2f83a79d71be745b1580bfb495a465797dc4de3` | docs: add workspace runs text-mode streaming design RFC |
| [#325](https://github.com/shihaab453/flagmark/pull/325) | `f7c589156f57cc800a6859453e46701d31c75efd` | feat: render workspace runs text in one member pass |
| [#326](https://github.com/shihaab453/flagmark/pull/326) | `d2ff39a95bb8c1be07c5b848acd0e5555dfa5f0e` | docs: add graph detail compact-state design RFC |
| [#327](https://github.com/shihaab453/flagmark/pull/327) | `125949b2651f3cd697a85fb05f6f9ef807c0507e` | feat: compact graph detail state retention in single pass |
| [#328](https://github.com/shihaab453/flagmark/pull/328) | `ef9bab9d3fff6ebc63f8cad9f0255e4907c63b81` | docs: add report baseline target compact-state RFC and amendments |
| [#329](https://github.com/shihaab453/flagmark/pull/329) | `2fbf7f87f56f89584986eb1ac19bb6484d0bfc80` | feat: compact report baseline target state in single pass |
| [#330](https://github.com/shihaab453/flagmark/pull/330) | `52be24ab6195a9657fe91ca19db511cd04c02ef5` | docs: add workspace matrix text streaming RFC and amendments |
| [#331](https://github.com/shihaab453/flagmark/pull/331) | `53abd24890a1c391efc1513ff84cb70e70e3014d` | feat: stream workspace matrix text output |
| [#332](https://github.com/shihaab453/flagmark/pull/332) | `c0cb95176058bc4759a8df9dc95c8bcc22e23a94` | docs: add workspace matrix latest row grouping RFC |
| [#333](https://github.com/shihaab453/flagmark/pull/333) | `4583ebef9198c8ff3773e212f2f8ed6f427c825b` | feat: group workspace matrix latest rows in place |
| [#334](https://github.com/shihaab453/flagmark/pull/334) | `689aabbf1b6e7c4268702df0ed23bf6ced726aed` | docs: add single-manifest matrix JSON streaming RFC |
| [#335](https://github.com/shihaab453/flagmark/pull/335) | `2b952083ae507af63b8ef0f46ac841cd8bba8f3f` | docs: gate single-manifest matrix JSON streaming to Python before 3.13 |
| [#336](https://github.com/shihaab453/flagmark/pull/336) | `d7b49cf5c9c612a7bfc08b38721d4381578e293d` | feat: stream single-manifest matrix JSON output before Python 3.13 |
| [#337](https://github.com/shihaab453/flagmark/pull/337) | `1bdd3169ebfccfb719dcccbce24ff5558ed3a566` | docs: add runs JSON large-string streaming RFC |
| [#338](https://github.com/shihaab453/flagmark/pull/338) | `95303d85100980bf57c97032be39fc5ed549e392` | feat: stream large strings in runs JSON output |
| [#339](https://github.com/shihaab453/flagmark/pull/339) | `8291777c7cac6627811e3bd9899553f3820ca4f2` | docs: single-manifest runs text bounded-prefix RFC |
| [#340](https://github.com/shihaab453/flagmark/pull/340) | `9056ba51b4927fa569f6390007e9c4a96eb39efc` | feat: bound single-manifest runs text JSON prefixes |
| [#341](https://github.com/shihaab453/flagmark/pull/341) | `ddc44f366b82dd4e9dbbd94557886c3122e8d4bd` | test: cover discover preflight text-term and fan predictions |
| [#342](https://github.com/shihaab453/flagmark/pull/342) | `ef081d7a2e9038013e39fbd73698f4f2e85a0d8d` | docs: discover and init member-manifest cap RFC |
| [#343](https://github.com/shihaab453/flagmark/pull/343) | `24747c680c8a9a475c8dc4754b5d7d45ac6dafe6` | feat: cap discover and init member-manifest reads |
| [#344](https://github.com/shihaab453/flagmark/pull/344) | `8542518fbad0f880a841002b5e0cf0f79817c6c0` | docs: clarify scale budgets and string-model wording |
| [#345](https://github.com/shihaab453/flagmark/pull/345) | `782100f4ef3ad83fb7e56e8afd570bc9f53653e5` | docs: report impact state-closure reuse RFC |
| [#346](https://github.com/shihaab453/flagmark/pull/346) | `33625ebcf7c6cc7498f8a610e7307869eebd8574` | feat: reuse report impact state closures across findings |
| [#347](https://github.com/shihaab453/flagmark/pull/347) | `854561fbd0b4d369ab583941d424c4ff680c14ba` | docs: correct release state and contributor checks |
| [#348](https://github.com/shihaab453/flagmark/pull/348) | `578990620185426d1dadc8473caaa6c2e7df5793` | docs: add Q04 authoring error context design RFC |
| [#349](https://github.com/shihaab453/flagmark/pull/349) | `79708bbe7b10a0bafa23655aa0986e8c4715f358` | docs: add Q05 CI verification workflow design RFC |
| [#350](https://github.com/shihaab453/flagmark/pull/350) | `cb0cdcfb61fb1c6c543ae19acbac12997744929d` | docs: clarify pinned 0.2.0a1 demo archive compatibility |
| [#351](https://github.com/shihaab453/flagmark/pull/351) | `2ed096d588147a91717d664712a1b850fd36f5a5` | docs: record Python 3.11 and 3.13 compatibility smoke |
| [#352](https://github.com/shihaab453/flagmark/pull/352) | `e9c50f70121c3f013e666091ab0198610dedf6e0` | fix: add bounded authoring and batch error context |
| [#353](https://github.com/shihaab453/flagmark/pull/353) | `840e65ef4d7bacddfec58fb6dc20098028c1c02c` | docs: add copy-paste GitHub Actions verification recipe |
| [#354](https://github.com/shihaab453/flagmark/pull/354) | `0d7f0ada6a787f9ca5e5e9643d0f39b217de36c8` | docs: add Q10 assurance policy gate design RFC |
| [#355](https://github.com/shihaab453/flagmark/pull/355) | `4493a6f7372f6a8463b4c0c71dded3d169fc26e6` | docs: add Q12 claim-text correction design RFC |
| [#356](https://github.com/shihaab453/flagmark/pull/356) | `1f3ebf33960243270cae2026f9f0ce29fde0db47` | feat: add opt-in assurance policy gate |
| [#357](https://github.com/shihaab453/flagmark/pull/357) | `48204df1c2d89648a26d61ad1942950f0d6b9c73` | docs: add Q22 adapter diagnosis design RFC |
| [#358](https://github.com/shihaab453/flagmark/pull/358) | `37c614b9a304ef65df2bb39c62f89ce48f33f311` | feat: add composite FlagMark verification Action |
| [#359](https://github.com/shihaab453/flagmark/pull/359) | `1ca24d269c90413f2590b06f02ad0f1bff0ec132` | feat: add deliberate claim-text correction command |
| [#360](https://github.com/shihaab453/flagmark/pull/360) | `3939b7f9cacc298a70ad1d93de4402de8cbb429b` | docs: add Q14 structured locator batch design RFC |
| [#361](https://github.com/shihaab453/flagmark/pull/361) | `e12112166ffa4e8fe478434dea2f236ccf0e590d` | feat: accept jsonl locator objects in author-batch |
| [#362](https://github.com/shihaab453/flagmark/pull/362) | `ac5a6c2fe98edb71920ed2fec85037403e70ad81` | feat: accept csv-cell locator objects in author-batch |
| [#363](https://github.com/shihaab453/flagmark/pull/363) | `fb76b74c62145b59ec5ac30bab32826556889ee4` | docs: add Q17 source-value capture design RFC |
| [#364](https://github.com/shihaab453/flagmark/pull/364) | `eddaed20deff30219fc4f29b0f9d56c9e62324cc` | fix: harden Action broken-pipe exits and add Q08 adversarial tests |
| [#365](https://github.com/shihaab453/flagmark/pull/365) | `ebd14b0c5fbaf8796e672c0e05887cc383eeb9f0` | docs: add Q09 Action summary design RFC |
| [#366](https://github.com/shihaab453/flagmark/pull/366) | `fb2471ab94824f3fc7475a05ca2c9eecef418949` | docs: add Q25 FlagMark CLI hints design RFC |
| [#367](https://github.com/shihaab453/flagmark/pull/367) | `837d101efd00d69cf98ddc8bfdccd61b20ee5b77` | docs: add provenance-pin resolution tutorial scenario |
| [#368](https://github.com/shihaab453/flagmark/pull/368) | `462d4c017be8541b7b1bd2e576adb3d89ce698eb` | docs: add Q20 provenance-pin binding design RFC |
| [#369](https://github.com/shihaab453/flagmark/pull/369) | `975ab8bc77c113be4e9050c8d48d9005d6639ed8` | feat: add bounded readable Action summary |
| [#370](https://github.com/shihaab453/flagmark/pull/370) | `d56a75991580742f0e9e3ba744b572f1abdd7f2c` | feat: add explicit local provenance-pin binding command |
| [#371](https://github.com/shihaab453/flagmark/pull/371) | `ab09ad449d41bf1479dae85823ea98db2c2f6a43` | feat: render FlagMark human hints under flagmark invocations |
| [#372](https://github.com/shihaab453/flagmark/pull/372) | `ff384f174cff502bf7e024828113dbbccb22a9e5` | feat: add opt-in adapter diagnosis |
| [#373](https://github.com/shihaab453/flagmark/pull/373) | `f2be3c988a7e9abab6a7e2a48fad9ec7d2ce0191` | docs: add Windows PowerShell walkthrough for Celeste tutorial |
| [#374](https://github.com/shihaab453/flagmark/pull/374) | `dab306b44d79eb969c77fefd96536822b3ad0b5a` | test: add end-to-end feature acceptance matrix |
| [#375](https://github.com/shihaab453/flagmark/pull/375) | `e7c2b53e9f521a1aa786cbeecbfe1138d10aa4c0` | test: cover batch writer atomicity crash and race boundaries |
