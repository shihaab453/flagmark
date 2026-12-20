# Supported CI verification workflow and minimal Action RFC

Status: design proposal, documentation only. Nothing in this document changes
source, tests, schemas, adapters, workflows, release automation or runtime
behaviour. It is written against `main` at
`33625ebcf7c6cc7498f8a610e7307869eebd8574` (FlagMark `0.2.0a2`). Security
classification: design gate and security-adjacent because GitHub Actions would
execute checks over untrusted pull request contents and because install,
pinning and trust boundaries are involved. The eligible review panel is the
security-adjacent panel; no implementation is authorised until that panel
unanimously accepts this RFC.

## 1. Summary and decisions

FlagMark already has a read-only validator with a stable `0`/`1`/`2` exit
contract. What is missing is a supported, opt-in way to run that validator in
continuous integration without trusting the checked-out repository, without
granting write access, and without turning a missing package, a platform
refusal or an unverified source into a green check.

This RFC proposes three bounded steps:

1. A copy-paste GitHub Actions workflow recipe shipped as a non-executing
   example under `examples/ci/`, with documentation in
   `docs/ci-verification.md`. It uses `pull_request`, read-only permissions,
   an explicitly pinned FlagMark version, one explicit scope and path, and
   strict read-only validation. This is Q06.
2. A minimal composite GitHub Action shipped under
   `.github/actions/flagmark-verify/` in a later implementation PR. It accepts
   `scope`, `path`, `strict`, and exactly one of an exact FlagMark version or a
   full 40-hex source revision. It invokes the installed CLI with fixed argv,
   exposes safe status outputs, fails closed, and never writes to the
   repository. This is Q07.
3. No change to the CLI. `validate` and `workspace validate` keep their
   commands, flags, default text and JSON output, warning rules and exit
   codes. No schema, finding code, workflow under `.github/workflows/` or
   release workflow changes are proposed.

The workflow and Action report `0` as clean validation, `1` as evidence
findings (or strict warnings), and `2` as "could not check" for usage, load,
install, platform and Action-level failures. A green result means the recorded
evidence is consistent with its manifest under the selected checks. It never
means the experiment is scientifically valid, reproducible, fresh or fairly
compared.

## 2. Current-code and workflow inventory

### 2.1 Validator commands and exit meanings

The public entry point is `flagmark`, whose two scopes delegate without
reimplementing command behaviour:

- `flagmark experiment <args...>` delegates to the existing `runevidence`
  command.
- `flagmark workspace <args...>` delegates to the existing `rungraph` command.
- The scope is always explicit. There is no combined `flagmark validate`, and
  an unknown or missing scope prints a fixed scope error to stderr and exits
  `2`.

The two routes in scope are:

| Route | Command form | Accepted options | Writes |
| --- | --- | --- | --- |
| Experiment | `flagmark experiment validate PATH` | `--json`, `--redact-manifest-path`, `--strict`, `--directory-artifacts`, `--summary-only` (requires `--json`) | Nothing |
| Workspace | `flagmark workspace validate ROOT` | `--json`, `--strict`, `--directory-artifacts` | Nothing |

`PATH` may be an experiment folder containing `runevidence.json` or a manifest
file. `ROOT` is a folder containing `rungraph.json` and the member
experiments. The documented contract in `docs/cli-reference.md` and the
module docstrings in `src/runevidence/cli.py` and
`src/runevidence/rungraph_cli.py` define the exit meanings:

| Exit | Experiment `validate` | Workspace `validate` |
| --- | --- | --- |
| `0` | No errors. Warnings are allowed unless `--strict` was passed. | No member evidence errors, no member load errors and no strict warnings. |
| `1` | Evidence errors, or any warning when `--strict` is passed. Examples include `hash-mismatch`, `result-value-mismatch`, `claim-at-risk`, and strict `result-unverified`, `result-unverifiable` or `claim-unverified` warnings. | Evidence errors in any member, or any member warning when `--strict` is passed. Claim labels may show `at-risk`. |
| `2` | The check could not run: missing, unreadable or schema-invalid manifest, bad arguments or scope, or another load failure. | Workspace or member load failure, usage failure, missing `rungraph.json` or missing member manifest. A workspace load error uses the existing `rungraph-error` JSON envelope. |

`--strict` changes only the exit rule for warnings; it does not change which
checks run, the wording of findings, or the JSON schema. Default output stays
unchanged by this RFC.

Experiment text output starts with `Checking <manifest path>`, lists findings,
and ends with `OK: ... (exit 0)`, `FAIL: ... (exit 1)` or
`INVALID: manifest could not be checked (exit 2)`. With `--json`, the report
carries `ok`, `exit_code`, counts and findings; `--summary-only` prints only
counts and `exit_code`. Workspace text output prints one line per member with
error and warning counts, claim labels, and `OK: exit 0` or `FAIL: exit 1`.
Workspace `--json` prints a `rungraph-validate` document with `exit_code`;
load and usage failures print a `rungraph-error` document and exit `2`.

Read-only guarantees are part of the contract:

- `validate`, `validate-batch`, `inspect` and `adapters` never write anything.
- `workspace validate` never rewrites the workspace document or a member
  manifest; only the workspace authoring commands write `rungraph.json`.
- FlagMark is offline. No command reads a network, launches a job, executes an
  experiment file or deserialises model weights.
- `--directory-artifacts` is a separate experimental opt-in and is not used by
  this workflow design.

### 2.2 Existing workflows and action pinning

There are two workflows in `.github/workflows/`:

- `ci.yml` uses `push` on `main`, `pull_request`, and `workflow_dispatch`,
  with top-level `permissions: contents: read`, concurrency cancellation,
  regular non-editable installs, Linux and Windows jobs, Python 3.10 and 3.14,
  minimum dependency jobs, an advisory macOS job, and advisory scale, packaging,
  wheel-smoke, durability, mutation-proof and public-text jobs. Its
  `public-text-advisory` job passes pull request title and body through `env`
  variables into a Python program rather than interpolating them into shell,
  which is the right precedent for untrusted input handling.
- `release.yml` is a trusted publishing workflow with job-scoped
  `id-token: write` only where publishing is required. Unlike `ci.yml`, its
  third-party actions are pinned to full commit SHAs with version comments:
  `actions/checkout`, `actions/setup-python`, `actions/upload-artifact`,
  `actions/download-artifact` and `pypa/gh-action-pypi-publish`.
  `ci.yml` currently uses major tags such as `actions/checkout@v7` and
  `actions/setup-python@v7`.

There is no shipped reusable Action today: no root or nested `action.yml`, no
composite or JavaScript action, and no Action example. `.github/` contains only
the two workflows, `.github/constraints-minimum.txt` and the pull request
template. This RFC does not modify either workflow, the constraints file, the
release workflow, branch rulesets, tags or publisher configuration.

### 2.3 Docs, install pins and platform references

- `README.md` tells users to install the published alpha with explicit pins,
  for example `pip install "flagmark==0.2.0a2"`, and each adapter with its own
  matching pin. It documents `flagmark experiment validate` and
  `flagmark workspace validate`, including the `0`/`1`/`2` meanings.
- `docs/cli-reference.md` is the route, flag, exit-code and machine-output
  reference. It documents `validate`, `workspace validate`, `validate-batch`,
  `--strict`, `--json`, `--summary-only` and the finding-code table.
- `docs/limits-and-platform.md` states that a clean result is consistency, not
  truth; documents Python 3.10 or newer, CI platform coverage, bounded input,
  directory artifacts, POSIX-only adapters and offline behaviour.
- `docs/platform.md` records the adapter matrix: `generic`, `hydra`, `mlflow`
  and `tensorboard` are available on Linux and Windows; `keras`,
  `lightning`, `sacred` and `wandb` are refused on Windows because they need
  POSIX directory-descriptor reads. The workspace layer works on Windows for
  composition, validation, reports and comparison. Directory artifacts are
  Linux/ext4 only.
- `docs/claim-review-and-assurance.md` documents `assurance` and
  `claim-review`. `assurance` is read-only and reports
  `declared_unverified_provenance_pins`, `unsupported_or_unknown_upstream_evidence`
  and `results_value_verified`; its process exit is `0` for a completed report
  even when declared-only pins exist, and `2` only when it cannot load or
  report.
- `docs/rungraph-workspace.md` documents workspace exit codes and JSON
  envelopes. `CONTRIBUTING.md` and `docs/qualification.md` describe the current
  CI matrix and qualification evidence; Q01 owns stale current-tense wording
  there and is not changed by this RFC.

## 3. Opt-in read-only CI verification design

### 3.1 Workflow shape

A user copies the example from `examples/ci/github-actions-verify.yml` into
their own repository as `.github/workflows/flagmark-verify.yml`. It is not
placed under FlagMark's `.github/workflows/`, so it never runs automatically
in the FlagMark repository and cannot weaken FlagMark's own required checks.

The workflow has these mandatory properties:

- Trigger: `pull_request`. No `pull_request_target`, no workflow run from a
  forked head with repository secrets, no `issue_comment` command execution.
- Permissions: top-level and job-level `permissions: contents: read` only. No
  `contents: write`, `pull-requests: write`, `issues: write`, `packages:
  write`, `id-token: write` or `actions: write`.
- Checkout: pinned `actions/checkout` by full commit SHA with
  `persist-credentials: false`, so the job token is not stored in the checkout
  and the checkout cannot push.
- Python: pinned `actions/setup-python` by full commit SHA, Python 3.10 or
  newer. Python 3.12 is the default example because it is the widest tested
  middle version.
- Install: one explicit exact FlagMark version pin in an environment variable,
  installed with `python -m pip install --disable-pip-version-check --no-input
  "flagmark==${FLAGMARK_VERSION}"`. No unpinned `flagmark`, no `--upgrade` to
  latest, no pre-release fallback, no URL or local path, no adapter
  auto-install and no mutable branch or tag.
- Validation: one explicit `FLAGMARK_SCOPE` (`experiment` or `workspace`) and
  one explicit `FLAGMARK_PATH`. The command is
  `flagmark "${FLAGMARK_SCOPE}" validate --strict -- "${FLAGMARK_PATH}"`.
  The `--` terminator ensures a path beginning with `-` is still a path.
- Strict default: `--strict` is always passed by the recipe and by default by
  the Action. A caller may opt out by setting `strict: "false"` on the Action
  and changing the recipe line, but the documentation marks that choice as
  weaker because warnings no longer fail.
- Failure propagation: no `continue-on-error`, no `|| true`, no ignored exit
  code, and no `if: always()` success rewrite. Any nonzero step fails the job.
- Timeout: a job `timeout-minutes` guard (10 minutes in the example) prevents a
  hung install or check from occupying a runner indefinitely. Timeout or
  cancellation is a failed or cancelled job, never green.
- Output: job logs only. No PR comments, no check-run annotations derived from
  untrusted text, no artifacts uploaded, no data uploaded, no telemetry.
- No repository writes: the workflow never runs `init`, `rehash`, `add`,
  `migrate`, `conditions`, `rescan`, `patch`, `db-import`, `db-export` or any
  other writer. It does not generate or repair a manifest.

The example also contains an experiment-scope diagnostic step after a
successful validation:

```bash
flagmark experiment assurance -- "${FLAGMARK_PATH}"
```

It is read-only, skipped for workspace scope and does not change the gate
result for a completed report. Its purpose is to make assurance categories
visible in the log, including declared-only provenance pins and results whose
values were not locator-verified. If assurance itself exits `2`, the job fails
with the error code, so a broken diagnostic cannot be silently green. For
workspace scope there is no workspace-level assurance command; member warnings
are still gated by `workspace validate --strict`, and per-member assurance is
documented as a separate manual or experiment-scope check.

### 3.2 Visibility and failure behaviour

| Condition | Where it appears | Exit | Workflow / Action result |
| --- | --- | --- | --- |
| Clean manifest and unchanged evidence | `OK: 0 errors, 0 warnings (exit 0)` or workspace `OK: exit 0` | `0` | Green only for consistency under the selected checks |
| Changed metric or artifact bytes | `hash-mismatch`, `result-value-mismatch`, `claim-at-risk` or workspace member errors | `1` | Red findings; not an install or usage error |
| Warning under strict, such as `result-unverified` for a schema 0.3+ result with no locator, `result-unverifiable`, MLflow summary without the claiming adapter, `claim-unverified`, `no-digest` or `absolute-path` | Warning line, then `FAIL: ... (exit 1)` | `1` | Red findings under the default strict mode |
| Missing experiment manifest | `manifest-not-found`, `INVALID: manifest could not be checked (exit 2)` | `2` | Red could-not-check; never green |
| Missing workspace document or member manifest | `rungraph-error` JSON with `exit_code: 2` | `2` | Red could-not-check |
| Invalid scope, missing path, unknown option | Fixed scope error or argparse usage error on stderr; workspace load/usage envelope as applicable | `2` | Red could-not-check |
| Unsupported platform feature, such as directory artifacts on a non-Linux/ext4 filesystem or a POSIX-only adapter on Windows | Existing refusal or finding, for example `directory-unsafe` or an adapter refusal / unverified warning | `1` or `2` as the existing CLI defines | Red; never silently skipped |
| Unverified value or locator-less result in schema 0.3+ | `result-unverified` warning | `1` under strict, `0` only when strict is disabled | Red by default |
| Legacy 0.1/0.2 result without a locator | No `validate` warning (observed in the prototype) | `0` under strict | Visible in the experiment `assurance` diagnostic as an unverified result, not as verified; docs state this is not a locator gate |
| Declared-only provenance pin in `metadata.provenance_pins` | Not a `validate` finding; `assurance` reports `declared_unverified_provenance_pins` | `0` for `validate`; `0` for completed assurance report | Log shows the declared-only pin count; green is never described as verified provenance |
| Install failure, missing version, version mismatch, missing CLI, unsupported Python or Action input error | Action fixed error / pip error | Action maps to `2` (`status=error`) | Red could-not-check; no validation result is reported |
| Cancellation or timeout | Runner cancellation/timeout | Nonzero/cancelled | Never green; no success output |

This design does not turn `validate --strict` into a policy gate for every
assurance category. In particular, the existing CLI does not fail on a
declared-only provenance pin or on a legacy locator-less result, and the
existing `assurance` command exits `0` for a completed report with those
categories. The RFC makes them visible in CI through the assurance diagnostic
and through documentation, and explicitly forbids describing a green
validation as full provenance verification. An opt-in policy gate that fails
CI for selected declared-only pins or locator-less results belongs to Q10/Q11
and must not be inferred here.

### 3.3 Version, package index and platform policy

- An install uses exactly one of two forms:
  - an exact published FlagMark version such as `0.2.0a2`, installed from the
    configured HTTPS package index with
    `python -m pip install --disable-pip-version-check --no-input
    "flagmark==<version>"`; or
  - a full 40-hex lowercase or uppercase Git commit SHA of the FlagMark
    repository, installed from a fresh checkout of that exact revision after
    verifying `git rev-parse HEAD` matches the requested SHA.
- No form accepts a version range, wildcard, `>=`, `~=`, bare package name,
  `--pre`, `@main`, short branch name, tag, URL, local directory or extras.
  There is no fallback to latest or to a previously cached version.
- The package index is the runner's configured index, normally HTTPS PyPI.
  The workflow and Action do not add an untrusted `--extra-index-url` or
  `--find-links`. Transitive dependency pins are not invented by this RFC;
  teams that require a fully hash-locked dependency set can install FlagMark
  and its dependencies into the same Python environment before the Action or
  use their own `--require-hashes` workflow step, and the Action still
  verifies the installed FlagMark version. This limitation is documented.
- The install step is the only step that uses the network. The validation and
  assurance steps are offline inside FlagMark. No evidence is fetched from a
  remote source, and no remote service is contacted by the Action.
- Core FlagMark supports Python 3.10 or newer and its CI covers Linux,
  Windows and one macOS 3.12 job. The Action and recipe promise and test Linux
  and Windows on Python 3.10 or newer. macOS is not promised for the Action in
  v1; an Action run on an unclaimed OS fails closed with `status=error` and
  exit `2` rather than reporting an unqualified green. The recipe uses
  `ubuntu-latest` by default and documents that `windows-latest` is supported
  for generic/workspace checks, while the POSIX-only adapters and directory
  artifacts keep their documented platform refusals. Windows paths,
  PowerShell/CMD users and Git Bash behaviour are called out rather than
  implied.

## 4. Prototype evidence summary

A disposable Linux copy of the repository examples was used with a fresh
virtual environment containing the published `flagmark==0.2.0a2`. No
repository file was modified. The exact local command record lives with the
unit handoff; the generic expected traces are:

| Command (generic paths) | Exit | Summary output |
| --- | --- | --- |
| `flagmark --version` | `0` | `flagmark 0.2.0a2` |
| `flagmark experiment validate --strict -- experiment` on a clean copy | `0` | `OK: 0 errors, 0 warnings (exit 0)` |
| `flagmark experiment validate --strict -- corrupted` after changing `accuracy` 1.0 to 0.75 | `1` | `hash-mismatch`, `result-value-mismatch`, two `claim-at-risk`; `FAIL: 4 errors, 0 warnings (exit 1)` |
| `flagmark experiment validate --strict -- missing-manifest` after removing `runevidence.json` | `2` | `manifest-not-found`; `INVALID: manifest could not be checked (exit 2)` |
| `flagmark workspace validate --strict -- workspace` on a clean copy | `0` | Member lines, supported claims; `OK: exit 0` |
| `flagmark workspace validate --strict -- corrupted-workspace` after changing a member metric | `1` | Mutated member reports 3 errors, dependent claims `at-risk`; `FAIL: exit 1` |
| `flagmark workspace validate --strict -- missing-workspace` after removing `rungraph.json` | `2` | `rungraph-error` JSON with `exit_code: 2` on stdout |
| `flagmark workspace validate --strict -- missing-member-workspace` after removing a member manifest | `2` | `rungraph-error`: member manifest does not exist |
| `flagmark experiment validate --strict` with no path | `2` | argparse usage error on stderr |
| `flagmark workspace validate --strict --not-a-real-flag workspace` | `2` | argparse usage error on stderr |
| `flagmark nope` | `2` | Fixed scope error on stderr, stdout empty |
| `flagmark experiment validate -- locatorless-schema-0.4` on a schema 0.4 result with its locator removed, default mode | `0` | One `result-unverified` warning; `OK: 0 errors, 1 warning (exit 0)` |
| Same schema 0.4 case with `--strict` | `1` | Same warning; `FAIL: 0 errors, 1 warning (exit 1)` |
| `flagmark experiment validate --strict -- declared-pin` | `0` | Clean validation; no pin finding |
| `flagmark experiment assurance --json -- declared-pin` | `0` | `provenance_pins_total: 1`, `provenance_pins_declared_unverified: 1` |
| `flagmark experiment validate --strict -- "experiment with space"` | `0` | Clean validation with the quoted path |
| `flagmark experiment validate --strict -- -dash-experiment` | `0` | Clean validation using the `--` terminator |
| `python -m pip install --no-index --find-links empty-links "flagmark==0.2.0a2"` | `1` (pip) | No matching distribution; install step fails before validation |
| `python -m pip install --retries 0 --timeout 5 "flagmark==999.999.999"` | `1` (pip) | No matching distribution; pin rejected |
| Hash before and after validation on clean experiment and workspace copies | `0` | No diff; validation wrote nothing |

The prototype confirms the important distinctions: findings are exit `1`,
while missing manifests and usage errors are exit `2`; schema 0.3+ locator-less
warnings are red only under strict, and declared-only pins are visible only
through `assurance` and never become validate errors. The install failure is a
pip nonzero exit before FlagMark runs, so the workflow must treat any install
nonzero as a could-not-check failure, not as findings exit `1`.

## 5. Minimal composite Action contract for Q07

### 5.1 Location, metadata and invocation

Q07 should add a composite action at
`.github/actions/flagmark-verify/action.yml` plus a fixed Python launcher in
the same directory. Keeping it under `.github/actions/` avoids automatic
execution by FlagMark's own workflows and keeps it out of Python distribution
archives. Usage is by immutable commit SHA:

```yaml
- uses: shihaab453/flagmark/.github/actions/flagmark-verify@<40-hex-commit-sha>
  with:
    scope: experiment
    path: experiments/tiny-sentiment
    strict: "true"
    version: "0.2.0a2"
```

The action metadata must declare `runs.using: composite`, no default mutable
version or branch, and a fixed launcher invocation. The launcher uses only
documented inputs passed through environment variables, validates them before
any network operation, runs `python -m pip` and the installed `flagmark` CLI
through argument lists with `shell=False`, and must not use `eval`, shell
string construction, expression interpolation of inputs into a shell script,
or `continue-on-error`.

### 5.2 Inputs

| Input | Required | Default | Contract |
| --- | --- | --- | --- |
| `scope` | yes | none | Exactly `experiment` or `workspace`. Case-sensitive. Any other value fails closed before install. |
| `path` | yes | none | One explicit experiment folder, manifest file or workspace root, relative to the repository checkout. Must be non-empty, must not be absolute (POSIX or Windows drive/UNC spelling), must not contain `..` components, NUL or ASCII control characters, and its resolved target must remain inside `$GITHUB_WORKSPACE`. Spaces and Unicode are allowed and passed as one argv element after `--`. Missing path inside the workspace is left to the CLI, which exits `2`. |
| `strict` | no | `"true"` | Exactly `"true"` or `"false"` (case-insensitive string values). Any other value fails closed. `"true"` passes `--strict`; `"false"` omits it and is documented as a weaker opt-out. |
| `version` | one of `version` or `source-revision` | none | Exact PEP 440 release version with no operator, whitespace, wildcard, URL, local path, extras or `--pre` flag, for example `0.2.0a2`. Installed from the configured HTTPS index with an exact `flagmark==<version>` requirement. |
| `source-revision` | one of `version` or `source-revision` | none | Full 40-hex Git commit SHA of the FlagMark repository. No branch, tag, short SHA or mutable ref. Installed from a fresh checkout of the fixed FlagMark repository after checking out and verifying that exact commit. |
| `python` | no | not accepted | The launcher uses the caller's `python` on `PATH`; the caller is responsible for `actions/setup-python` and Python 3.10 or newer. No arbitrary executable path input is added in v1. |

Exactly one of `version` or `source-revision` must be present and non-empty.
Both present, both absent, or an invalid value fails closed with `exit-code:
2` and `status: error` before any install network call. The v1 Action has no
`extra-packages`, `requirements`, `args`, `shell`, `token` or
`directory-artifacts` input.

### 5.3 Outputs and status semantics

| Output | Values | Meaning |
| --- | --- | --- |
| `exit-code` | `"0"`, `"1"`, `"2"` | FlagMark semantic result: `0` clean, `1` evidence findings or strict warnings, `2` could not check, including action input, install, version, platform, launcher or unexpected-process failure. |
| `status` | `"clean"`, `"findings"`, `"error"` | Mapping of `exit-code`: `clean` only for `0`, `findings` for `1`, `error` for `2`. |
| `flagmark-version` | installed version text, for example `0.2.0a2` | Recorded after install and verified against the exact version pin; for a source revision it is the installed package version read after installing the verified commit. Empty/absent if install failed before detection. |

The Action step itself exits nonzero for any `exit-code` other than `0`, using
the same `0`/`1`/`2` value where possible so callers can distinguish findings
from errors. Install and input failures map to action exit `2`, not to pip's
own exit `1`, so a failed install can never be mistaken for a findings exit
`1`. Unexpected subprocess return codes or signals map to `status: error`,
`exit-code: 2`. Timeout or cancellation is a runner failure/cancellation;
the Action must not catch it and exit `0`, and no `always()` success step may
turn it green.

For experiment scope, after a clean `validate`, the Action runs the read-only
`flagmark experiment assurance` report as a diagnostic and includes its
categories in the log; its failure maps to `status: error` and exit `2`, while
declared-only pins do not change `status=clean` but are visible in the log and
must never be described as verified provenance. Workspace scope runs only
`workspace validate`; no workspace assurance command exists. This diagnostic
placement is called out as an open question in section 11.

### 5.4 Permissions and non-goals

The Action itself needs no GitHub token permissions and does not query the
GitHub API. The caller workflow grants `contents: read` only for checkout and
uses `persist-credentials: false`. The Action requires no secrets, reads no
secret environment variables, prints no environment dump, does not write to
the repository, does not create commits, does not comment on pull requests,
does not upload artifacts or data, and does not call any remote service except
the package install (or the pinned FlagMark repository checkout for
`source-revision`). It does not run on `pull_request_target` and is not a
GitHub App or hosted service.

### 5.5 Fixed quoting and safe handling of untrusted paths and inputs

- Inputs reach the launcher only through `env:` mappings from action metadata;
  no `${{ inputs.path }}`, `${{ inputs.version }}` or other expression is
  interpolated into a shell command string, a JavaScript snippet or a script
  body.
- The launcher validates `scope`, `strict`, `version`, `source-revision` and
  the path shape before invoking pip or FlagMark. Validation failures use fixed
  messages; if a value is shown for diagnosis, it is JSON-escaped, single-line,
  control-character stripped and length-bounded.
- Paths with spaces, Unicode, leading hyphens or mixed case are supported by
  passing them as a single argv element after `--`. NUL, ASCII control
  characters, absolute paths, traversal outside the workspace and symlink
  resolution outside the workspace are refused before installation.
- The validated path is passed to `flagmark` as one subprocess argument, never
  through a shell, `eval`, glob expansion, command substitution, environment
  variable expansion inside the shell, or string formatting.
- `scope` selects between the two fixed command arrays
  `["experiment", "validate", "--strict", "--", path]` and
  `["workspace", "validate", "--strict", "--", path]`; it is never used as a
  shell token or arbitrary subcommand.
- Version strings are constrained to exact release versions; source revisions
  are constrained to 40 hex characters and checked against the checked-out
  commit before installation. No input becomes a package URL, file path, shell
  option, git ref expression or command argument with special meaning.
- CLI output is streamed or captured without shell evaluation. Untrusted
  manifests, filenames and claim text remain log data and are never written to
  workflow outputs, action inputs, annotations or shell expressions.

### 5.6 Metadata and version logging

Before and after installation the Action logs fixed, bounded metadata:

- runner operating system and Python implementation/version;
- requested `version` or `source-revision`;
- installed FlagMark distribution version from package metadata;
- `flagmark --version` output and, for a source revision, the verified
  checkout's `git rev-parse HEAD`;
- scope, strict flag and sanitized path (JSON-escaped and bounded);
- final `exit-code` and `status`.

It verifies that the installed package version equals the requested exact
version, and that a source checkout commit equals the requested 40-hex SHA.
Any mismatch, missing package, failed pip command, missing `flagmark` entry
point or version parse failure stops the run with `status: error` and exit
`2`. No tokens, credentials, environment lists or absolute runner temp paths
are printed.

### 5.7 Immutable dependency and pinning policy

- The Action itself must be referenced by full 40-hex commit SHA in usage
  examples and docs, never `@main` or a mutable major tag. A workflow that
  checks out untrusted pull request code must not use a local `./` path for
  this Action when verifying that same untrusted code, because that would run
  pull request supplied launcher code.
- The Action uses no third-party `uses:` steps inside `action.yml` in v1, so
  it adds no nested action dependency. The caller's workflow pins
  `actions/checkout` and `actions/setup-python` by full commit SHA with
  version comments, matching `release.yml` style. If a later implementation
  ever adds a nested action, the policy is full commit SHA pinning and a
  documented review of that dependency.
- FlagMark itself is pinned by exact version or exact source commit. No
  mutable latest fallback is allowed. Adapter packages, when needed, must be
  installed by the caller with their own exact matching version pin in the
  same Python environment before the Action; the Action never installs
  unpinned adapters and never installs the repository being validated.
- The package index is HTTPS PyPI or the runner's trusted configured index.
  The workflow never adds untrusted extra indexes or local paths. Transitive
  dependency hash locking is documented as caller-controlled, not silently
  implied by the FlagMark version pin.
- The Action does not modify `.github/workflows/release.yml`, tags, trusted
  publishing environments, PyPI credentials or repository protections.

### 5.8 Failure-closed matrix

| Failure | Action behaviour |
| --- | --- |
| Invalid scope, strict, version, revision or path shape | Fixed usage error, no install, `status=error`, `exit-code=2`, step fails |
| Both or neither of `version` and `source-revision` | Fixed usage error, no install, `status=error`, `exit-code=2` |
| Missing package or version, pip index/network failure, failed install | Install command nonzero, fixed error, `status=error`, `exit-code=2`, no validation claim |
| Installed version does not equal requested version, or source SHA mismatch | Version check fails, `status=error`, `exit-code=2` |
| Python below 3.10, unsupported runner OS, missing CLI/entry point | Fixed error, `status=error`, `exit-code=2`; if Python cannot start the launcher at all, the workflow's setup-python step or runner failure is already red |
| `validate` returns `1` | `status=findings`, `exit-code=1`, CLI output visible, step fails |
| `validate` returns `2` | `status=error`, `exit-code=2`, CLI output/envelope visible, step fails |
| Assurance diagnostic returns `2` after clean validate | `status=error`, `exit-code=2`, step fails |
| Timeout, cancellation, killed process or unexpected signal | Runner fails/cancels; never success; outputs may be absent, documented |
| Unsupported FlagMark platform feature (Windows POSIX-only adapter, non-Linux directory artifact) | CLI refusal/warning propagates; strict `1` or error `2`; never skipped or overridden |

There is no `continue-on-error`, no retry with a mutable fallback version, no
fallback to an installed unpinned FlagMark, and no green status for any
install, input, platform, version or diagnostic error.

### 5.9 Action non-goals

The Action is not a verifier rewrite, not a remote service, not a policy gate
for assurance categories, not a manifest author or repair tool, not a PR
commenter, not an artifact uploader, not a training or job launcher, not a
credential manager, not a security scanner for arbitrary files, and not a
claim of scientific validity. It does not execute experiment files, load model
weights or fetch remote evidence. It does not accept arbitrary shell snippets,
extra packages or arbitrary requirements files in v1. It does not modify the
CLI, schema, finding codes or default output formats.

## 6. Q06 copy-paste recipe path and fixture traces

Q06 should add two files in a later implementation PR:

- `examples/ci/github-actions-verify.yml`: the complete copy-paste workflow.
  It lives under `examples/ci/`, not `.github/workflows/`, so it is not an
  automatically executing privileged workflow in the FlagMark repository.
- `docs/ci-verification.md`: installation pin, workflow copy instructions,
  scope and path editing, exit `0`/`1`/`2` table, how to distinguish findings
  exit `1` from usage/error exit `2`, Windows/Linux limitations, adapter pins,
  assurance diagnostic, trust boundaries and examples of the positive and
  negative copies.

README gets one documentation bullet linking to the new page; no existing
workflow is edited and no existing validate output changes. Q06 implementation
follows only after this RFC is accepted.

The recipe contains the workflow shape in section 3.1. Its copy-paste test
plan is:

1. Positive trace: a disposable repository with a clean copy of the example
   experiment (`examples/generic-experiment`) or workspace
   (`examples/workspace-study`) and the workflow at `.github/workflows/`.
   The install, version check, `validate --strict`, and experiment assurance
   diagnostic all pass; the check is green and logs show `OK: 0 errors, 0
   warnings (exit 0)` or `OK: exit 0`.
2. Negative trace A, changed metric: in a disposable copy change
   `runs/tuned/metrics.json` `accuracy` from `1.0` to `0.75` in the
   experiment, or change a member metric in the workspace. Pushing the pull
   request makes the check red with exit `1`, naming `hash-mismatch`,
   `result-value-mismatch` and the affected `claim-at-risk` claims. The log is
   explicitly a findings failure, not an install or usage failure.
3. Negative trace B, missing manifest: delete `runevidence.json` from the
   experiment copy or `rungraph.json` / a member manifest from the workspace
   copy. The check is red with exit `2`; experiment logs show
   `manifest-not-found` and `INVALID: manifest could not be checked (exit 2)`,
   workspace logs show the `rungraph-error` envelope. The documentation labels
   this a could-not-check failure, not a findings failure.
4. Negative trace C, failed install or usage/platform failure: set
   `FLAGMARK_VERSION` to a nonexistent valid version such as `999.999.999`.
   The install step fails before validation; the job is red and never reports
   a validation result. Also document an explicit exit `2` usage case such as
   `flagmark unknown-scope` or a missing path, and a platform case such as a
   POSIX-only adapter on `windows-latest`, both of which remain red and are
   explained by the existing CLI/platform contract.
5. Verify job permissions are only `contents: read`, checkout has
   `persist-credentials: false`, no `pull_request_target` or secrets appear,
   and no step writes to the checkout. Run the repository's docs, link,
   public-text and workflow-shape checks.

## 7. Trust model, threat boundaries and output rules

### 7.1 Trusted and untrusted inputs

- Trusted: the workflow file on the base branch, the pinned GitHub Actions
  commits, the pinned FlagMark package or verified source commit, the runner
  image and the configured Python interpreter.
- Untrusted: pull request contents, including manifests, claim text, metadata,
  artifact contents, filenames, paths with spaces/Unicode/control characters,
  branch names and PR titles/bodies. Even when the workflow path and version
  inputs are fixed by the base repository, they are validated and quoted so a
  future caller cannot accidentally make them an injection point.
- Out of scope: secrets exfiltration against real accounts, attacks on
  third-party sites, publishing exploits, replacing release credentials,
  hostile runner kernels or compromised GitHub infrastructure. Tests use
  synthetic fake credentials and disposable repositories only.

### 7.2 Boundaries and guarantees

- The checkout token is read-only and not persisted; the job holds no write
  permission and no secret.
- FlagMark validation has no network path, no code execution and no writes;
  only the install step accesses the package index (and source checkout for
  `source-revision`).
- No untrusted value is interpolated into a shell, expression, action input or
  output. Fixed argv and `--` protect option and path injection. Inputs with
  control characters, traversal or outside-workspace resolution are refused.
- The workflow never uses pull request controlled data in an action `run:`
  expression. The recipe passes its configuration through `env` variables and
  quotes them; the Action launcher keeps inputs in environment/JSON values.
- Outputs are limited to fixed ASCII fields (`exit-code`, `status`,
  `flagmark-version`). CLI findings remain job log text; no PR comments,
  annotations or step summaries are created in Q07. Q09 may add a bounded,
  sanitized summary only after its own design amendment.
- Error messages for invalid inputs and installation failures are fixed and
  sanitized; raw control characters, ANSI escapes, absolute temp paths and
  secrets are not echoed. Manifest and finding text is existing CLI output and
  is not promoted into executable workflow data.
- A green run is always labelled as validation passing under the selected
  checks. It never states that declared-only pins are verified, that an
  unverified result was checked, or that the experiment is scientifically
  valid.

### 7.3 Output and redaction rules for later Q09

Q05 sets these rules for the base Action; Q09 must preserve them and may add
only a bounded Markdown step summary after a design amendment:

- Keep output bounded and deterministic; never print the entire environment,
  credentials, secrets or absolute local paths.
- Sanitize untrusted claim IDs, result IDs, paths and messages before any
  Markdown/HTML rendering: strip or escape control characters and ANSI, escape
  Markdown/HTML, refuse untrusted `javascript:`/`http:` link targets, and make
  relative paths safe links only inside known workspace layout.
- Never turn partial, cancelled, unverified or failed output into a success
  summary; show the original CLI exit code, distinguish findings `1` from
  error `2`, and cap the number of rows and bytes.
- Broken pipe or a closed reader must not turn a failed verification green or
  crash with an unqualified success; Q09 tests must pin that behaviour.

## 8. Test plan for Q06, Q07, Q08 and Q09

### Q06 recipe

- Docs and link checks: relative links resolve, public-text checker clean on
  the new workflow and docs, and docs contract checks pass.
- Workflow shape assertions: `pull_request` only, `permissions: contents:
  read` at workflow and job level, pinned checkout and setup-python SHAs with
  `persist-credentials: false`, exact FlagMark version pin, `--strict` and
  `--` before path, no `pull_request_target`, no `continue-on-error`, no
  write token, no secrets, no upload/comment steps, and example is outside
  `.github/workflows/`.
- Real temporary-workflow execution in a controlled disposable repository
  (or local `act` if supported): clean experiment and workspace green; changed
  metric, missing manifest, missing workspace/member manifest, bad version
  install, invalid usage and unsupported platform traces all red with the
  documented exits; source files byte-identical before and after; no write
  token required.

### Q07 Action

- Action metadata validation: composite action, required inputs, defaults,
  exactly one of version/source-revision, outputs declared, no mutable
  `@main` usage examples, no third-party `uses:` or pinned policy enforced.
- Launcher tests: valid experiment/workspace; strict true/false; exact
  version pin success and version-mismatch failure; source revision 40-hex
  success, mismatch, branch/tag/short-SHA rejection; missing version, failed
  install, missing Python/old Python, unsupported OS; outputs and exit mapping
  for `0`/`1`/`2`; metadata/version logging; read-only source hashes before
  and after; no secret env access; no checkout writes.
- Controlled workflow runs on Linux and Windows where promised: one-command
  action usage against clean and corrupted fixtures; verify `status` and
  `exit-code` outputs and that every negative step fails.

### Q08 adversarial boundary

- Quoted, space, Unicode, leading-hyphen, nonexistent, control-character and
  newline paths; `../` traversal, absolute POSIX/Windows paths, symlinked
  manifest/artifact/member paths escaping the workspace, and empty paths.
- Invalid action options (`scope` wrong case/unknown, `strict` non-boolean,
  invalid `version` operators/URLs/local paths/extras, short/branch/tag
  revision, both/neither version inputs), missing/wrong package version,
  failed install, cancellation and timeout.
- Untrusted PR-controlled filenames, IDs, claim text and Markdown/HTML/ANSI or
  workflow-command-like strings in logs and any future summary; assert fixed
  sanitized output and bounded size.
- Permission and secret tests: inspect workflow permissions and action
  metadata; run with fake credential environment variables and assert they
  are not printed or read as required; assert no write operations, no PR
  comments, no artifact upload and no checkout diff; assert negative tests
  cannot return green when the verifier is forced to exit `1` or `2`.
- Quoting/path-injection static checks and runtime child-process argv checks;
  broken-pipe behaviour for any captured output stream.

### Q09 summary

- Design amendment accepted before new public summary output; golden summaries
  for clean, changed metric, missing manifest and error traces; only the
  changed metric and its impacted claim(s) are shown.
- Sanitization tests for tricky Markdown, HTML, control characters, newlines,
  Unicode and long paths; safe relative links only; bounded rows and bytes;
  broken pipe returns the correct nonzero state; partial or unverified output
  never becomes success; no secret or absolute local path appears; no write
  permissions or PR comments; public-text and docs checks pass.

## 9. Out of scope, docs impact, compatibility and failure discipline

Out of scope:

- Any production CLI code, test, schema, adapter, database, release workflow,
  tag, package publication, repository protection, publisher identity or
  GitHub Release change in this design PR.
- A hosted service, dashboard, web UI, PR comment bot, bot account, remote
  evidence fetch, network access inside FlagMark, training, model loading,
  data upload or privileged write token.
- Automatic manifest generation, repair, rehash, claim rewriting, auto-merge of
  evidence changes or claims of scientific validity.
- A configurable assurance policy gate (Q10/Q11) and claim-text correction
  (Q12/Q13); this RFC only makes categories visible and preserves their
  existing meaning.
- Arbitrary extra packages, requirements files, shell snippets, custom test
  commands or directory-artifact opt-in in the Action v1.
- Windows support for POSIX-only adapters or directory artifacts, and macOS
  qualification for the Action v1.

Docs impact: Q05 adds only `docs/ci-verification-workflow-rfc.md`. Q06 adds
`docs/ci-verification.md` and `examples/ci/github-actions-verify.yml` plus one
README documentation bullet, with no change to existing workflow files. Q07
adds the action directory, launcher, tests and usage documentation once
approved. The RFC itself is not linked from the README until Q06 lands.

Compatibility: no change to `validate`, `workspace validate`, `assurance`,
CLI flags, default text or JSON output, finding codes, schemas, exit codes,
legacy commands, package versions or release automation. The workflow and
Action are opt-in additions.

Failure discipline and security classification: Q05 is a design gate and
security-adjacent; Q06, Q07, Q08 and Q09 are security-adjacent and use only
the security-adjacent review panel only, with the ordinary non-security
additional reviewer seat excluded for this security-adjacent scope. No
implementation starts until this RFC has unanimous design acceptance. Each
later unit records its baseline, commands, exits, expected and observed output,
CI run and panel verdict; a rejected implementation receives at most two
bounded redesign attempts. Commit identity is the authorised repository
identity only, with focused commits, no force pushes or history rewrites on
shared branches, and no AI or tool attribution in commits, trailers or public
text.

## 10. Open design questions for the design gate

1. Assurance diagnostic placement: this RFC proposes that Q06 and Q07 run the
   read-only `flagmark experiment assurance` report after a clean experiment
   validation so declared-only pins and unverified results are visible without
   creating a new policy gate. It adds a second read pass. If the panel prefers
   a single validate invocation, that diagnostic can be left to documentation
   and the Q10/Q11 policy gate, but then the workflow must keep its green status
   explicitly labelled as validate-only.
2. Q06 negative trace selection: this RFC proposes documenting an install
   failure as the primary "could not check" trace and a separate invalid
   scope/path exit `2` trace, plus a platform refusal note. If the panel wants
   only three named traces, the install failure and exit `2` usage trace may
   be combined in one documented error row, but findings exit `1` must remain
   visually and textually distinct from errors.
