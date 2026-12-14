# FlagMark migration inventory and compatibility assessment

Prepared 14 December 2026 as the first bounded unit of the FlagMark migration
directive. Documentation only: nothing in this change renames behaviour, files,
formats, packages or commands.

## 1. Baseline

- Repository: `shihaab453/rungraph`.
- Baseline commit inspected: `main` at `7ee99090` (the directive named
  `ef7c0ebb`; `7ee99090` adds the MLflow 3 layout documentation from #276).
- Open pull requests at inspection: #277 (public-text line splitting, approved,
  paused mid-rebase by the owner's PAUSE) and #241 (stopped, not part of any
  merge). No other branch work is active.
- Latest `main` CI run at `7ee99090`: success.
- Brand token footprint: counting tracked files at `7ee99090` whose contents
  contain a token, case-sensitively with `git grep -l` (filenames not counted):
  `runevidence` appears in 369 files, `rungraph` in 83, `RunEvidence` in 72
  and `RunGraph` in 18. The remainder of the `runevidence` count outside the
  table below is 12 tracked files: `README.md`, `CONTRIBUTING.md`,
  `pyproject.toml`, `requirements-adapters.txt` and the 8 files under
  `.claude/skills/verify-rungraph/`. `CITATION.cff` uses mixed-case
  `RunEvidence` and lowercase `rungraph` in its message and URLs.

| Area | `runevidence` | `rungraph` | `RunEvidence` | `RunGraph` |
| --- | ---: | ---: | ---: | ---: |
| `src` | 40 | 7 | 10 | 5 |
| `packages` | 32 | 1 | 27 | 0 |
| `tests` | 195 | 32 | 11 | 1 |
| `docs` | 66 | 31 | 17 | 11 |
| `examples` | 9 | 2 | 4 | 0 |
| `schema` | 11 | 0 | 0 | 0 |
| `.github` | 2 | 1 | 0 | 0 |
| `scripts` | 2 | 0 | 0 | 0 |

Most of the `runevidence` footprint is the preserved Python import namespace
(category B), not branding. A blind rename would touch persisted formats,
schemas, imports and entry points, and would break compatibility; it is out of
scope.

### Baseline artifacts, tests and packaging

Measured on a fresh checkout of `7ee99090`:

- Root distribution `runevidence` 0.1.1, Hatchling, `src/runevidence`; seven
  adapter distributions `runevidence-{hydra,mlflow,tensorboard,sacred,keras,lightning,wandb}`
  0.1.1, each requiring `runevidence>=0.1.1,<0.2.0` and registering in the
  `runevidence.adapters` entry-point group.
- All eight wheels build from local sources (exit 0); sizes and digests are
  recorded in the private baseline record. A fresh venv installing the eight
  local wheels with `--no-index --find-links` resolves with `pip check` exit 0,
  imports `runevidence` and all seven adapters, and discovers all seven entries
  in `runevidence.adapters`.
- The current CI wheel-smoke lifecycle exits 0 against the installed wheels:
  generic and adapter init/validate, workspace init/validate and a workspace
  compare.
- `runevidence --version` exits 0 and prints `runevidence 0.1.1`. `rungraph`
  has no `--version` flag and exits 2 on it; its help description names
  RunEvidence. Neither CLI mentions FlagMark.
- Default suite: 8,760 collected, 8,524 selected, 236 deselected, 8,355 passed,
  169 skipped, exit 0 in 466.15 s with the three pinned differential bases,
  `GIT_CONFIG_GLOBAL=/dev/null` and `RUNEVIDENCE_SCALE_REQUIRED=1`.
- Latest `main` CI run at `7ee99090` is success; advisory scale, wheel smoke
  and packaging jobs are green and the two pull-request-only advisories are
  skipped on a push run.

## 2. Compatibility contract (category B: retain)

These identifiers are persisted, machine-readable or importable contracts and
stay exactly as they are through the first FlagMark alpha.

| Item | Where | Value or rule |
| --- | --- | --- |
| Evidence manifest filename | `src/runevidence/models.py:95` | `runevidence.json`; backups `runevidence.json.bak`, `.bak.N` |
| Workspace filename | `src/runevidence/workspace.py:27` | `rungraph.json`; backups as above |
| Own-file and backup rule | `src/runevidence/models.py:111` `is_own_file` | manifest and backup names only; the workspace-document exclusion predicate is not on this baseline (it lives only on the paused W1 branch) |
| Schema `$id` URNs | `src/runevidence/models.py:2757` and following | `urn:runevidence:manifest:<version>` for every schema version |
| Stage, lock and ephemeral names | `src/runevidence/db_export.py:101`, `src/runevidence/directory_publication.py:93`, `src/runevidence/directory_cooperative_apply.py:63` | `.runevidence-stage-`, `.runevidence-s4-stage-`, `.cooperative-writer.lock` |
| Frozen schemas | `schema/` (11 files) | `runevidence.schema.json`, `runevidence-0.2.schema.json` to `0.11`; byte-pinned by `tests/test_schema_freeze.py` |
| JSON format discriminators | `src/`, `packages/` | 36 quoted string literals of the shapes `runevidence-*-v1` and `rungraph-*` in `src` (none defined in `packages`; one TensorBoard test uses `runevidence-directory-v1` as a fixture string; counting literals only, excluding the seven adapter distribution names), plus the dynamic `f"rungraph-{command}"` at `src/runevidence/rungraph_cli.py:787`, which produces `rungraph-claim`, `rungraph-member` and `rungraph-relationship`; examples: `runevidence-directory-v1`, `runevidence-db-*-v1`, `rungraph-workspace`, `rungraph-patch` |
| Comparability format discriminators | `src/runevidence/comparability.py:19-21,590` | `pc25-comparability-input-v1`, `pc26-comparability-input-v2`, `pc26-comparability-result-v2`, `pc27-comparability-public-v1`; no `runevidence` or `rungraph` prefix, still persisted formats |
| Wire identifiers | `src/runevidence/directory_hashing.py:34`, `src/runevidence/run_fingerprint_v2.py:47`, `src/runevidence/directory_cooperative_apply.py:232`, `src/runevidence/rungraph_cli.py:300`, `src/runevidence/comparability.py:390` | `b"RunEvidence.directory\x00v1\x00"`, `b"runevidence\nrecorded-manifest-v2\n0.2\n"`, lock text `runevidence cooperative writer lock v1`, `digraph rungraph {`, JSON key `integrated_into_rungraph`, and the parent store name prefix `runevidence-staging-test-<32 hex>` at `src/runevidence/_experimental_versioned_manifest.py:35`; these are hash inputs, lock bodies, output keys and store names, unchanged |
| Python import namespace | `src/runevidence`, `packages/runevidence-*` | `runevidence`, `runevidence_<adapter>` unchanged |
| Adapter entry-point group | adapter `pyproject.toml` files | `runevidence.adapters` unchanged; entry names `hydra`, `mlflow`, `tensorboard`, `sacred`, `keras`, `lightning`, `wandb` |
| Console commands | root `pyproject.toml` `[project.scripts]` | `runevidence = runevidence.cli:main`, `rungraph = runevidence.rungraph_cli:main` stay |
| Exit-code meanings and JSON contracts | `src/runevidence/cli.py`, `rungraph_cli.py`, checks | unchanged |
| SQLite hold | database modules and docs | JSON/workspace documents remain sole authority; no cutover, dual-write or automatic migration |
| Test-only environment variables | `.github/workflows/ci.yml`, `tests/`, adapter tests | 42 distinct `RUNEVIDENCE_*` names, none in `src`; CI sets five: the three base paths, `RUNEVIDENCE_SCALE_REQUIRED` (ci.yml:154) and `RUNEVIDENCE_SCALE_PRE_CAP_READ` (ci.yml:158); the rest are test switches such as `RUNEVIDENCE_DIRECTORY_BACKEND` and `RUNEVIDENCE_DB_ROOT`. `RUNGRAPH_ROUTES` is a Python tuple in the tests, not an environment variable. |
| Directory, fingerprint, locator, patch formats | `src/`, `schema/` | unchanged |
| Safety guarantees | scanners, checks, recovery, authoring | unchanged: symlink and hardlink refusals, stale-write guards, caps, no false-clean validation |

## 3. Category A: public branding to change to FlagMark

Present-tense, user-facing copy and metadata. Each item is a bounded edit, not a
global replace.

| Surface | Paths | Representative old strings | Notes |
| --- | --- | --- | --- |
| Project metadata | `pyproject.toml` | `name = "runevidence"`, description, `Homepage`/`Repository`/`Issues` to `shihaab453/rungraph`, keywords | Distribution rename is unit 3 and atomic with the adapters; URLs change after the owner-approved GitHub cutover |
| Adapter metadata | `packages/runevidence-*/pyproject.toml` | `name = "runevidence-<tool>"`, `dependencies = ["runevidence>=0.1.1,<0.2.0", ...]`, `keywords` containing `runevidence`, comments naming RunEvidence | Unit 3: new distribution names and `flagmark` core requirement; import packages and entry-point group unchanged |
| Console entry point | `pyproject.toml` `[project.scripts]` | only `runevidence` and `rungraph` today | Unit 2 adds `flagmark = runevidence.flagmark_cli:main`; old scripts stay |
| CLI identity | `src/runevidence/cli.py:4112`, `rungraph_cli.py:876`, `src/runevidence/__init__.py:3` | `prog="runevidence"`, `prog="rungraph"`, description `Offline workspace composition over RunEvidence manifests.`, `__version__ = "0.1.1"` | Legacy commands keep their `prog` and `--version` output; the new wrapper presents FlagMark |
| README front door | `README.md` (1,633 lines, 110 KB) | `# RunEvidence`, badge URLs to `shihaab453/rungraph`, "RunEvidence checks an ML experiment folder", `runevidence.json`, `rungraph.json` | Unit 4: new headline, tagline, one captured mismatch demo, install block, how it compares with MLflow, W&B and DVC, links to long-form pages; keep every legacy filename and command example technically correct |
| Citation | `CITATION.cff` | message "If you use RunEvidence or rungraph in your work...", title `RunEvidence / rungraph`, repository URL | Unit 4, with URLs finalised only after the cutover |
| Community and security docs | `CONTRIBUTING.md`, `SECURITY.md` | old product name and repository links | Unit 4 |
| Current guides | `docs/adapters.md`, `docs/platform.md`, `docs/tensorboard-guide.md`, `docs/rungraph-workspace.md`, `docs/fingerprint-formats.md`, `docs/authoring-files.md`, `docs/comparability-schema-0.2.md`, `docs/directory-artifacts-foundation.md` | present-tense RunEvidence / RunGraph instructions and cross-links | Update brand sentences only; keep commands, filenames and formats |
| Release notes draft | `docs/alpha-release-notes-draft.md` | `# RunEvidence alpha release notes (draft)` | Reconcile for FlagMark alpha in unit 5 |
| Examples index and READMEs | `examples/*/README.md`: 9 README files across 13 example folders, with no `examples/README.md` index | `runevidence validate ...`, `rungraph report ...` | Show `flagmark experiment ...` and `flagmark workspace ...` only after the wrapper exists and is tested; keep the legacy commands valid, and never rename the manifests inside the examples |
| Adapter long descriptions | `packages/runevidence-*/README.md` (7 files) | old product name and `runevidence-*` distribution names in all seven; the MLflow README also carries `shihaab453/rungraph` URLs | Unit 4 updates the brand and URLs for the new distribution names; keep the compatibility note and the import package names accurate |
| CI display and packaging job | `.github/workflows/ci.yml` | job names, `SPECS` at lines 229 to 238, `ENTRY` at lines 239 to 248 (eight entries including core, each a `(section, name, target)` tuple and no source path), core `.[dev]` installs at lines 77 and 176, adapter source installs at lines 82 and 179, packaging metadata checks at lines 433 to 441 (Requires-Dist and the core version pin) and entry-point and console-script checks at lines 442 to 450 (446 to 450 without the configparser setup), the adapter wheel-build loop at line 542 and the installed-command checks at lines 551 and 552 onward, wheel-smoke build and install at lines 541 to 546 and the installed-command steps from line 547 onward | Unit 2 must update the core console-script assertion at line 449, which currently requires exactly `{"runevidence", "rungraph"}`; unit 3 updates the packaging tuples and smoke steps atomically; badge URLs in README are unit 4 after the cutover |
| Assets and templates | `assets/icon.svg`, `.github/PULL_REQUEST_TEMPLATE.md` | icon is a purple square rendering a single white `R` glyph, displayed as the README logo; template has no brand | Unit 4 replaces the icon with the FlagMark mark, or keeps it only if the owner chooses to; the template needs no change |
| Local adapter install list | `requirements-adapters.txt` | `-e .` plus six adapter paths (hydra, mlflow, tensorboard, sacred, keras, lightning); wandb is absent | Unit 3 reviews this list with the distribution rename; directories or distribution names may move together, while the Python packages stay |
| Developer skill tooling | `.claude/skills/verify-rungraph/` (8 files) | `verify-rungraph` skill driving `runevidence` and `rungraph` CLIs | Not shipped in wheels; update brand wording only after the CLI wrapper exists, and keep the legacy command names valid |

New public note required in unit 4, in the README and docs:

> FlagMark was previously developed as RunEvidence / RunGraph. Existing
> evidence manifests retain their original filenames and formats for
> compatibility.

## 4. Category C: historical references to preserve

These records describe what existed at the time and must not be rewritten as if
FlagMark existed then. They keep their old names, commit SHAs and URLs even
after the repository rename, subject only to redirects.

- Design RFCs under `docs/` with `-rfc.md` or design-record names: 41 `-rfc.md`
  files plus other design records. `docs/rungraph-workspace.md` is both a current
  guide (its brand copy is category A) and a historical design record (its
  provenance text is category C), so it appears in both lists. The records
  include `docs/rungraph-workspace.md` history, `docs/mlflow-environment-rfc.md`,
  `docs/db-check-export-load-rfc.md`, `docs/directory-authoring-s4-rfc.md`,
  `docs/comparability-*-rfc.md`, `docs/full-set-decomposition-rfc.md`,
  `docs/row-route-streamed-load-rfc.md`, `docs/pre-cap-read-rfc.md`.
- Test and qualification histories: `docs/qualification.md` past-run rows,
  `docs/product-completion.md` delivered records, recorded gate and review
  records under `progress/` (private, unchanged), `docs/dogfood-*-20261025.md`,
  `docs/comparability-*-dogfood-*.md`, `docs/comparability-0.2-stabilization-*.md`,
  `docs/runevidence-weekend-mvp-20261025.md`.
- Baseline commit citations, benchmark and memory numbers, fixture provenance
  comments and schema change histories in source and tests that name the old
  project.
- Git history itself: no history rewrite.

## 5. Category D: unresolved decisions, owner or panel input needed

These are not blockers to writing the inventory; each blocks a later unit or
publication step.

1. **PyPI names and ownership (decision gate for unit 3 publication).** On 14
   December 2026 the PyPI JSON endpoint returned 404 for `flagmark`,
   `flagmark-hydra`, `flagmark-mlflow`, `flagmark-tensorboard`,
   `flagmark-sacred`, `flagmark-keras`, `flagmark-lightning` and
   `flagmark-wandb`, and also 404 for `runevidence` and `rungraph` (nothing has
   been published). A 404 project page is not proof that an upload will succeed
   or that the owner controls the name; PyPI can reserve or reject names for
   policy reasons. No placeholder upload will be made. The owner must confirm
   namespace control or attempt a real first upload with the chosen name before
   the distribution rename is committed to publication.
2. **GitHub repository name.** `shihaab453/flagmark` returns 404 and no
   FlagMark-named repository exists in the account. The rename is owner-only
   and must be scheduled at a controlled cutover. GitHub redirects ordinary
   repository URLs after a rename but does not redirect references to actions,
   and no released action exists yet. Checked for this inventory: the live
   repository name and basic availability only; Pages, webhooks, deploy keys,
   branch protections, rulesets, required status contexts, GitHub Apps,
   package links and OIDC publisher configuration still need an explicit
   pre-cutover audit.
3. **Domain and trademark.** `flagmark.com` resolves; `flagmark.dev`,
   `flagmark.io` and `flagmark.org` have no A record, which does not prove they
   are unregistered. No registration check or UK trademark search was
   performed, and this inventory makes no clearance claim. The owner should
   decide whether a domain is needed before any public link uses one, and run
   the UK IPO search before hard-to-reverse commitments.
4. **Alpha version policy.** The core is `0.1.1`, nothing is on PyPI, and the
   directive forbids overwriting or downgrading published versions. Choose and
   document the first FlagMark version, for example `0.2.0a1`, before unit 3
   metadata is written.
5. **Adapter publication scope.** All eight distributions can be built and
   installed from local wheels; whether all eight, or core alone with documented
   adapter paths, are published is an owner release decision gated by name
   availability and dependency order. No `flagmark[mlflow]` extras.
6. **CITATION and URL timing.** `CITATION.cff`, `pyproject.toml` URLs, badges
   and README links should not point at `shihaab453/flagmark` before the
   rename. They keep the old URL until the cutover unit.
7. **Human-readable messages naming RunEvidence.** Several CLI messages and
   docstrings say "RunEvidence", for example `src/runevidence/cli.py:184` and
   `:198` (writer lock) and `rungraph_cli.py:876` (description). Changing them
   is branding of human text; it risks test and doc drift and is not required
   for the command alias. Default proposal: keep legacy command output
   unchanged in the first alpha and name FlagMark only in the wrapper's own
   help and version. Owner or panel can ask for a later pass.
8. **README split scope.** The README must become the front door while the long
   reference stays discoverable. The exact pages to create under `docs/` and the
   sections to move should be fixed in unit 4 before editing, because
   `tests/test_docs_contract.py` pins route names and schema links in
   `README.md`.
9. **Paused #277.** The approved public-text line-splitting PR was mid-rebase
   when the owner's PAUSE arrived. The migration must not rename underneath it;
   either land it on `main` first or keep it untouched until resume. This is a
   coordination choice, not a FlagMark design question.

## 6. Tests, CI and generated files that encode the old identity

These matter for units 2 to 5 and must be updated deliberately, not by search
and replace.

- `tests/test_docs_contract.py`: asserts `runevidence <route>` and
  `rungraph <route>` appear in `README.md`, that schema pages are linked from
  the README, and that the workspace guide is linked. The README rewrite must
  keep these links or the test must change in the same unit.
- `tests/test_schema_freeze.py`: byte-pins the 11 `schema/runevidence*.json`
  files. No rename.
- `tests/test_repo_hygiene.py` and the adapter test suites: import
  `runevidence` and `runevidence_*` (unchanged), and some assert distribution
  metadata or entry-point names.
- `.github/workflows/ci.yml`: hard-codes the eight distribution names in
  `SPECS` at lines 229 to 238 and the eight entry-point tuples (core plus seven
  adapters) in `ENTRY` at lines 239 to 248, which hold section, name and target
  but no source paths. It installs the adapter packages from source in the test
  job at line 82 and the scale-memory job at line 179, builds wheels in the
  packaging job, runs the wheel smoke from line 541, checks packaging metadata
  at lines 433 to 441 and entry points and console scripts at lines 442 to 450,
  and runs the installed commands at lines 551 and 552 onward.
- `requirements-adapters.txt`: the editable install list for core and six
  adapters; unit 3 reviews it with the distribution rename. The CI packaging
  items above move together in unit 3, except the console-script assertion which
  unit 2 widens.
- `scripts/refresh_counts.py`: `COUNT_PAGES` at lines 172 to 175 rewrites the
  protected counts blocks in `docs/qualification.md`,
  `docs/scale-measurement.md` and `docs/full-set-decomposition-rfc.md`; it does
  not write the pin-guard record, whose counts are edited with the page. No
  brand names, but any doc move that changes a page path needs its target
  updated.
- `examples/*/runevidence.json`, `rungraph.json`, fixtures and generated example
  reports: persisted category B files. Do not rename them.
- `progress/` records and the baseline record: private, historical, unchanged.
  This inventory is a tracked `docs/` file, not a private progress record.

## 7. Compatibility assessment and recommended sequence

The migration is low-risk for the engine and medium-risk for packaging. The core
evidence engine needs no code change for the CLI alias, and none of the
non-negotiable items in section 0 of the directive are touched by units 1 or
4, and unit 2 only adds an entry point. The risk concentrates in unit 3: eight interdependent distributions, a
hard-coded CI packaging job, and a clean-install surface.

| Unit | Scope | Risk | Gate before merge |
| --- | --- | --- | --- |
| 1 | This inventory, external availability checks, baseline record | none (docs) | documentation checks and the owner's decisions in section 5 |
| 2 | `flagmark` thin dispatcher, compatibility nodes, old commands untouched; update the CI console-script assertion at `.github/workflows/ci.yml:449` so `flagmark` is allowed alongside the two legacy scripts | low | equivalence tests for outputs, exit codes and side effects; packaging-advisory job green with the third script; panel review |
| 3 | Atomic distribution rename across core and seven adapters, CI and wheel smoke | high | local build of all eight wheels, fresh-venv install, `pip check`, adapter discovery, all three CLIs; owner confirmation of PyPI name before any publication |
| 4 | README front door, tagline, captured demo, migration note, metadata and citation, current docs brand | medium (docs contract, links) | docs-contract suite, link and route checks, captured output verified from the built wheel |
| 5 | Release qualification, clean install, release notes, candidate freeze | medium | full suite and required CI on the candidate SHA; owner release sign-off |
| 6 | GitHub rename, tag, Trusted Publisher, PyPI upload | owner-only | explicit owner authorisation; post-cutover verification from the published artifact |
| 7 | Optional GitHub Action | later | measured demand; not an alpha blocker |

Nothing in this inventory changes the US spelling of code, command names, exit
codes, stored bytes or schemas. The next bounded action after owner review of
the decisions in section 5 is unit 2, the thin `flagmark` dispatcher with
equivalence tests.
