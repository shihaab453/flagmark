# Running FlagMark in GitHub Actions CI

The supported copy-paste recipe is
[`examples/ci/github-actions-verify.yml`](../examples/ci/github-actions-verify.yml).
It runs the installed FlagMark validator against one explicit experiment or
workspace path in a read-only GitHub Actions job. A reusable composite Action
at `.github/actions/flagmark-verify/` provides the same verification contract
as a single pinned `uses:` step. The recipe requires no custom GitHub Action,
hosted service, secret or write token. Both the recipe example and the Action
are opt-in: they are not referenced by FlagMark's own
`.github/workflows/ci.yml` or `release.yml`, and the recipe is an example under
`examples/ci/`, not a workflow under `.github/workflows/`, so neither runs
automatically in the FlagMark repository or changes FlagMark's own CI or
release workflows.

A green check means the recorded evidence is consistent with its manifest under
the selected checks as executed by that workflow run. It does not mean the
experiment is scientifically valid, reproducible, fresh or fairly compared. A
matching SHA-256 means the bytes match the recorded digest, not that a claim is
true. The validator is offline and read-only: it never trains, launches jobs,
reads a network, loads model weights or rewrites a manifest.

The Action also emits a bounded, sanitized Markdown summary built from the
single `validate --json` invocation. The design and trust boundaries are
recorded in [`docs/ci-verification-workflow-rfc.md`](ci-verification-workflow-rfc.md)
and the summary contract amendment in
[`docs/action-summary-rfc.md`](action-summary-rfc.md).

## What a green check means

A green check means `flagmark ... validate --strict` exited `0` for the
configured path. It is a consistency check for the evidence files in that
checkout. It is never described as full provenance verification or full
workspace provenance visibility. In particular:

- A completed experiment assurance diagnostic can report declared-only
  provenance pins or results whose values were not locator-verified and still
  exit `0`; the validation check stays green and those categories are visible
  only in the experiment job log.
- Workspace scope has no assurance diagnostic, so declared-only provenance pins
  in workspace members are not surfaced by this workflow. `workspace validate
  --strict` still fails on member errors, member `load_error` findings and
  strict warnings.
- Validation never generates, repairs or rehashes a manifest. If evidence
  changes intentionally, a person updates and reviews the manifest with the
  normal authoring tools.

## Copy the recipe into your repository

1. Copy `examples/ci/github-actions-verify.yml` to
   `.github/workflows/flagmark-verify.yml` in your repository.
2. Edit the three job environment values at the top of the verification job:
   - `FLAGMARK_VERSION`: an exact published FlagMark version such as
     `"0.2.0a2"`. Use a version pin, never `@main`, a branch, a tag, a version
     range, a wildcard, `>=`, `~=`, a bare package name, `--pre`, a URL, a
     local path or extras. There is no fallback to latest or to a previously
     installed version.
   - `FLAGMARK_SCOPE`: exactly `"experiment"` or `"workspace"`.
   - `FLAGMARK_PATH`: one explicit path relative to the repository root, such
     as `"examples/generic-experiment"` or `"examples/workspace-study"`.
3. Commit the workflow and open a pull request. The check appears in the
   workflow run log. Inspect the log for `OK: 0 errors, 0 warnings (exit 0)` or
   workspace `OK: exit 0` on green, or for the findings or error text on red.

Paths with spaces, Unicode, leading hyphens and mixed case are supported. The
recipe passes the resolved path as one quoted argument after `--`. The input
must be non-empty, relative, free of `..` components and ASCII control
characters, and must not use an absolute POSIX path, Windows drive path or UNC
path. The top-level path is resolved and must remain inside
`$GITHUB_WORKSPACE`, including when the top-level path is a symlink. Symlink
and containment checks for manifest-declared artifacts, workspace members and
other nested files remain with the existing FlagMark CLI; the recipe does not
walk or reimplement those checks.

## Use the composite Action

The composite Action lives at `.github/actions/flagmark-verify/` with a fixed
Python launcher in the same directory. It is a composite Action with no
third-party `uses:` steps and no nested action dependency. Reference it only by
a full 40-hex commit SHA. Never use `@main`, a branch, a tag or a mutable major
version. Do not use a local `./` Action path while verifying untrusted pull
request code, because that would execute pull request supplied launcher code.

A dedicated verification job using the Action looks like this, using the same
pinned checkout and setup-python steps as the recipe:

```yaml
- name: Verify FlagMark evidence
  uses: shihaab453/flagmark/.github/actions/flagmark-verify@<40-hex-commit-sha>
  with:
    scope: experiment
    path: examples/generic-experiment
    strict: "true"
    version: "0.2.0a2"
```

Select exactly one of `version` or `source-revision`. A source revision is a
full 40-character lowercase hexadecimal commit SHA of the FlagMark repository:

```yaml
- name: Verify FlagMark evidence
  uses: shihaab453/flagmark/.github/actions/flagmark-verify@<40-hex-commit-sha>
  with:
    scope: workspace
    path: examples/workspace-study
    strict: "false"
    source-revision: "<40-lowercase-hex-commit-sha>"
```

Both examples use the same dedicated verification job rule below. The Action
runs the existing read-only CLI and does not change `validate`,
`workspace validate`, `assurance`, schemas, finding codes or default output.

### Action inputs and outputs

| Input | Required | Default | Contract |
| --- | --- | --- | --- |
| `scope` | yes | none | Exactly `experiment` or `workspace`, case-sensitive. Any other value fails closed with `exit-code: 2` before install. |
| `path` | yes | none | One explicit experiment folder, manifest file or workspace root relative to the repository checkout. Non-empty, not absolute (POSIX, Windows drive or UNC spelling), no `..` components, no NUL or ASCII control characters, and its resolved top-level target must stay inside `$GITHUB_WORKSPACE`. Spaces, Unicode, mixed case and leading hyphens are supported and passed as one absolute argv element after `--`. Missing paths inside the workspace are left to the CLI, which exits `2`. Only the top-level path is resolved by the Action; manifest-declared artifacts, workspace members and nested symlink containment remain with the existing CLI. |
| `strict` | no | `"true"` | Exactly lowercase `true` or `false`, case-sensitive. `true` passes `--strict`; `false` omits it and is the weaker opt-out because warnings no longer fail. `True`, `FALSE`, empty or any other value fails closed. |
| `version` | one of `version` or `source-revision` | none | Exact PEP 440 package version such as `0.2.0a2`, with no operator, whitespace, wildcard, URL, local path, extras or `--pre` flag. Installed with the isolated pip form and `--only-binary=:all:`. |
| `source-revision` | one of `version` or `source-revision` | none | Exactly 40 lowercase hexadecimal characters naming a FlagMark Git commit. Uppercase hex, a branch, tag, short SHA or mutable ref is rejected with exit `2` before any network call. The Action clones the fixed FlagMark repository into a fresh temporary directory outside the checkout, verifies `git rev-parse HEAD`, and installs that checkout through the isolated pip form without `--only-binary=:all:`. |

There is no `python`, `extra-packages`, `requirements`, `args`, `shell`,
`token` or `directory-artifacts` input. Both or neither of `version` and
`source-revision` fails closed with `exit-code: 2` and `status: error` before
any install network call. Adapter packages can only be added as optional
exact-pinned, index-only steps in the dedicated verification job before the
Action, as described above; the Action never installs unpinned adapters.

| Output | Values | Meaning |
| --- | --- | --- |
| `exit-code` | `"0"`, `"1"`, `"2"` | FlagMark semantic result: `0` clean, `1` evidence findings or strict warnings, `2` could not check, including input, install, version, platform, launcher, unexpected-process or assurance failure. |
| `status` | `"clean"`, `"findings"`, `"error"` | Mapping of `exit-code`: `clean` only for `0`, `findings` for `1`, `error` for `2`. |
| `flagmark-version` | installed version text, for example `0.2.0a2` | Recorded after install and verified against the exact version pin. For a source revision it is the installed package version read after installing the verified commit. Empty if install failed or the version was not verified. |

The Action step itself exits `0` only for `exit-code: 0`, `1` for findings and
`2` for every error or could-not-check case. Any nonzero pip install exit,
including pip's common exit `1`, maps to Action exit `2` with `status: error`,
never to findings exit `1`. Installed metadata version mismatch, missing or
unsafe entry point, a failed `--version` check, invalid input, unsupported
platform and unexpected child exit or signal all map to `exit-code: 2`,
`status: error`. The Action writes only the three fixed output fields to
`GITHUB_OUTPUT` and does not write to `GITHUB_ENV` or `GITHUB_PATH`. It also
emits the bounded summary described below to standard output and, when the
runner sets a safe `GITHUB_STEP_SUMMARY` path, appends the same bytes to that
runner file.

FlagMark's human hint spelling change does not alter the Action contract. The
Action runs `flagmark <scope> validate` as text for the log, so hint lines in
that log use `flagmark experiment ...` spellings; exit-code mapping, the three
outputs and all JSON documents are unchanged. The Action never parses hint
text, and any JSON consumer still sees canonical legacy `hint` and `note`
strings.

The Action's diagnostic and failure rows match the recipe:

- Clean experiment or workspace validation returns `0` and `status: clean`.
- Changed metric or artifact bytes, or a present but corrupt, unreadable or
  over-cap workspace member manifest, returns `1` and `status: findings`. A
  present corrupt member manifest is a findings result with `load_error` and
  at-risk claims, not a could-not-check error.
- A missing experiment manifest, missing workspace document or missing member
  manifest returns `2` and `status: error` through the existing CLI contract
  (`manifest-not-found` or the `rungraph-error` envelope).
- After a clean experiment validation, the Action runs the read-only
  `flagmark experiment assurance -- <absolute target>` report as a non-gating
  diagnostic, with categories logged. A completed report keeps `exit-code: 0`
  and `status: clean` even when it reports declared-only provenance pins or
  value-unverified results; those categories are not a policy gate. Any
  nonzero assurance exit, including the documented `2` load failure and an
  unexpected `1` from a traceback or broken pipe, maps to `exit-code: 2`,
  `status: error` and a failed step.
- Workspace scope runs only `workspace validate`; it skips assurance because
  there is no workspace-level assurance diagnostic. Declared-only provenance
  pins in workspace members are therefore not surfaced by the Action, and a
  green workspace result is not full workspace provenance visibility.

The Action's fixed launcher validates inputs before any network call, passes
inputs only through environment mappings from `action.yml` with no expression
interpolated into a shell or script body, runs pip and the CLI through fixed
argument lists with `shell=False`, uses clean temporary working directories
outside `$GITHUB_WORKSPACE`, removes every `PIP_*`, `PYTHON*`, `BASH_ENV`,
`ENV`, `LD_*` and `DYLD_*` variable from child environments, and runs pip as
`python -I -m pip --isolated install --disable-pip-version-check --no-input`.
Before starting any child process the launcher changes its own working
directory into the clean temporary run directory outside `$GITHUB_WORKSPACE`,
gives every child an explicit clean `cwd` outside the checkout, removes
`PATH` entries that resolve inside `$GITHUB_WORKSPACE` from child environments
and from its own `PATH`, and resolves `git` once with `shutil.which` against
that scrubbed `PATH` while its working directory is the clean run directory.
The resolved `git` path must be an absolute regular file outside
`$GITHUB_WORKSPACE` after symlink resolution, and every git command invokes
that absolute path directly as `argv[0]`, so a checkout-supplied `git`,
`git.exe`, `git.com`, `pip` or `flagmark` shim cannot be selected through the
workspace `PATH` entry, the parent working directory or Windows executable
lookup. In source-revision mode the git child environment also drops inherited
`GIT_*` repository-location, object-store, exec-path, command and
configuration-injection overrides (including `GIT_SSH_COMMAND` and
`GIT_PROXY_COMMAND`), keeps the trusted runner `GIT_CONFIG_GLOBAL` and
`GIT_CONFIG_NOSYSTEM` settings, and sets `GIT_TERMINAL_PROMPT=0`. Before
removing the temporary working directory on every exit path, the launcher
changes its own working directory to `$RUNNER_TEMP`, outside both the removed
tree and `$GITHUB_WORKSPACE`. Streamed pip, git and assurance children have
stderr redirected to stdout so all child output stays inside the stop-commands
markers. Validation stdout and stderr are piped separately and drained
concurrently through one tee inside a stop-commands frame, capturing at most
`2097152` bytes of stdout for JSON while still streaming both pipes to the job
log; a failed tee write maps the outcome to error `2` and continues draining
until the child exits. The resolved `flagmark` console entry point must be an absolute,
non-symlink regular file from the interpreter scripts directory outside the
checkout and is invoked directly with a scrubbed environment. The launcher
never uses bare `flagmark` from `PATH`, `python -m flagmark`,
`python -m runevidence`, shell interpolation or `eval`. Fixed bounded
metadata lines log the runner OS, Python implementation and version, requested
pin, installed version, `--version` output, scope, strict flag, sanitized path
and final status without environment dumps, credentials or temporary paths.
Child output is streamed between per-invocation random stop-commands markers;
the token is held only in the launcher's memory and is never exposed to child
environment or argv, echoed, exported, traced or written to `GITHUB_ENV`,
`GITHUB_OUTPUT` or `GITHUB_PATH`. If a write to stdout or stderr fails with a
broken pipe while logging metadata, emitting a marker, streaming child output,
emitting the summary or writing the final metadata line, the launcher detaches
the broken stream to the null device with `os.dup2` and a replacement
`sys.stdout` so interpreter shutdown cannot emit an ignored-exception traceback
or replace the fixed exit code with exit 120. It still writes the fixed
`exit-code: 2` and `status: error` output fields or error overrides, attempts
the fixed correction line on stdout and any written step summary on a
best-effort basis, and exits 2, so a broken pipe never becomes green. The
summary and step summary write, correction, `GITHUB_OUTPUT` buffered payload
and partial-write override rules are described under Action summary above. The
launcher reads no secrets, needs no GitHub token, does not query the GitHub API
and does not write to the repository.

### Action summary

The Action invokes the existing read-only validator once with
`<scope> validate [--strict] --json -- <absolute target>`. It does not run a
second validation and does not reimplement CLI human text. The child stdout is
the raw `validate --json` document and the CLI stderr is teed alongside it into
the job log. Because the Action log now carries JSON plus the Markdown summary,
callers that grepped the previous Action log for `OK: 0 errors` must read the
summary, inspect the JSON or run the CLI directly. The recipe's separate step
still runs the CLI text command and still prints its text output. The Action
child stdout and stderr are piped separately and drained concurrently through a
tee inside one fresh stop-commands frame, so a full stderr pipe cannot deadlock
the child; a failed tee write maps the outcome to error `2` and the drain loops
continue reading both pipes until the child exits. Relative stdout and stderr
interleaving in that log changes from the earlier child-merged stream; this is
an intentional compatibility change.

The canonical summary is UTF-8 Markdown with LF line endings, ending with one
LF, at most `32768` bytes, and fixed metadata, `## Result`, optional
`## Failure`, optional `## Workspace members`, optional `## Findings`, optional
`## Affected claims` and optional final truncation marker sections. It is
emitted to standard output inside a fresh per-summary 64-hex stop-commands
frame and, when `GITHUB_STEP_SUMMARY` is set and non-empty, appended to that
file. Unset or empty `GITHUB_STEP_SUMMARY` skips only the file append. The
summary is emitted for clean `0`, findings `1`, error `2`, assurance failure,
input or install failure, startup invalid or unsafe `GITHUB_OUTPUT`, malformed,
truncated, capture-limited or inconsistent validation JSON, summary or output
write failures, partial `GITHUB_OUTPUT` writes and broken-pipe handling. It
never describes a partial, malformed, unverified or failed check as clean. The
metadata lines show Action status and exit code separately from the original
Validation CLI exit code, scope, validated relative path, strict flag,
installed version and assurance diagnostic status. The Result paragraph states
that a green run is consistency under the selected checks for that run, that
changed evidence is not necessarily a false scientific claim, and that
scientific validity is `not evaluated`. Findings and Affected claims identify
only claim, result, artifact, member and workspace claim IDs reported by the
CLI JSON; run IDs are not inferred. `## Findings` and `## Affected claims` are
omitted for usage errors, `rungraph-error`, malformed or partial JSON and other
validation-not-run outcomes.

All strings from validation JSON, `rungraph-error`, input metadata, version
text and failure text are untrusted. The sanitizer applies Unicode NFC,
truncates fields before escaping to the documented limits, renders
non-printable characters, controls, ANSI ESC, newlines, bidi and zero-width
characters as visible `\xNN`, `\uNNNN` or `\UNNNNNNNN` escapes, escapes HTML
entities and Markdown punctuation including `:`, renders `@` as the visible
four-character ASCII escape `\x40` and escapes a dot after case-insensitive
`www` as `\.`, including the first dot of an appended truncation suffix, so
GFM email, `mailto:`, `xmpp:` and `www.` autolinks do not form. Colon escaping
blocks workflow-command `::` sequences and the tested direct `http:`,
`https:` and `javascript:` schemes, but is not a general scheme guard; removing
`@` blocks the email, `mailto:` and `xmpp:` forms. Absolute local and runner
paths are redacted before text escaping. Workspace and runner temporary roots
are replaced with `<workspace>` or `<runner-temp>`, absolute finding and member
paths outside the workspace with `<redacted-path>`, and named local or system
prefixes, Windows drives, UNC and device spellings with `<absolute-path>`.
Redaction matches those spellings at safe token boundaries and after
delimiters such as `=`, `:`, comma, backtick, braces, quotes and parentheses,
so an embedded path in `config=/home/runner/secret.txt`,
`path:/home/runner/secret.txt`, `=/opt/secret.txt` or
`=C:\Users\runner\secret.txt` is also replaced. Redaction uses named prefixes
and path shape only: generic slash-rooted JSON Pointer locators that do not
start with a named local or system prefix, such as `/eval/accuracy` and
`/metrics/test/accuracy`, stay readable, while any token that starts with a
named local or system prefix is replaced with `<absolute-path>` even when it
has JSON Pointer shape, such as `/data/0/loss` or `/data/0/secret`.
Redaction is applied to every untrusted summary field, including finding
subjects, codes, member and claim IDs, labels, paths, messages, hints, load
errors and failure text.

Finding, claim and member path fields render as sanitized plain
workspace-relative text with no Markdown link in every case. The combined
workspace-relative path must pass strict segment and character checks before
it is displayed, and no filesystem existence or symlink probe is performed for
relative paths. When the workspace target is a `rungraph.json` file, the
relative base is its parent directory. Member paths are validated as relative
paths before they are appended to workspace finding paths; an absolute,
traversal or otherwise unsafe member path is not combined and renders as
refused plain text or `<redacted-path>`. Traversal, backslashes, colons,
drives, UNC paths, schemes, controls, absolute outside-workspace paths and
symlink escapes render as sanitized plain text or `<redacted-path>`, never as
links. No link is invented from a claim source field and no `blob/<commit-sha>`
or remote URL is synthesized. A hosted consumer verification run recorded at
https://github.com/shihaab453/flagmark-action-consumer-20261221/actions/runs/50819436250
emitted `[fixtures/findings-experiment/runs/tuned/metrics.json](fixtures/findings-experiment/runs/tuned/metrics.json)`;
GitHub-hosted run pages resolved that relative href against the job URL as
`/actions/runs/.../job/fixtures/findings-experiment/runs/tuned/metrics.json`
and returned 404, and repository-root resolution also returned 404. GitHub
resolves relative Markdown hrefs against the run URL rather than the
repository tree, so the summary always emits sanitized plain relative path
text for finding, claim and member paths instead of relative Markdown links.
This verification covers the hosted consumer run summary link behavior only;
hosted Windows Action execution remains unverified as stated below.

Bounds are `50` finding rows, `25` workspace member rows, `25` affected claim
rows, `32768` summary UTF-8 bytes, `2097152` bytes of validation stdout capture
(full output still streams to the job log) and a `1048576` byte step summary
file ceiling including a `256` byte correction reserve. Row caps apply in
deterministic order. If the summary still exceeds `32768` bytes, the builder
drops trailing finding rows, then trailing affected claim rows, then trailing
workspace member rows, rebuilding the exact omission marker
`_Summary truncated: omitted <N> finding(s), <M> workspace member(s), <K> affected claim(s); see the job log for the complete output._`
with only non-zero counts in fixed order, and always ends with that marker as
the last non-empty line. A defensive fallback emits the title, status line and
`_Summary truncated to fit the size limit; see the job log for the complete output._`.
Validation JSON larger than `2097152` bytes, malformed or missing JSON, or JSON
failing the strict experiment, workspace member, load-error, scoped claim
identity and label, label precedence, impact and `rungraph-error` consistency
checks maps to Action error
`2` with one of three fixed reasons: `Validation JSON exceeded the 2097152 byte capture limit.`,
`Validation output was not complete JSON.` or
`Validation JSON was missing required fields, inconsistent, or had an unexpected format.`.
Workspace claim identity is scoped by `(member, id)`: the same claim id may
appear once for each of different members and once for a workspace claim,
while a repeated id within the same member scope or workspace scope is
rejected. Impact claim id lists may repeat an id only up to the number of
claim entries with that id. A CLI exit `1` whose JSON exceeds the capture
limit or fails consistency deliberately becomes Action exit `2`; the original
CLI exit stays visible and no findings or clean summary is claimed. The
capture-limit reason is distinct from malformed JSON and from shape or
consistency failure. Malformed,
capture-limited or inconsistent structured output uses the incomplete and
inconsistent Result wording for any original CLI exit, including exit `2`, so
a malformed exit-2 document is not described only as a generic could-not-check
result. When a failed non-gating assurance diagnostic and malformed or
incomplete validation JSON both occur, the fixed assurance failure reason takes
precedence in the Failure section; the Action still reports error exit `2`,
shows the original CLI exit and makes no success claim.

`GITHUB_STEP_SUMMARY` safety is checked before writing. When set, the path must
be absolute, free of NUL and ASCII controls, have an existing parent, resolve
outside `$GITHUB_WORKSPACE`, not be a symbolic link and, if present, be a
regular file. Existing size plus summary bytes plus the `256` byte correction
reserve must be at most `1048576` bytes; the boundary is inclusive and one byte
over fails closed. On POSIX the append opens with `O_APPEND`, `O_CREAT`,
`O_WRONLY` and `O_NOFOLLOW` where available and rechecks the regular file and
size on the opened descriptor; on Windows the launcher checks `lstat` and
regular-file state before opening because Python does not expose `O_NOFOLLOW`
there. Any refusal, race or append failure maps the outcome to error `2`, logs
the fixed sanitized error `Could not write the Action step summary; exit code 2.`
on stderr, skips the step summary, rebuilds the stdout error summary and writes
error output values. If bytes might already have been appended, it attempts to
append the fixed correction line on a best-effort basis and logs
`Could not append the Action step summary correction; exit code 2.` if that
also fails. A failed correction append still exits `2` and leaves the error
output fields authoritative even if previously written summary bytes remain
uncorrected.

The three `GITHUB_OUTPUT` fields are built into one buffered append payload
with `exit-code` and `flagmark-version` first and `status` last. The launcher
records the pre-write file size, sends the payload with one raw `os.write`,
and checks the returned count and that the file grew by the payload byte
length. On any short return, exception or size mismatch, including a mid-line
partial write or a short write that omits only the final LF, the launcher
attempts to truncate the file back to the pre-write size before treating the
write as failed. When that rollback truncation succeeds, no clean status pair
or `status=clean` line from the failed payload remains in the file. If
`os.ftruncate` itself fails, the failed payload bytes remain in the file. If
the write fails, returns short, leaves a partial payload or fails the size
check, the outcome becomes error `2`, the fixed sanitized error
`Could not write GITHUB_OUTPUT; exit code 2.` is logged, a fresh framed
correction line is attempted on stdout when writable (logging
`Could not write the Action output correction; exit code 2.` if that write
fails), the fixed correction line is appended to any step summary already
written on a best-effort basis, and one best-effort append of the `exit-code=2`
and `status=error` override block is attempted on a fresh line boundary (one
leading LF when the non-empty post-rollback file does not end in LF or its
tail cannot be read safely). The override append records its own pre-write
size, checks the returned count and file growth, and attempts the same
rollback truncation on a short return or exception; when that truncation
succeeds a partial override leaves no fragment either. This relies on the
GitHub runner's documented last-value-wins output parsing and on fresh-line
reads. If rollback truncation fails and the override append succeeds, the raw
earlier `exit-code=0` or `status=clean` lines remain in the file followed by
`exit-code=2` and `status=error`, so last-value-wins outputs are error. If the
override append also fails, the fixed sanitized error
`Could not append GITHUB_OUTPUT error overrides; exit code 2.` is logged, any
raw clean lines left by a failed rollback remain in the file, and the process
still exits `2` with exit `2` authoritative. When rollback succeeds, no clean
status is exposed from the failed payload; consumers must still rely on the
`status` output and the step exit code, not on `exit-code` alone, and a
missing or non-clean `status` is never success. If a stdout or step-summary
correction also fails, a fixed sanitized error is logged and exit `2` with
error outputs or overrides remains authoritative even though an already-written
clean summary may remain uncorrected. A clean summary is final and uncorrected
only when the Action exits `0` and every output and summary write succeeded.

A startup invalid or unsafe `GITHUB_OUTPUT` path (missing, relative, inside
`GITHUB_WORKSPACE`, NUL or control characters, or otherwise unsafe) fails
closed before runtime, input, install or validation: the launcher logs the
fixed sanitized error
`GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2.`,
emits the fixed canonical error summary to stdout inside its stop-commands
frame when writable and writes no step summary because runner path containment
has not been checked yet. If `GITHUB_STEP_SUMMARY` is set on that startup
refusal, the launcher also logs the fixed sanitized error
`Could not write the Action step summary; exit code 2.` and still writes no
step summary. Startup `Scope`, `Path` and `Strict` are
`not validated` and the version is `not installed`. Input, platform, install,
version and entry-point failures emit an error summary with `not run` and no
clean claim. The fixed correction line is
`_Correction: Action output failed while writing the summary or outputs; final Action status is error (exit 2)._`
(112 UTF-8 bytes including its trailing LF). On stdout it is emitted inside a
fresh stop-commands frame; when appended to a step summary it is preceded by
one LF so the step summary ends with the correction line. A broken pipe or
closed stdout reader caught while streaming child output, writing the summary
or writing the final metadata line maps to error `2`, updates `GITHUB_OUTPUT`
to `exit-code=2` and `status=error`, appends the fixed correction line to any
written step summary on a best-effort basis, redirects standard output to the
null device with `os.dup2` and a new `sys.stdout` so interpreter shutdown emits
no ignored-exception traceback and does not replace exit `2` with exit `120`,
and exits `2`. If a correction write also fails, the fixed sanitized error is
logged and exit `2` plus error outputs remain authoritative while the
already-written summary may remain uncorrected.

The summary never prints an environment dump, credentials, tokens, secrets or
absolute `GITHUB_WORKSPACE`, `RUNNER_TEMP`, work root, install directory or run
directory paths. It reads no secret environment variables, needs no GitHub
token, makes no network call or telemetry upload, creates no PR comment or
check annotation, uploads no artifact and writes no repository file. The runner
file named by `GITHUB_STEP_SUMMARY` is a runner-provided file outside the
checkout and requires no GitHub token permission or secret. Existing CLI job
logs may still contain the absolute manifest path from the CLI contract; the
summary does not copy that log text and redacts paths embedded in JSON
messages and hints. Action metadata inputs and outputs are unchanged by the
summary, no new permission is required, and no workflow under
`.github/workflows/` is modified.

### Action non-goals

The Action is not a policy gate for assurance categories or a workspace
provenance report, not a manifest author, repair or rehash tool, not a PR
commenter or artifact uploader, not a training or job launcher, not a
credential manager, not an arbitrary shell or package runner, and not a claim
of scientific validity. It does not execute experiment files, load model
weights, fetch remote evidence, create annotations, PR comments or artifacts,
or make an earlier same-job step outside the dedicated verification job
contract safe. It appends only the bounded summary to the runner
`GITHUB_STEP_SUMMARY` file when that variable names a safe path.
It does not promise macOS; an unclaimed OS fails closed with `status: error`
and exit `2`.

## Validation plus an opt-in assurance policy (experiment scope only)

The recipe and the composite Action are validation checks, not assurance policy
gates. They remain unchanged and the Action has no policy input. A project that
wants an explicit assurance policy can use the existing experiment-scope CLI
command:

```text
flagmark experiment assurance-gate PATH --policy POLICY [--policy POLICY ...]
    [--run RUN_ID ... | --result RESULT_ID ... | --artifact ARTIFACT_ID ... | --claim CLAIM_ID ...]
    [--json]
```

(also `runevidence assurance-gate`). See the existing
[assurance policy gate](claim-review-and-assurance.md#assurance-policy-gate)
contract for the complete selection grammar. It is read-only, writes nothing,
takes no lock, uses no database and makes no network access. `--policy` is
required and repeatable; there is no default or inferred policy, and duplicate
names are deduplicated. Each value must be an exact, case-sensitive member of
this fixed set:

- `verified-results`: every selected result is `value_verified` with
  `value_verified: true`; a locator-less result fails.
- `verified-artifacts`: every selected artifact is `byte_verified` with
  `byte_verified: true`; directory artifacts, volatile files and digest-less
  files fail.
- `verified-provenance-pins`: every selected pin is `verified_present_bytes`;
  zero selected pins is `EMPTY_SCOPE` exit `2`, never a vacuous pass.

The command is experiment scope only in v1. There is no workspace-level
assurance policy gate: a workspace root is not a gate target, and workspace
scope remains validation-only without a policy gate or a workspace provenance
report. Policy evaluation reuses the existing
[assurance report](claim-review-and-assurance.md#evidence-assurance-report) and
does not evaluate scientific validity, claim truth or reproducibility.

Gate exit codes are separate from validation consistency:

- `0`: every requested policy passed on non-empty selected rows and the
  manifest-wide integrity check reported no errors. This is a limited policy
  result, not a scientific truth verdict.
- `1`: one or more selected rows failed a requested policy, or manifest
  integrity reported errors. A manifest integrity failure fails the gate even
  when selected rows look verified.
- `2`: the gate could not evaluate the request. This includes missing or
  unknown `--policy`, an invalid or conflicting selector, an unknown ID, empty
  selection, manifest load failure, argparse usage errors and unexpected
  failures.

The output shape depends on the failure class, matching the existing
[assurance policy gate](claim-review-and-assurance.md#assurance-policy-gate)
contract:

- Successful evaluation with `--json` prints one
  `runevidence-assurance-gate-v1` result document; without `--json` it prints
  the bounded text gate report.
- Semantic gate refusals using the fixed codes `INVALID_POLICY`,
  `INVALID_SELECTION`, `CONFLICTING_SELECTION`, `UNKNOWN_ID`, `EMPTY_SCOPE`
  and `ASSURANCE_ERROR` are the only errors that print one
  `runevidence-assurance-gate-error-v1` document with `--json`, or one fixed
  `ERROR (<CODE>): ...` line without `--json`. They do not echo submitted
  values.
- Missing, unreadable, corrupt or schema-invalid manifest load failures reuse
  the existing loader report exactly as `assurance` does: with `--json` they
  print validate-shaped loader JSON with top-level `manifest`, `ok: false`,
  `exit_code: 2`, `counts` and `findings`, and no gate format document or
  policy evaluation; without `--json` text prints loader findings such as
  `ERROR manifest-not-found: ...` followed by
  `INVALID: manifest could not be checked (exit 2)`.
- Missing `PATH`, missing `--policy`, unknown options and missing option values
  are ordinary argparse usage errors printed to stderr with stdout empty and
  exit `2`, even when `--json` is passed; they emit no JSON document.
- Unexpected report-building errors and a broken output pipe map to the fixed
  `ASSURANCE_ERROR` semantic refusal, exit `2`.

### Combine validation and a policy in CI

Do not add a policy step or policy input to the composite Action or to the
recipe's dedicated verification job; keep that job's fixed steps unchanged. A
separate opt-in experiment-scope CLI job can run both read-only commands with
the same pinned checkout and `actions/setup-python` steps, the same isolated
install and absolute console entry point, a clean working directory outside the
checkout and the same stop-commands output frame as the recipe. The wrapper
resolves the installed entry point to an absolute path and resolves the
configured target inside the checkout; `$FLAGMARK_BIN` and `$FLAGMARK_TARGET`
in the example are local wrapper names, not new Action inputs. Inside that
wrapper, invoke the two commands against the same resolved absolute experiment
path:

```text
"$FLAGMARK_BIN" experiment validate --strict -- "$FLAGMARK_TARGET"
"$FLAGMARK_BIN" experiment assurance-gate --policy verified-results -- "$FLAGMARK_TARGET"
```

Repeat `--policy` to require more than one policy, for example `--policy
verified-results --policy verified-artifacts`. The two exit codes are distinct
checks: a green validation is consistency under `--strict`, and a green gate
is the explicitly selected assurance policy plus manifest integrity; neither
result replaces the other. On the generic example, `verified-results` and
`verified-artifacts` pass with exit `0`, while `verified-provenance-pins`
returns `ERROR (EMPTY_SCOPE)` exit `2` because that example records no pins.

Pin guidance and current availability:

- Version pin: use the same exact published version and isolated install rule
  as the recipe (`FLAGMARK_VERSION`). However, as of 2026-12-21 the published
  `0.2.0a2` package does not include `assurance-gate`; the command is on current
  `main` with package metadata still at `0.2.0a2`, and the proposed `0.2.0a3`
  release notes are an unpublished draft. Pinning `FLAGMARK_VERSION: "0.2.0a2"`
  therefore cannot run this gate and exits `2` with an unknown-subcommand usage
  error. Pin an exact later published version once one includes the command; do
  not claim the existing `0.2.0a2` pin runs it.
- Source-revision pin: the same immutable full 40-lowercase-hex commit rule
  applies. A source revision containing the command exists on `main` (the
  command landed in `1f3ebf33960243270cae2026f9f0ce29fde0db47`), but the
  composite Action's `source-revision` input still runs only strict validation
  and its non-gating diagnostic, with no policy gate. A separate CLI policy job
  that builds a source revision must use the same verified fresh checkout,
  isolated pip install and entry-point hardening as the Action; never use a
  branch, tag, `@main` or mutable ref. The package version metadata in that
  checkout remains `0.2.0a2`, so version metadata alone does not prove
  `assurance-gate` is present.

## Dedicated verification job rule

The recipe's and Action's dedicated verification job must contain only these
steps, in order:

1. The pinned `actions/checkout` step by full 40-hex commit SHA with
   `persist-credentials: false`.
2. The pinned `actions/setup-python` step by full 40-hex commit SHA with
   Python 3.10 or newer. The example uses Python 3.12. The workflow reads the
   setup-python `python-path` output as the absolute interpreter path.
3. Optional exact-pinned, index-only adapter install steps described below.
4. The fixed FlagMark recipe steps, or the pinned composite Action.

Do not add any other step before, between or after them. In particular, no
earlier same-job step may install from a requirements file or from the
checkout, import or run checkout content, write a `.pth` file into
site-packages or otherwise modify the interpreter, write `PIP_*` variables to
`GITHUB_ENV`, or write a directory to `GITHUB_PATH`.

That rule is mandatory because the version pin and checkout shadowing
guarantee do not hold otherwise. `python -I` ignores `PYTHONPATH`, user site
and the current directory, but it does not disable `.pth` processing. A
`GITHUB_ENV` write can feed `PIP_INDEX_URL`, `PIP_FIND_LINKS` or other pip
settings into later steps. A `GITHUB_PATH` write can put a fake interpreter,
`pip` or `flagmark` console script ahead of the pinned interpreter. Those
effects survive the later recipe checks, so a workflow with any such earlier
step is outside this recipe's contract and must not be described or tested as
safe or green.

## Isolated install and entry point hardening

The install step uses the absolute setup-python interpreter path and runs pip
from a fresh temporary directory under `$RUNNER_TEMP` outside
`$GITHUB_WORKSPACE`. It creates that directory with the pinned interpreter,
changes the pip working directory into it, removes every environment variable
whose name starts with `PIP_` (case-insensitive), and runs:

```text
python -I -m pip --isolated install --disable-pip-version-check --no-input --only-binary=:all: "flagmark==${FLAGMARK_VERSION}"
```

`--isolated` makes pip ignore environment variables and user configuration
files, and removing every `PIP_*` variable is defence in depth against
inherited settings. The runner image's global pip configuration remains
trusted. `--only-binary=:all:` refuses source distributions and prevents a
build-backend fetch in version mode. No unpinned package, `--upgrade`,
`--pre`, extra index, `--find-links`, URL, local path or extras are accepted.
The recipe validates `FLAGMARK_VERSION` as an exact package version before
calling pip. Any nonzero pip exit, including pip's common exit `1`, is mapped
by the fixed install wrapper to exit `2` with a fixed error. It is never
reported as a findings exit `1` and no validation result is reported.

After install, the validation and assurance helpers resolve the installed
`flagmark` console entry point from the interpreter's
`sysconfig.get_path("scripts")` directory: `flagmark` on POSIX and
`flagmark.exe` on Windows. The entry point must not be a symlink by `lstat`,
must resolve to an existing regular file outside `$GITHUB_WORKSPACE`, and the
installed distribution metadata version must equal `FLAGMARK_VERSION`. A
missing, symlinked, non-regular, workspace-contained or wrong-version entry
point fails closed with exit `2`. The recipe invokes that absolute path
directly. It never runs bare `flagmark` from `PATH`, never runs
`python -m flagmark` or `python -m runevidence`, and never searches the
checkout for an executable.

Validation runs from a second clean working directory outside
`$GITHUB_WORKSPACE` with every `PYTHON*` variable removed from the child
environment. The child environment also removes every `PIP_*` variable and
`BASH_ENV`, `ENV`, `LD_*` and `DYLD_*` variables. The fixed command form is:

```text
"$FLAGMARK_BIN" "${FLAGMARK_SCOPE}" validate --strict -- "<absolute target>"
```

where `FLAGMARK_BIN` is the resolved absolute entry point and the absolute
target is the validated top-level `FLAGMARK_PATH` resolved inside
`$GITHUB_WORKSPACE`. `--strict` always passes, so warnings fail. The `--`
terminator ensures a path beginning with `-` is still a path. The recipe never
uses the workspace command's optional `ROOT` default of `.`.

Each CLI invocation's stdout and stderr is wrapped between
`::stop-commands::<token>` and `::<token>::` markers, where the token is
generated per invocation with a cryptographic random source
(`secrets.token_hex(32)`). The token stays in the fixed helper's memory, is
never passed to the child environment or argv, is never separately echoed or
exported, is never written to `GITHUB_ENV`, `GITHUB_OUTPUT` or `GITHUB_PATH`,
and is not a shell variable. The recipe sets `set +x` before marker-emitting
steps. The resume marker is emitted on both success and failure before the step
exits with the mapped code. If writing a marker fails with a broken pipe, the
helper detaches stdout to the null device, reports the fixed
`Could not write recipe output; exit code 2.` error on stderr when available
and exits 2; a broken stderr while reporting a fixed error is also detached so
interpreter shutdown does not replace the fixed exit code. Untrusted filenames,
IDs, claim text and assurance output therefore remain inert log data and cannot
inject workflow commands.

There is no `continue-on-error`, no `|| true`, no ignored exit code and no
`if: always()` success rewrite. A timeout or cancellation is a failed or
cancelled job, never green. Output is job logs only: the recipe makes no pull
request comments, creates no check annotations from untrusted text, uploads no
artifacts and sends no telemetry. It never runs a writer such as `init`,
`rehash`, `add`, `migrate`, `conditions`, `rescan`, `patch`, `db-import` or
`db-export`, and it does not write to the checked-out source.

## Optional exact-pinned adapters

When a validation needs an optional adapter, add it only as an explicit
exact-pinned, index-only install step in the dedicated verification job, after
the pinned setup-python step and before the fixed FlagMark install and
validation steps or before the pinned composite Action. The adapter
distribution must be named as an exact `flagmark-<adapter>==<version>` with no
`latest`, mutable tag, unpinned name, extras, range, URL, local path, VCS
reference, `--find-links` or requirements file. Choose the adapter version
explicitly: in the recipe workflow it must match `FLAGMARK_VERSION`, with the
Action in version mode it must match the `version` input, and with the Action
in source-revision mode there is no `FLAGMARK_VERSION` input, so choose the
exact adapter version consistent with the selected source revision yourself
and keep that exact pin in the step before the Action. The Action never infers
or installs unpinned adapters. The adapter step must use the same isolated pip
form, clean directory outside the checkout, absolute setup-python interpreter,
`--isolated`, `--only-binary=:all:`, every `PIP_*` variable removed, explicit
`shell: bash` on every runner including `windows-latest`, and nonzero install
exit mapped to exit `2`.

For example, this complete recipe step installs the pinned MLflow adapter
using the same `FLAGMARK_VERSION` pin and cleaning rules as the recipe; an
Action job uses the same step with the explicitly chosen exact adapter version
before the Action:

```yaml
- name: Install pinned flagmark-mlflow adapter
  shell: bash
  env:
    PYTHON_BIN: ${{ steps.python.outputs.python-path }}
  run: |
    set +x
    set -euo pipefail
    "$PYTHON_BIN" -I - <<'PY'
    import os
    import re
    import shutil
    import subprocess
    import sys
    import tempfile

    VERSION_RE = re.compile(
        r"^[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?$"
    )

    def fail(message):
        print(f"FlagMark recipe error: {message}", file=sys.stderr)
        raise SystemExit(2)

    def inside(path, root):
        try:
            return os.path.commonpath([os.path.realpath(path), root]) == root
        except ValueError:
            return False

    version = os.environ.get("FLAGMARK_VERSION", "")
    if not VERSION_RE.fullmatch(version):
        fail("FLAGMARK_VERSION must be an exact package version such as 0.2.0a2.")
    workspace = os.environ.get("GITHUB_WORKSPACE", "")
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    if not workspace or not os.path.isabs(workspace) or not runner_temp or not os.path.isabs(runner_temp):
        fail("GITHUB_WORKSPACE and RUNNER_TEMP must be absolute paths set by the runner.")
    if not os.path.isabs(sys.executable):
        fail("The pinned Python interpreter must be an absolute path.")
    workspace_real = os.path.realpath(workspace)
    if inside(runner_temp, workspace_real):
        fail("RUNNER_TEMP must be outside GITHUB_WORKSPACE.")
    try:
        install_dir = tempfile.mkdtemp(prefix="flagmark-adapter-", dir=runner_temp)
    except OSError:
        fail("Could not create the isolated adapter install directory.")
    try:
        if inside(install_dir, workspace_real):
            fail("The isolated adapter install directory must be outside GITHUB_WORKSPACE.")
        env = {}
        for key, value in os.environ.items():
            upper = key.upper()
            if upper.startswith("PIP_") or upper.startswith("PYTHON"):
                continue
            if upper in {"BASH_ENV", "ENV"}:
                continue
            if upper.startswith("LD_") or upper.startswith("DYLD_"):
                continue
            env[key] = value
        completed = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                "--only-binary=:all:",
                f"flagmark-mlflow=={version}",
            ],
            cwd=install_dir,
            env=env,
            check=False,
        )
    except OSError:
        fail("Could not start the isolated adapter pip install.")
    finally:
        shutil.rmtree(install_dir, ignore_errors=True)
    if completed.returncode != 0:
        fail("Installing the pinned adapter failed; exit code 2.")
    PY
```

The example maps explicit install failures and any nonzero pip exit to
exit `2`. It does not wrap every unexpected Python exception in one top-level
handler, so an unexpected interpreter error there would print a traceback and
exit nonzero instead of a fixed recipe error.

Adapter transitive dependencies are fetched from the configured index without
a hash pin, the same documented limit as the source-revision build's unpinned
build-backend fetch and the policy in section 5.7 of the workflow RFC. Adapter
steps must be ordered after the pinned setup-python step and before the fixed
FlagMark install or pinned composite Action inside the dedicated verification
job; the Action cannot detect or neutralize an earlier same-job step outside
that rule. A team that needs a fully hash-locked dependency set cannot
pre-install FlagMark, a requirements file or checkout code in this job; that
would violate the dedicated-job rule and needs a separate design.

## Exit codes and failure behaviour

The recipe preserves FlagMark's `0`/`1`/`2` meanings and never turns a failed
step into green:

| Condition | Representative output | Exit | Workflow result |
| --- | --- | --- | --- |
| Clean experiment or workspace, strict validation | `OK: 0 errors, 0 warnings (exit 0)` or `OK: exit 0` | `0` | Green only for consistency under the selected checks in that run |
| Changed metric or artifact bytes | `hash-mismatch`, `result-value-mismatch`, `claim-at-risk`, `FAIL: 4 errors, 0 warnings (exit 1)` | `1` | Red findings, not an install or usage error |
| Strict warning such as `result-unverified`, `result-unverifiable` or `claim-unverified` | Warning line then `FAIL: ... (exit 1)` | `1` | Red findings under the default strict mode |
| Present but corrupt, unreadable or over-cap workspace member manifest | Text shows an `ERROR Could not read manifest...` line, dependent claims `at-risk` and `FAIL: exit 1`; JSON has member `load_error` and `exit_code: 1` | `1` | Red findings, not could-not-check |
| Missing experiment manifest | `manifest-not-found`, `INVALID: manifest could not be checked (exit 2)` | `2` | Red could-not-check, never green |
| Missing workspace document or missing member manifest | `rungraph-error` JSON envelope on stdout with `exit_code: 2` | `2` | Red could-not-check |
| Invalid scope, invalid or unsafe path or CLI usage error | Fixed recipe error, scope error or argparse usage text on stderr | `2` | Red could-not-check |
| Unsupported platform feature, such as a POSIX-only adapter on Windows or directory artifacts on a non-Linux/ext4 filesystem | Existing refusal or finding, for example an adapter refusal or unverified warning | `1` or `2` as the existing CLI defines | Red, never silently skipped |
| Failed install, wrong installed version, missing or unsafe entry point | Fixed recipe error from the install or entry point wrapper | `2` | Red could-not-check; no validation result is reported |
| Any nonzero experiment assurance diagnostic exit after clean validation | Fixed recipe error from the assurance wrapper | `2` | Red could-not-check |
| Completed experiment assurance diagnostic with declared-only pins or unverified results | Assurance category report | `0` | Non-gating diagnostic; validation result stays green and is not described as verified provenance |
| Timeout or cancellation | Runner cancellation or timeout | Nonzero or cancelled | Never green |

Install failure and assurance diagnostic failure are explicitly mapped to
`exit 2`, never to findings `exit 1`. A failed assurance diagnostic cannot be
silently green even when the CLI reports an unexpected `1` from a traceback or
broken pipe.

### Primary negative traces

The recipe test plan uses one positive trace and three primary negative
traces:

- **A, changed metric (findings, exit `1`):** change
  `runs/tuned/metrics.json` `accuracy` from `1.0` to `0.75` in the experiment
  copy, or change a member metric in the workspace copy. The check is red with
  exit `1`, naming `hash-mismatch`, `result-value-mismatch` and the affected
  `claim-at-risk` claims, or workspace `FAIL: exit 1`. The log is a findings
  failure, not an install or usage failure.
- **B, missing manifest (could-not-check, exit `2`):** delete
  `runevidence.json` from the experiment copy or `rungraph.json` or a member
  manifest from the workspace copy. The check is red with exit `2`; experiment
  logs show `manifest-not-found` and
  `INVALID: manifest could not be checked (exit 2)`, while workspace logs show
  the `rungraph-error` envelope.
- **C, failed install (could-not-check, exit `2`):** set `FLAGMARK_VERSION` to
  a nonexistent valid version such as `999.999.999`. Raw pip commonly exits
  `1`, so the fixed install wrapper maps any nonzero pip exit to exit `2` with
  a fixed error. The install step fails before validation; the job is red and
  never reports a validation result. This is exit `2` could-not-check, not
  findings exit `1`.

Supplementary error rows are documented above: usage errors and omitted CLI
paths exit `2`, an invalid or missing `rungraph.json` or missing member
manifest is a `rungraph-error` envelope with exit `2`, and a present corrupt
member manifest is findings exit `1` with `load_error`. A CLI-only
`workspace validate` with omitted `ROOT` defaults to `.` and is not an argparse
usage error; this recipe always passes one explicit absolute path and does not
use that default. An unsupported platform feature such as a POSIX-only adapter
on Windows or directory artifacts on a non-Linux/ext4 filesystem keeps the
existing CLI refusal or warning and is never silently skipped. The recipe does
not pass `--directory-artifacts`.

## Trust boundary and base-branch governance

Under `pull_request`, GitHub runs the workflow definition from the pull request
merge commit. The pull request author therefore controls the workflow file,
`FLAGMARK_VERSION`, `FLAGMARK_SCOPE`, `FLAGMARK_PATH`, the `uses:` action
SHAs, including the pinned composite Action SHA, and `--strict`, and can change
evidence bytes and rehash the manifest so
that validation stays green. This check catches accidental or unreviewed
evidence drift, not a pull request author who edits the workflow or rehashes
the manifest. Its integrity depends on base-branch governance: a required
status check, code-owner review or protected workflow paths for
`.github/workflows/**`, and reviewers reading `runevidence.json` and
`rungraph.json` diffs. Reviewers also verify that the workflow satisfies the
dedicated verification job rule and has no earlier same-job step outside the
named pinned steps.

The composite Action adds no third-party `uses:` steps and no nested action
dependency. Its pin policy is the same as the recipe: FlagMark itself is pinned
by exact version or exact lowercase 40-hex source commit, with no mutable
latest fallback. Version mode installs binary wheels only with
`--only-binary=:all:` and fetches no build backend. Source-revision mode builds
from a verified fresh checkout and fetches the declared build-backend
requirement from the configured index without a hash pin; adapter transitive
dependencies are also fetched from the configured index without a hash pin.
The source-revision build imports the unpinned build-backend requirement from
the configured index; version mode avoids that fetch.
Teams that need a fully hash-locked dependency set cannot pre-install FlagMark,
a requirements file or checkout code in the verification job; that would
violate the dedicated-job rule and needs a separate design. The Action cannot
detect or neutralize an earlier same-job step that installs from requirements
or the checkout, imports or runs checkout content, drops a `.pth` into
site-packages, writes `PIP_*` to `GITHUB_ENV` or writes a directory to
`GITHUB_PATH`.

The workflow grants only `contents: read` at workflow and job level, uses
`persist-credentials: false`, contains no secret expressions or write tokens,
does not use `pull_request_target` or `issue_comment` commands, does not
comment on pull requests, does not upload artifacts and does not write to the
repository. The only network access is the package install step from the
configured HTTPS package index; validation and assurance run offline inside
FlagMark. The package index, runner image, its global pip configuration, the
pinned action commits and the Python interpreter are trusted under that
base-branch governance. Pull request contents, manifests, claim text, metadata,
artifact bytes, filenames and checkout files that could shadow Python imports
or commands (`pip.py`, `pip/`, `flagmark/`, `runevidence/`, `sitecustomize.py`,
fake `flagmark` shims and `PYTHONPATH` values) are untrusted. In the dedicated
job, isolated install and entry point resolution do not import or execute
those checkout files.

The local Linux adversarial qualification exercises unusual and invalid input
paths and options, same-job nonconforming workflow fixtures, checkout shadowing
files and shims, PR-controlled filenames, IDs, claim text and workflow-command
strings, broken pipes, cancellation and timeout, and checks that the tested
source trees stay byte-identical afterward. It uses the local harness and does
not run `act` or a hosted Windows job, so the Windows execution limits below
still apply.

## Linux and Windows support

The example uses `ubuntu-latest` and Python `3.12`. Python 3.10 or newer is
supported. Linux execution is qualified by the local recipe harness and hosted
Linux runs. The workflow syntax supports `windows-latest` as an alternative
`runs-on` value: every `run:` step in the recipe sets explicit `shell: bash`,
which uses Git Bash on `windows-latest`, and the shape, documentation and
optional adapter checks are platform-neutral. However, the local recipe
harness executes only on POSIX runners, and no hosted Windows run of the
recipe has been recorded. Treat Windows recipe execution as unverified until
it is qualified by a Windows CI run or a disposable Windows run. There is no
PowerShell or CMD recipe variant in this version; Windows PowerShell and CMD
users are not covered by the workflow recipe, and Git Bash path behaviour is
called out here rather than implied. Treat `FLAGMARK_PATH` as a
repository-relative path using forward slashes; absolute Windows drive paths,
UNC paths and `..` components are refused.

The composite Action also promises Linux and Windows on Python 3.10 or newer,
uses the interpreter established by the pinned `actions/setup-python` step and
resolves `flagmark.exe` in the interpreter scripts directory on Windows. Its
local launcher and workflow-equivalent harness run on Linux only, and no hosted
Windows Action run has been recorded yet. Treat Windows Action execution as
unverified until it is qualified by a Windows CI run or a disposable Windows
run, and use `FLAGMARK_PATH` style forward-slash relative `path` inputs.
macOS is not promised for the Action; it fails closed with `status: error` and
exit `2`.

Platform limitations of the CLI still apply and are not hidden by the recipe:

- `generic`, `hydra`, `mlflow` and `tensorboard` adapters are available on
  Linux and Windows.
- `keras`, `lightning`, `sacred` and `wandb` are POSIX-only adapters and are
  refused on Windows because they need POSIX directory-descriptor reads. A
  workflow that needs one of them on Windows will be red under the existing
  CLI/platform contract, not silently skipped.
- Directory artifacts are Linux/ext4 only and are not enabled by this recipe.
- The recipe is qualified on Linux; Windows execution through `shell: bash`
  is not yet qualified, and macOS is not qualified or promised for this
  integration.

The existing CLI may print an absolute manifest path under
`$GITHUB_WORKSPACE` in its job log, for example in `Checking ...` and in the
assurance report. That is runner workspace log data, not an action output,
comment or annotation.

## Workspace provenance limitation

`flagmark workspace validate --strict` checks member manifests, member evidence
and workspace claims, and fails on workspace errors, member `load_error`
findings and strict warnings. It has no workspace-level assurance command or
equivalent diagnostic in this recipe. Declared-only provenance pins or legacy
locator-less results in member experiments are therefore not surfaced by a
workspace check, and a green workspace check is not a full workspace provenance
survey. The separate experiment-scope
[assurance policy gate](#validation-plus-an-opt-in-assurance-policy-experiment-scope-only)
does not support workspace scope and is not part of this recipe or the
composite Action.
