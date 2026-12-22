# Readable GitHub Action failure and findings summary RFC

Status: design proposal v3, documentation only, third design-gate amendment to
the Q05 CI verification RFC for Q09. Nothing in this document changes source,
tests, schemas, adapters, workflows, release automation or runtime behaviour.
It is written against `main` at
`ac5a6c2fe98edb71920ed2fec85037403e70ad81` (FlagMark `0.2.0a2`, including the
merged Q07 composite Action, Q15 and Q16 batch locators and Q13 claim-text
correction). Security classification: design gate and security-adjacent,
because the summary renders pull-request-controlled text in CI output and
because false-green output is the main hazard. The eligible review panel is
the same three-seat security-adjacent panel as Q05: the direct-route first
security seat (no fallback route), the second security seat and the third
security seat only. No non-security additional seat, no hosted fallback seat,
no alternate-model-family fallback seat and no other model family is eligible.
No implementation is authorised until that panel unanimously accepts this RFC.
Amendment history and verification are recorded in section 7.

Queue order: the priority queue orders Q09 after Q08 (Action adversarial
qualification). At this amendment, as a point-in-time snapshot, Q08 is PR #364
on `fix/q08-action-adversarial` (head
`3fe8f93296142249f526c733293cc2c32d12e6a3`), open and not merged. Q09
implementation waits for Q08 to be accepted and merged, or for the owner to
record an explicit deviation; this RFC changes no Action code.

## 1. Summary and decisions

The shipped Q07 composite Action already preserves the CLI's `0`/`1`/`2`
result contract and writes three fixed outputs: `exit-code`, `status` and
`flagmark-version`. It does not create a readable failure summary. On a red
check a researcher sees the raw CLI log plus a final metadata line, and must
scan long finding text or dense JSON to discover which claim, result or
artifact is affected, whether the check found a finding or could not run, and
which file changed. Exit status alone says only "not green".

Q09 adds one bounded, sanitized Markdown summary built from the existing
`validate --json` output. It does not change the CLI, its JSON format codes or
fields, its text output, schemas, finding codes, exit codes or the Action's
three existing outputs. It does not add write tokens, PR comments, annotations,
artifacts, network calls, telemetry, claim rewriting or scientific judgement.

The proposed contract is:

- The Action invokes the existing read-only validation command with `--json`
  once, streams the captured child output inside the existing stop-commands
  framing, and builds the summary from that same structured result. There is
  no second validation invocation. Child stdout and stderr are piped
  separately and drained concurrently through a tee so a blocked stderr pipe
  cannot deadlock the child; stdout is captured up to the 2097152-byte limit.
  A failed tee write maps to error `2` and draining continues to child exit.
  The Action log interleaving of stdout and stderr changes from today's
  child-merged stream.
- The canonical summary is UTF-8 Markdown with LF line endings, at most 32768
  bytes, deterministic field and row ordering, and fixed truncation markers.
- The summary is emitted to standard output inside a fresh per-summary
  stop-commands frame and, when the runner provides a safe `GITHUB_STEP_SUMMARY`
  path, appended to that runner file. The repository is never written, no PR
  comment or check annotation is created and no token or secret is required.
- The summary is emitted for every terminal Action outcome: clean `0`,
  findings `1`, error `2`, assurance diagnostic failure after a clean
  validation, input or install failure before validation, and malformed or
  partial structured output. A clean summary is emitted only when validation
  exited `0` with complete, consistent JSON and every Action output write
  succeeded.
- All strings from the validation JSON and validated input metadata are
  treated as untrusted PR data. They are NFC-normalized, control characters,
  ANSI escapes, newlines, bidi and zero-width characters are rendered as
  visible escapes, HTML and Markdown syntax is neutralized, and Markdown
  punctuation including `:`, `[`, `]`, `*`, `_`, `~`, `#`, `!`, `|`,
  backslash and backtick is escaped. `@` is rendered as the visible
  four-character ASCII escape `\x40` so no `@` reaches the Markdown renderer.
  Colon escaping blocks workflow-command `::` sequences and the direct
  `http://`, `https://` and `javascript:` autolinks tested in cmark-gfm, but it
  is not a general scheme guard: cmark-gfm still forms `mailto:` and `xmpp:`
  autolinks from scheme text with an escaped colon, and forms email autolinks
  from `user\@example.com`, `user\@example\.com` and `user&#64;example.com`.
  Removing `@` blocks those email, `mailto:` and `xmpp:` forms. The dot
  immediately after a case-insensitive `www` is escaped as `\.`, including the
  first dot of an appended truncation suffix, so `www.example.com`,
  `WWW.EXAMPLE.COM` and a field truncated right after `www` (`www\...`) cannot
  form autolinks. The escaping is verified with cmark-gfm, and absolute local
  or runner paths are redacted.
- Relative links are rendered only for paths that resolve inside the workspace
  to an existing path and pass strict relative-path checks. Absolute paths,
  schemes such as `http:`, `https:`, `javascript:` and `file:`, traversal,
  Windows drives, UNC paths and invented source links are refused. GitHub
  rendered run pages may resolve relative hrefs against the run URL rather
  than the repository tree, so Q09 requires a check on a hosted run; if
  relative links are broken there, the fallback is sanitized plain relative
  path text with no link. Trusted `blob/<commit-sha>` URLs require a separate
  amendment and are not invented here.
- The original CLI exit code and the Action status and exit code are shown
  separately. When they differ, for example a clean validation followed by a
  failed assurance diagnostic, the Action reports error `2` and the summary
  says it does not claim success.
- Partial, truncated, malformed, inconsistent, unverified, cancelled or
  failed output never becomes a clean summary. Broken pipe on standard output
  maps the Action to error `2`, updates `GITHUB_OUTPUT` to error, appends the
  fixed correction line to any step summary already written, and suppresses
  interpreter shutdown pipe noise so the process exits `2` rather than a
  traceback or exit `120`.
- `GITHUB_OUTPUT` path safety is checked at startup before validation. An
  invalid or unsafe path exits `2`, logs a fixed sanitized error, emits the
  fixed error summary to stdout inside a stop-commands frame when stdout is
  writable, and writes no step summary because runner path containment has not
  been checked yet. Otherwise summaries are emitted first and writing the
  three `GITHUB_OUTPUT` fields in one buffered append payload is the final
  write. The launcher records the pre-write file size, checks the returned
  write count and the new file size, and attempts to truncate the file back to
  the pre-write size on any short return, exception or size mismatch before
  treating the write as failed. If that write fails or is partial, the outcome
  becomes error `2`, a fixed framed correction line is attempted on stdout,
  the same correction line is appended to any step summary already written on
  a best-effort basis, and a best-effort append of `exit-code=2` and
  `status=error` overrides is attempted on a fresh line boundary. The override
  append uses the same pre-write size check and attempts the same rollback
  truncation on a short return or exception. A fixed sanitized error is logged
  and the process exits `2`. When the rollback truncation succeeds, the failed
  payload bytes are removed before the override attempt, so a failed output
  write plus a failed override exposes no clean status pair from the Action. If
  the rollback truncate itself fails, the failed payload bytes remain in the
  file: a successful override append then puts `exit-code=2` and `status=error`
  after the retained raw `exit-code=0` or `status=clean` lines so last-value-wins
  outputs are error, while a failed override append leaves those clean lines in
  the file and exit `2` remains authoritative. If a correction or override
  append also fails, the process still exits `2`, and an already-written clean
  summary may remain uncorrected. A clean summary is final and uncorrected only
  when the Action exits `0` and every output and summary write succeeded.
- The Action still exits `0` for clean, `1` for findings and `2` for every
  error or could-not-check case. Its three fixed outputs keep their existing
  values and meanings.

## 2. Inventory of current Action output, CLI structures and governing rules

### 2.1 Current Action metadata, launcher and logs

The Action is a composite Action at
`.github/actions/flagmark-verify/action.yml` with a fixed Python launcher in
the same directory. The metadata declares inputs `scope`, `path`, `strict`,
`version` and `source-revision`, and outputs `exit-code`, `status` and
`flagmark-version`. Its single step maps the inputs into `FLAGMARK_INPUT_*`
environment variables, runs `set +x` and executes
`python -I "$GITHUB_ACTION_PATH/launcher.py"`. No input expression is
interpolated into the shell script and no third-party `uses:` step is present.

The launcher currently does the following:

- Validates inputs before any network call. `scope` is exactly `experiment` or
  `workspace`; `strict` is lowercase `true` or `false`; exactly one of
  `version` or `source-revision` is present; `path` is non-empty, relative, no
  traversal components and no ASCII control characters. Invalid inputs fail
  with a fixed sanitized error and exit `2`.
- Validates `GITHUB_OUTPUT` before runtime and input checks: it must be an
  absolute path outside the workspace. An invalid or unsafe path currently
  logs a fixed sanitized error on standard error and exits `2` without a
  summary. Q09 keeps the validation and adds a stdout error summary as defined
  in section 3.1. `GITHUB_WORKSPACE` and `RUNNER_TEMP` must also be absolute
  paths with `RUNNER_TEMP` outside the workspace.
- Creates a fresh temporary work root under `RUNNER_TEMP` outside the
  workspace, installs FlagMark in an isolated temporary directory, resolves the
  installed console entry point from the interpreter scripts directory, checks
  that the entry point is a regular non-symlink file outside the workspace,
  verifies the installed distribution version and `--version` output, and runs
  the CLI from a clean working directory with scrubbed `PYTHON*`, `PIP_*`,
  `BASH_ENV`, `ENV`, `LD_*`, `DYLD_*` and Git override variables.
- Wraps every child invocation in a per-invocation random stop-commands frame,
  `::stop-commands::<64-hex-token>` before the child and `::<token>::` after it.
  The token is generated in memory with `secrets.token_hex(32)`, is never passed
  to the child environment or argv, and is never written to `GITHUB_OUTPUT`,
  `GITHUB_ENV` or `GITHUB_PATH`.
- Streams the validation command `[entry, scope, "validate", (--strict), "--",
  target]` and, for a clean experiment only, the read-only non-gating
  `[entry, "experiment", "assurance", "--", target]` diagnostic. The validation
  command currently does not pass `--json`. Workspace scope skips assurance.
  The current launcher attaches child stderr to stdout and captures both
  through one merged stream. Q09 deliberately separates the pipes, drains both
  concurrently through a tee to prevent a full pipe deadlock, captures only
  stdout up to the bounded JSON limit, and accepts that stdout/stderr
  interleaving in the job log changes from today's child-merged stream.
- Logs fixed bounded metadata lines for OS and Python, scope, strict flag,
  sanitized input path, requested version or source revision, installed
  version, `--version` output and the final line
  `FlagMark Action: exit-code=<n> status=<status> flagmark-version=<json>`.
  Existing CLI output in the job log can contain the absolute manifest path
  under `GITHUB_WORKSPACE`; Q05 accepts that log data and forbids promoting it
  into Action outputs or a Q09 summary.
- Writes only `exit-code`, `status` and `flagmark-version` to `GITHUB_OUTPUT`
  after the current diagnostic metadata. It does not read
  `GITHUB_STEP_SUMMARY`, does not create annotations or step summaries, does
  not comment on pull requests and does not upload artifacts. Q09 preserves
  the three output values and meanings, adds summaries, and defines the final
  output and summary write ordering in section 3.1.
- Maps validation return code `0`, `1` or `2` to status `clean`, `findings` or
  `error`; any other return code, start failure, marker failure, install
  failure, version mismatch or assurance nonzero exit maps to error `2`.

### 2.2 Current `validate --json` and text structures

The existing CLI is unchanged by this RFC. The following structures were
observed on disposable copies of `examples/generic-experiment` and
`examples/workspace-study` with the built working tree at the declared base.

Experiment clean, exit `0`, text:

```text
Checking <workspace>/examples/generic-experiment/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Experiment clean, exit `0`, JSON:

```json
{
  "manifest": "<workspace>/examples/generic-experiment/runevidence.json",
  "ok": true,
  "exit_code": 0,
  "counts": {"error": 0, "warning": 0, "info": 0},
  "findings": []
}
```

Experiment with an intentionally changed metric, exit `1`. The JSON document
has the same top-level fields, `ok: false`, `exit_code: 1`, non-zero `counts`
and a `findings` list. Each finding has `code`, `severity`, `message`,
`subject`, `path` and `hint`. A changed baseline metric produces
`hash-mismatch` with subject `baseline-metrics` and relative path
`runs/baseline/metrics.json`, `result-value-mismatch` with subject
`baseline-accuracy`, and `claim-at-risk` with subject `claim-tuning-helps`.
The hint contains the claim text and a remediation command. The text output
lists `ERROR` lines and `FAIL: 3 errors, 0 warnings (exit 1)`.

Experiment missing manifest, exit `2`. The text output has `ERROR
manifest-not-found: No manifest at <absolute path>`, a hint containing the
absolute path, and `INVALID: manifest could not be checked (exit 2)`. The JSON
document has `ok: false`, `exit_code: 2`, one finding with code
`manifest-not-found`, a null subject, an absolute `path` under the workspace
and message and hint text containing that absolute path. An argparse usage
error exits `2` with usage text on standard error and no JSON document.

Workspace clean, exit `0`, text:

```text
baseline (baseline): 0 errors, 0 warnings
tuned (tuned): 0 errors, 0 warnings
claim claim-baseline: supported
claim claim-tuned: supported
claim tuned-higher: supported
OK: exit 0
```

Workspace clean, exit `0`, JSON has `format: "rungraph-validate"`, `version:
"0.1"`, `check_policy`, `baseline`, `members`, `claims`, `impact` and
`exit_code`. Each member has `id`, `path`, `schema_version`, `load_error`,
`counts` and `findings`. Each claim has `id`, `member`, `text`, `labels` and
`label`; member evidence claims carry their member id in `member`, while
workspace claims carry `null`. Claim ids are scoped per member (and separately
for workspace claims), so different members may use the same evidence id. The
`impact` list names a member, subject, node, code and affected claim IDs.

Workspace with a present but corrupt member manifest, exit `1`. The text
output prints the member line, an `ERROR Could not read manifest as UTF-8
JSON: ...` line, affected claim labels including `at-risk` and `FAIL: exit 1`.
The JSON document keeps `exit_code: 1`, sets the member `load_error` string,
keeps the member `counts` at zero with an empty `findings` list, and marks
dependent claims with labels such as `at-risk`, `uncited` and `unresolved`.
This is a findings result, not a could-not-check result.

Workspace load failure, exit `2`. A missing or invalid `rungraph.json` or a
missing member manifest prints a `rungraph-error` JSON document on standard
output with `format: "rungraph-error"`, `command: "validate"`, an `error`
object containing `code` and `message`, and `exit_code: 2`. Workspace argparse
usage errors print usage text on standard error and exit `2` without a
`rungraph-error` envelope.

Two limits matter for Q09. First, `validate --json` findings carry a
`subject` entity ID and sometimes a `path`, but no run ID field. Run IDs are
therefore not inferred from free-text messages or by reading the manifest
again; the summary shows claim, result and artifact IDs where the CLI reports
them, plus workspace member and claim IDs, and does not invent run IDs.
Second, experiment finding paths are relative to the experiment folder, and
workspace member finding paths are relative to the member folder. A safe
workspace-relative link must combine the validated target path, the member
path and the finding path before checking containment and existence.

### 2.3 Governing Q05 and Q09 output rules

`docs/ci-verification-workflow-rfc.md` section 7.3 and the Q09 test plan set
these rules, which this amendment preserves and extends:

- Keep output bounded and deterministic. The Q09 summary must never print the
  entire environment, credentials, secrets or absolute local or runner
  workspace paths. Existing CLI job logs may contain the absolute manifest
  path from the CLI contract; Q09 must not copy it into the summary.
- Sanitize untrusted claim IDs, result IDs, paths and messages before any
  Markdown or HTML rendering: strip or escape control characters and ANSI,
  neutralize workflow-command lines, escape Markdown and HTML, render `@` as a
  visible escape and escape the dot after case-insensitive `www` (including a
  truncated suffix) to block GFM email, `mailto:`, `xmpp:` and `www.`
  autolinks, refuse untrusted `javascript:`, `http:`, `mailto:`, `xmpp:` and
  `www.` link targets, and make relative paths safe links only inside the
  known workspace layout.
- Never turn partial, cancelled, unverified or failed output into a success
  summary. Show the original CLI exit code, distinguish findings `1` from
  error `2`, and cap rows and bytes.
- Broken pipe or a closed reader must not turn a failed verification green or
  crash with an unqualified success. Tests must pin the behaviour.
- Q07 keeps the three fixed outputs and creates no step summaries. Q09 may add
  a bounded, sanitized summary only after this design amendment.
- A green run is labelled as validation passing under the selected checks for
  that workflow run. It never claims scientific validity, provenance
  completeness, reproducibility or workspace provenance coverage.

### 2.4 Public text and documentation constraints

The repository's public text checker `scripts/check_public_text.py` flags em
dashes, HTML comments and co-author trailers. Public documentation must also
avoid AI or tool attribution in commits, trailers and public text. The docs
contract tests check relative links and anchors in public Markdown, check
declared-base code citations and compare the qualification counts page with
the collected test tree. This RFC is documentation only and does not change
the test count; a later Q09 implementation that adds tests must refresh the
counts page with `python scripts/refresh_counts.py` and record the run in the
usual way. The new and modified documentation must pass the public text
checker and the docs contract tests.

### 2.5 Why raw CLI output is hard to act on

An ML researcher opening a red check currently sees raw CLI text or dense JSON
mixed with installation logs and metadata. The raw text contains absolute
manifest paths, repeated claim identifiers, long hints, JSON Pointer locators
and finding messages, but no direct rendered link to the changed file, no
compact separation of findings from could-not-check errors and no statement
that changed evidence is not necessarily a false scientific claim. Exit
status `1` and exit status `2` are both red, yet they mean different things:
findings mean evidence disagrees with the manifest, while error `2` means the
check could not complete. The summary adds a stable, bounded, rendered view
of the affected IDs, relative file links, original CLI exit, Action status,
non-gating assurance state and the scientific-validity disclaimer. It does
not replace the raw CLI log, which remains available in the job log for full
messages, hints and assurance categories.

## 3. Summary contract

### 3.1 Output surfaces, ordering and emission conditions

The canonical summary is a UTF-8 Markdown document with LF line endings,
ending with one LF, at most 32768 bytes. The same canonical bytes are emitted
to both surfaces:

1. Standard output, inside a fresh per-summary stop-commands frame. The
   launcher generates a new 32-byte random hex token with
   `secrets.token_hex(32)`, writes `::stop-commands::<token>`, the canonical
   summary bytes, then `::<token>::`, and never echoes, exports or passes the
   token anywhere else. The summary bytes themselves are sanitized so no line
   can start with `::`; the frame is defence in depth for logs.
2. The runner file named by `GITHUB_STEP_SUMMARY`, when that environment
   variable is set and non-empty and the path passes the checks in section
   3.2. The summary is appended, not overwritten, with LF line endings.

Order in the launcher is fixed:

1. Check runtime, inputs, workspace paths and the `GITHUB_OUTPUT` path at
   startup. If `GITHUB_OUTPUT` is missing, relative, inside the workspace or
   otherwise unsafe, log the fixed sanitized error
   `GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2.`,
   emit the fixed canonical error summary to standard output inside its
   stop-commands frame when stdout is writable, skip the step summary because
   runner path containment has not been checked yet, and exit `2` without
   validation or install.
2. Log the existing fixed metadata lines and run the validation and assurance
   children inside their stop-commands frames. Validation child stdout and
   stderr are piped separately and drained concurrently through a tee so a
   full stderr pipe cannot block the child; stdout is captured up to 2097152
   bytes. A failed tee write maps the outcome to error `2` and draining
   continues to child exit. For an experiment, if validation exits `0`, the
   assurance diagnostic runs before the captured JSON is verified, so a
   partial-output case honestly records that assurance completed. Workspace
   scope skips assurance.
3. Validate the structured validation result and compute the candidate Action
   outcome. If a clean validation result cannot be verified as complete and
   consistent, or the captured JSON exceeds the 2097152-byte limit, the
   candidate outcome becomes error `2` before any summary is written. The
   capture-limit reason is fixed and distinct from malformed JSON. The
   original CLI exit code remains recorded in metadata.
4. Build the canonical summary for the candidate outcome.
5. If `GITHUB_STEP_SUMMARY` is set, validate its path and size reserve and
   append the candidate summary. If that write is refused or fails, set the
   outcome to error `2`, log a fixed sanitized error on standard error, skip
   the step summary write (attempting the fixed correction line only if bytes
   might already have been written), and rebuild the summary for the error
   outcome so the stdout summary does not claim success.
6. Emit the canonical summary to standard output inside its fresh
   per-summary stop-commands frame. If this write fails, set the outcome to
   error `2`, log a fixed sanitized error, suppress and redirect standard
   output safely, and if a non-error step summary was already written attempt
   to append the fixed correction line from section 3.5. A failed correction
   append is logged, still exits `2`, and leaves the error output fields
   authoritative.
7. Emit the existing final metadata line. If that write fails, apply the same
   error outcome, safe stdout suppression and best-effort step summary
   correction, and write error values rather than clean values in the output
   step.
8. Write the existing three fields to `GITHUB_OUTPUT` for the final outcome in
   one buffered append payload containing `exit-code=<...>`,
   `flagmark-version=<...>` and `status=<...>`, each with its trailing LF.
   Record the pre-write file size, verify the write returned the full byte
   count and the file grew by the payload byte length, and attempt to truncate
   the file back to the pre-write size before returning failure on any short
   return, exception or size mismatch. This is the final write. If the write
   fails, returns short, leaves a partial payload or fails the size check, set
   the outcome to error `2`, log the fixed sanitized error
   `Could not write GITHUB_OUTPUT; exit code 2.`, attempt to emit the fixed
   framed correction line on standard output when stdout is writable, attempt
   to append the same correction line to any step summary already written, and
   attempt one best-effort append of the `exit-code=2` and `status=error`
   override lines on a fresh line boundary. If the file is non-empty and does
   not end with LF, or its tail cannot be read safely, the override append
   starts with one LF. The override append records its own pre-write size,
   checks the returned count and file growth, and attempts to truncate back to
   that size on a short return or exception. If the override append also fails,
   log the fixed sanitized error `Could not append GITHUB_OUTPUT error
   overrides; exit code 2.` and still return `2`. If a correction write also
   fails, log a fixed sanitized error and still return `2`. Rollback truncation
   is attempted before any override. When it succeeds, a failed output write
   plus a failed override leaves no clean status pair or `status=clean` line
   from the Action, including when the short write omitted only the final LF.
   If the rollback truncate itself fails, the failed payload bytes remain in
   the file: a successful override append then puts `exit-code=2` and
   `status=error` after the retained raw clean lines so last-value-wins outputs
   are error, and a failed override append leaves those clean lines in the
   file while exit `2` remains authoritative. No clean output is committed on a
   failed or partial write when rollback succeeds; exit `2` and any error
   overrides are authoritative in all cases.
9. Return the final Action exit code. A clean summary is final and uncorrected,
   and clean output values are reported, only when the Action exits `0` and
   every `GITHUB_OUTPUT`, step-summary and stdout write succeeded. If a
   correction stdout or step-summary write also fails, the already-written
   clean summary may remain uncorrected, while exit `2` and the error output
   fields remain authoritative.

The summary is emitted for these terminal outcomes:

| Outcome | Validation CLI exit | Action status and exit | Summary behaviour |
| --- | --- | --- | --- |
| Clean experiment or workspace | `0` | `clean`, `0` | Clean summary with no findings, or warnings shown with the strict-disabled explanation when `strict` is `false` |
| Findings or strict warnings | `1` | `findings`, `1` | Findings summary with affected IDs, paths and claims; explanation that changed evidence is not necessarily a false scientific claim |
| Missing manifest or workspace load refusal | `2` | `error`, `2` | Error summary with the finding or `rungraph-error` failure, never a success claim |
| Corrupt or unreadable present workspace member manifest | `1` | `findings`, `1` | Members table with sanitized load error and affected claims; still findings, not could-not-check |
| Assurance diagnostic nonzero exit after clean validation | `0` | `error`, `2` | Error summary with validation CLI exit `0`, assurance failure reason and no success claim |
| Input, platform, install, version or entry-point failure | not run | `error`, `2` | Error summary with fixed failure reason and `not run`; no clean claim |
| Startup invalid or unsafe `GITHUB_OUTPUT` path | not run | `error`, `2` | Fixed error summary on stdout inside its stop-commands frame when writable; step summary skipped because path containment is not yet checked; no validation, no install and no clean claim |
| Step summary path set but unsafe, unwritable or over the ceiling | unchanged | `error`, `2` | Step summary skipped, fixed sanitized error logged, stdout carries the rebuilt error summary and outputs record error `2` |
| Malformed, truncated, missing or inconsistent validation JSON | any | `error`, `2` | Error summary naming the original CLI exit and fixed parse, capture-limit or consistency reason; no findings claim and no success claim. A CLI exit `1` becomes Action error `2` when JSON exceeds 2097152 bytes or fails consistency. |
| Cancellation, timeout, killed launcher or killed child | non-zero or cancelled | error `2` if the launcher regains control; otherwise cancelled or failed job | Never green. No summary is guaranteed after an external kill; if the launcher handles the unexpected child return or signal it emits an error summary. A partially written summary never changes the job result to green. |
| Broken pipe or closed stdout reader | unchanged | `error`, `2` | Outcome becomes error `2`, `GITHUB_OUTPUT` records `exit-code=2` and `status=error`, any written step summary is corrected with the fixed correction line on a best-effort basis, and stdout is redirected to the null device so Python shutdown does not override the exit code. If the correction write also fails, exit `2` and the error output fields remain authoritative and the summary may remain uncorrected. |
| `GITHUB_OUTPUT` write failure after summaries were written | unchanged | `error`, `2` | Fixed framed correction line attempted on stdout when writable, fixed correction line appended to any previously written step summary on a best-effort basis, rollback truncation to the pre-write size attempted, best-effort `exit-code=2` and `status=error` override append on a fresh line boundary, fixed sanitized error logged, exit `2`. When rollback succeeds no clean output is committed; if the rollback truncate fails the failed payload bytes remain, with a successful override leaving last-value-wins error outputs and raw clean lines retained, or a failed override leaving clean lines with exit `2` authoritative. If a correction write also fails, exit `2` and error outputs remain authoritative and an already-written clean summary may remain uncorrected. |
| Partial `GITHUB_OUTPUT` write after summaries were written | unchanged | `error`, `2` | The single three-field buffered payload is detected as partial by a short return or file-size check; the launcher attempts rollback truncation to the pre-write size, maps to error `2`, attempts stdout and step-summary correction, attempts `exit-code=2` and `status=error` overrides on a fresh line boundary, logs the fixed sanitized errors, and exits `2`. A short write that omitted only the final LF is removed when rollback truncation succeeds, and a partial or failed override attempts the same rollback. When rollback succeeds no clean output is committed; if ftruncate fails the failed payload bytes remain, with a successful override leaving last-value-wins error outputs and raw clean lines retained, or a failed override leaving clean lines with exit `2` authoritative. If a correction write also fails, exit `2` and error outputs remain authoritative and the clean summary may remain uncorrected. |

The Action still writes only the existing `exit-code`, `status` and
`flagmark-version` outputs. The summary is not a new Action output, not a
check annotation, not a PR comment and not an artifact.

### 3.2 `GITHUB_STEP_SUMMARY` path, size and failure rules

If `GITHUB_STEP_SUMMARY` is unset or empty, the step summary is skipped and
the stdout summary is still emitted. This keeps local harness runs and
non-GitHub invocations working without a runner file.

If `GITHUB_STEP_SUMMARY` is set, the launcher must verify all of these before
writing:

- The value is an absolute path with no NUL or ASCII control characters.
- The parent directory exists. The real path of the parent and the target are
  both outside `GITHUB_WORKSPACE`, using the same containment helper as
  `GITHUB_OUTPUT` and `RUNNER_TEMP`.
- The target is not a symbolic link. If it exists it is a regular file.
- Existing file size plus the canonical summary byte length plus a 256-byte
  correction reserve is at most 1048576 bytes, the per-step summary ceiling
  used by this design. The summary itself is already capped at 32768 bytes.
  The 256-byte reserve keeps room for the fixed 112-byte correction line
  (including its trailing LF) so a later summary or output failure can still
  append the correction even when the summary ends near the ceiling. Tests
  pin the boundary: a file within the reserve passes and one byte over fails
  closed.
- The file is opened in append mode with UTF-8 encoding and LF newlines. On
  POSIX the open uses `O_APPEND`, `O_CREAT`, `O_WRONLY` and `O_NOFOLLOW` where
  available; on Windows the launcher checks `lstat` and regular-file state
  before opening because Python does not expose `O_NOFOLLOW` there. Any race
  or open error fails closed.

If `GITHUB_STEP_SUMMARY` is set but any check fails, or the append fails, the
launcher refuses to write the file, logs a fixed sanitized error such as
`Could not write the Action step summary; exit code 2.` on standard error,
maps the outcome to error `2` and status `error`, skips the step summary,
rebuilds the stdout error summary and writes error values to `GITHUB_OUTPUT`.
If bytes might already have been appended before the failure, it attempts to
append the fixed correction line; a failed correction append is logged, still
exits `2`, and leaves error output fields authoritative even if the summary
bytes remain uncorrected. This is the accepted fail-closed policy for a
set-but-unsafe or unwritable `GITHUB_STEP_SUMMARY`: the Action does not degrade
to a warning while keeping a clean validation result. It never writes inside the workspace
to recover and never silently drops a requested runner summary while reporting
clean. The runner file is a runner-provided file outside the checkout; it
requires no GitHub token permission, no secret and no new workflow
permission. The Action still makes no repository writes, no PR comments, no
annotations, no uploads and no API calls.

If the runner path variables are invalid before a workspace root is
available, for example an unsupported platform failure before runner path
validation, or a startup invalid or unsafe `GITHUB_OUTPUT` path, the step
summary is skipped with the same fixed error log and the stdout error summary
is still emitted when stdout is writable. The Action never writes to a path
whose containment could not be checked.

### 3.3 Exact Markdown template and ordering

The canonical summary has this fixed order: metadata lines, `## Result`,
optional `## Failure`, optional `## Workspace members`, optional
`## Findings`, optional `## Affected claims`, and the optional truncation
marker line. `## Workspace members` appears only for parsed workspace
results. `## Findings` and `## Affected claims` appear only for parsed
experiment or workspace validation results; they are omitted for usage
errors, `rungraph-error` envelopes, malformed or partial JSON, startup
failures and other validation-not-run outcomes. There are no blank lines
inside a table, no trailing spaces, no tabs and no CR characters. Every
untrusted value passes through the sanitizer in section 3.4 before it appears
in a template slot.

Metadata lines are fixed, one per line, in this order:

```text
# FlagMark verification summary

- Action status: <clean|findings|error> (exit code <0|1|2>)
- Validation CLI exit code: <0|1|2|unknown|not run>
- Scope: <experiment|workspace|not validated>
- Path: <sanitized relative input path|not validated>
- Strict: <true|false|not validated>
- FlagMark version: <sanitized installed version|not installed>
- Assurance diagnostic: <completed (non-gating)|skipped (workspace scope)|failed|not run>
```

The metadata values are fixed enums or validated inputs. `Path` is the
validated relative input path, never the resolved absolute target. If input
validation fails before returning validated inputs, `Scope`, `Path` and
`Strict` are `not validated` and the version is `not installed`. If install
fails after validated inputs, scope, path and strict are shown and the version
is `not installed`.

The `## Result` paragraph is fixed by outcome:

- Clean with strict true: `Validation exited 0 under the selected checks in
  this run. Recorded evidence is consistent with the manifest; this is not a
  claim of scientific validity. Scientific validity: not evaluated.`
- Clean with strict false: `Validation exited 0 with strict disabled. Warnings
  shown below did not fail this run; this is not a claim of scientific
  validity. Scientific validity: not evaluated.`
- Findings exit `1`: `Validation exited 1 with evidence findings or strict
  warnings. Changed evidence is not necessarily a false scientific claim: the
  manifest no longer matches the checked bytes or values. Review the findings
  and either restore the recorded evidence or intentionally update and review
  the manifest with the normal authoring tools. Scientific validity: not
  evaluated.`
- Validation exit `2`: `Validation could not check the evidence (exit 2). This
  is a could-not-check result, not a clean result. Scientific validity: not
  evaluated.`
- Assurance failure after clean validation: `Validation exited 0, but the
  non-gating assurance diagnostic failed. The Action reports error (exit 2)
  and does not claim success. Scientific validity: not evaluated.`
- Inconsistent or incomplete structured output: `Validation exited <N>, but
  the Action could not verify a complete and consistent result. The Action
  reports error (exit 2) and does not claim success. Scientific validity: not
  evaluated.`
- Validation not run: `The Action could not run validation (error exit 2). No
  clean result is claimed. Scientific validity: not evaluated.`
- Other Action error: `The Action reports error (exit 2) and does not claim
  success. Scientific validity: not evaluated.`

The optional `## Failure` section contains either the sanitized
`rungraph-error` code and message, or a fixed sanitized launcher failure
reason, or the fixed parse or consistency reason. It is omitted when there is
no failure text. Fixed launcher messages are already ASCII and free of
untrusted input; they still pass through the sanitizer.

For parsed workspace results, `## Workspace members` is a table with header
`| Member | Path | Errors | Warnings | Load error |` and separator
`| --- | --- | --- | --- | --- |`. Members keep the JSON order. `Path` uses
the relative path renderer. A null load error renders as `none`; a present
load error is sanitized and bounded. If there are no members the section says
`No members.`

For parsed experiment and workspace results, `## Findings` is either
`No findings.` or a table. Experiment columns are
`| Severity | Code | Subject | Path | Message | Hint |`. Workspace columns add
`Member` first:
`| Member | Severity | Code | Subject | Path | Message | Hint |`. Workspace
findings normally omit `hint` in the current JSON shape and render `none` for
that cell. Findings keep CLI JSON order, and workspace findings keep member
order then finding order. `Severity` is one of `error`, `warning` or `info`; `Code` is the
sanitized finding code; `Subject` is the sanitized CLI subject ID or `none`;
`Path` is the relative path renderer; `Message` and `Hint` are sanitized,
redacted and bounded, with `none` for a null hint. `Subject` carries the
claim, result or artifact ID reported by the CLI for that finding code. The
summary does not classify or rewrite IDs and does not invent run IDs that the
CLI JSON does not carry.

`## Affected claims` lists `None.` when empty. For experiment scope it lists
unique `claim-at-risk` finding subjects in finding order as
`- <claim-id>: at-risk`. For workspace scope it lists each non-supported
claim in JSON order as
`- <claim-id> (<workspace|member <member-id>>): <labels joined by comma and space>`.
Supported claims are omitted. Claim text is not rewritten or adjudicated; it
appears only where the CLI already puts it in a finding hint, sanitized and
bounded.

The omission marker, when any row or byte limit omits content, is one line:

```text
_Summary truncated: omitted <N> finding(s), <M> workspace member(s), <K> affected claim(s); see the job log for the complete output._
```

Only non-zero counts are included, in the fixed order findings, workspace
members, affected claims. If the fixed header alone ever exceeded the byte
cap, the defensive fallback is the title, the Action status line, a blank line
and `_Summary truncated to fit the size limit; see the job log for the complete output._`.

### 3.4 Sanitization, escaping and redaction

Every string from validation JSON, `rungraph-error`, workspace members, claim
labels, finding messages, hints, input metadata, version text and failure
reasons is untrusted PR data. The summary uses one deterministic text
sanitizer:

1. Normalize the string with Unicode NFC. Truncate raw code points to the
   field limit before escaping, recording whether truncation happened.
2. For each character:
   - If `isprintable()` is false, render it as a visible ASCII escape:
     `\xNN` for code points up to 0xFF, `\uNNNN` up to 0xFFFF and `\UNNNNNNNN`
     above that. This covers ASCII controls, NUL, ANSI ESC, CR, LF, tab, C1
     controls, Unicode line and paragraph separators, bidirectional controls,
     zero-width format characters and lone surrogates. No actual newline,
     carriage return, tab, ANSI sequence or invisible format character can
     reach the summary.
   - Replace `&` with `&amp;`, `<` with `&lt;` and `>` with `&gt;`, so raw HTML
     cannot form.
   - Prefix `\`, `|`, `[`, `]`, backtick, `*`, `_`, `~`, `:`, `#` and `!`
     with a backslash. This escapes Markdown emphasis, code, links, images,
     headings, table separators and workflow-command syntax.
   - Replace `@` with the visible four-character ASCII escape `\x40` (the
     literal backslash, `x`, `4`, `0`; a Markdown source that displays the
     sequence outside a code span writes \\x40 so the backslash survives).
     The inserted backslash is not escaped again. Removing `@` prevents GFM
     email autolinks, including `user\@example.com`, `user\@example\.com` and
     `user&#64;example.com`, which cmark-gfm otherwise renders as `mailto:`
     links even when `@` is backslash-escaped or HTML-entity encoded, and it
     prevents mention syntax.
   - Colon escaping blocks workflow-command `::` sequences and the direct
     `http://`, `https://` and `javascript:` autolinks tested in cmark-gfm,
     but it is not a general scheme guard: cmark-gfm still forms `mailto:` and
     `xmpp:` autolinks from scheme text with an escaped colon when an `@` is
     present. Removing `@` blocks those email, `mailto:` and `xmpp:` forms in
     the probe. Colon escaping alone also does not block GFM `www.` autolinks,
     which need no colon.
   - In addition, when the character is `.` and the three raw normalized
     characters immediately before it are `www` in any letter case, render
     `\.` instead of `.`. This prevents `www.example.com` and
     `WWW.EXAMPLE.COM` from becoming autolinks while leaving ordinary
     sentence periods readable. Apply the same dot rule to the first dot of
     the appended truncation suffix when the truncated raw text ends with
     `www` in any letter case, so a field truncated immediately after `www`
     renders `www\...`, not `www...`; cmark-gfm autolinks `www...` to
     `http://www` and renders `www\...` as plain text. A cmark-gfm probe
     confirmed that `www.example.com` and `www...` autolink, while
     `www\.example.com`, `WWW\.example.com`, `www\...` and
     `http\://example.invalid/path` render as plain text, and that email,
     `mailto:` and `xmpp:` inputs with `@` replaced by `\x40` render plain.
   - Keep printable Unicode letters, digits, spaces and ordinary punctuation.
3. Append `...` when the raw field was truncated, except that when the
   truncated raw text ends with `www` in any letter case, append `\.` as the
   first suffix dot followed by `..`, so the rendered suffix is `\...` and the
   field ends `www\...`.

Field limits are: subject and claim ID 120 characters, path 240, message 300,
hint 300, code 80, member ID 120, labels 80 each. These limits apply before
escaping; the total byte cap in section 3.5 bounds escaping expansion.

Path rendering is separate from text sanitization:

- For an experiment, the base is the validated target directory relative to
  the workspace (the parent directory when the target is a manifest file). For
  a workspace member, the base is the member path relative to the workspace
  and the member finding path is appended after it.
- An absolute finding path is converted to a workspace-relative path only when
  its resolved path is inside the workspace. An absolute path outside the
  workspace becomes `<redacted-path>`. Relative paths with `..`, `.`, empty
  segments, backslashes, drive or UNC spelling, colons, NUL or non-printable
  characters are refused as links; a safe printable relative path is shown as
  sanitized plain text, otherwise `<redacted-path>`.
- A link `[label](target)` is emitted only when the combined relative path
  passes the checks above, its real path resolves inside the workspace and the
  path exists. The label is the sanitized workspace-relative path. The target
  is the same relative path percent-encoded per segment with only `-._~`
  unescaped and `/` separators preserved. This excludes schemes, queries,
  fragments, spaces, parentheses and absolute spellings. Missing paths and
  refused paths render as sanitized plain text with no link. No link is ever
  built from a claim source field or from an invented source path.
- Limitation and hosted check: GitHub rendered run pages may resolve a
  relative Markdown href against the run page URL rather than the repository
  tree, so a relative link that works in local Markdown preview may 404 on a
  hosted run. Q09 must be checked on a hosted run before claiming relative
  links work on the run page. If that check shows broken relative links, the
  documented fallback is to render the sanitized relative path as plain text
  with no link; no absolute, repository-relative `blob` or guessed remote URL
  is substituted. Trusted `blob/<commit-sha>` links need a separate amendment
  that defines the trusted commit source and are not synthesized by Q09.

Absolute local and runner paths in free text are redacted before text
escaping:

- Replace the raw and real `GITHUB_WORKSPACE` path with `<workspace>` and the
  `RUNNER_TEMP`, work root, install directory and run directory paths with
  `<runner-temp>`, longest match first, including backslash spellings where
  relevant.
- Replace any absolute finding path value outside the workspace with
  `<redacted-path>` in messages and hints.
- Replace path-like tokens that start with named local or system prefixes such
  as `/home/`, `/Users/`, `/tmp/`, `/var/`, `/private/`, `/opt/`, `/mnt/`,
  `/workspace/`, `/github/`, `/runner/`, `/builds/`, `/root/`, `/etc/`,
  `/usr/`, `/srv/` or `/data/`, Windows drive or UNC spellings, with
  `<absolute-path>`. Do not redact arbitrary slash-rooted POSIX tokens merely
  because they have three or more components: JSON Pointer locators such as
  `/eval/accuracy` and `/metrics/test/accuracy` remain readable and useful for
  locating the source data unless they start with one of the named local or
  system prefixes or resolve under `GITHUB_WORKSPACE` or the runner temporary
  roots. The finding `path` field is always handled structurally and never
  printed as an absolute path.
- Existing CLI job logs may still show the absolute manifest path from the CLI
  contract. The summary does not copy that log text; it parses JSON and
  redacts any path embedded in JSON messages or hints.

The summary never prints an environment dump, credentials, tokens, secrets,
`GITHUB_ENV`, `GITHUB_OUTPUT`, `GITHUB_PATH`, `GITHUB_STEP_SUMMARY`, `HOME`,
`RUNNER_TEMP`, `GITHUB_WORKSPACE`, work root, install directory or run
directory paths. It reads no secret environment variables and needs no GitHub
token. It makes no network call, sends no telemetry, creates no PR comment or
check annotation, uploads no artifact and writes no repository file. It does
not rewrite claims, adjudicate science, change `validate` output or add or
rename JSON format codes or fields. Assurance output text is not parsed or
copied into the summary; only a fixed assurance status line is shown.

### 3.5 Bounds, truncation, parsing checks and failure discipline

Row and size constants:

| Limit | Value |
| --- | --- |
| Finding rows | 50 |
| Workspace member rows | 25 |
| Affected claim rows | 25 |
| Summary bytes | 32768 UTF-8 bytes |
| Step summary file append ceiling | 1048576 bytes total including the 256-byte correction reserve |
| Step summary correction reserve | 256 bytes |
| Validation JSON capture buffer | 2097152 bytes of stdout; full output still streams to the job log |

The launcher pipes the validation child's stdout and stderr separately and
tees both concurrently to the job log inside the stop-commands frame while
keeping at most the first 2097152 bytes of stdout for JSON parsing.
Concurrent drain loops read both pipes independently so neither a full stderr
pipe nor a full stdout pipe can deadlock the child. If the stdout buffer
exceeds the cap, both pipes are still drained to child exit and the log still
receives the stream; the parser marks the capture limit with the fixed reason
`Validation JSON exceeded the 2097152 byte capture limit.` That reason is
distinct from malformed JSON (`Validation output was not complete JSON.`) and
from shape or consistency failure (`Validation JSON was missing required
fields, inconsistent, or had an unexpected format.`). If a tee write to the
launcher output fails, the output failure maps the Action outcome to error
`2`; the tee stops writing safely but keeps draining both child pipes and
waiting for the child so a closed consumer cannot hang the Action. Because
separate pipes are drained concurrently rather than merged by the child,
stdout and stderr relative interleaving in the job log changes from today's
merged stream; this is an accepted log compatibility change. A capture-limit,
truncated, malformed, missing or inconsistent JSON result maps the Action to
error `2` with a fixed reason, regardless of the CLI return code; the summary
shows the original CLI exit code and never claims clean. A CLI exit `1` whose
JSON exceeds 2097152 bytes or fails consistency deliberately becomes Action
exit `2`.

Structured validation rules are strict. For experiment scope the JSON must be
an object with string `manifest`, boolean `ok` equal to `exit_code == 0`,
`exit_code` equal to the child return code in `0`, `1` or `2`, `counts` with
non-negative integer `error`, `warning` and `info` equal to the finding
severity counts, and a `findings` list whose entries have non-empty string
`code`, severity in `error`, `warning` or `info`, string `message`, and
string or null `subject`, `path` and `hint`. In addition:

- experiment exit `0` requires `counts.error == 0`, and when `strict` is
  true it also requires `counts.warning == 0`;
- experiment exit `1` requires `counts.error > 0` or (`strict` is true and
  `counts.warning > 0`);
- experiment exit `2` keeps `ok` false and counts consistent with findings.

For workspace scope the JSON must be either `rungraph-validate` or
`rungraph-error`.

- `rungraph-validate` requires `version` equal to `0.1`, `exit_code` equal to
  the child return code in `0` or `1`, and lists `members`, `claims` and
  `impact`.
- Each member requires a unique non-empty string `id`, string `path`, string
  or null `schema_version`, non-empty string or null `load_error`, `counts`
  containing exactly non-negative integers `error` and `warning` matching the
  member `error` and `warning` finding counts, and `findings` entries with
  non-empty string `code`, severity in `error`, `warning` or `info`, string
  `message`, string or null `subject` and `path`, and optional string or null
  `hint`. Member counts cover only `error` and `warning`; an `info` finding is
  permitted without a member count. A member with non-null `load_error` has
  zero error and warning counts and no error or warning findings.
- Workspace exit `0` requires no member `load_error`, total error count `0`
  and, when `strict` is true, total warning count `0`. Workspace exit `1`
  requires at least one of: a member error count, a member `load_error`, a
  strict warning count, or a claim with a non-supported label. This explicitly
  allows workspace exit `1` with zero findings when a member `load_error` or
  unsupported claim is present, and rejects exit `1` with zero counts, no
  load error and only supported claims.
- Each claim requires a non-empty string `id`, a non-empty string `member`
  naming a member id or null for a workspace claim, string `text`, a `labels`
  list of unique non-empty strings drawn from `unresolved`,
  `contradiction-recorded`, `at-risk`, `supported` and `uncited`, and string
  `label` equal to the highest-precedence label present in that order, or
  `uncited` when `labels` is empty. Claim identity is the pair
  `(member, id)`: the same `id` may appear once per member and once as a
  workspace claim, while a repeated id within the same member scope or a
  repeated workspace claim id is rejected.
- Each impact item requires string `member` naming a member id, non-empty
  string `subject`, `node` and `code`, and a `claims` list of strings naming
  existing claim ids. Because impact entries carry only claim ids, the same id
  may occur up to once per claim entry with that id (for example twice when
  two scoped claims share the id and both affect the node); repeating an id
  more times than the number of claim entries with that id is rejected.
- `rungraph-error` requires `exit_code: 2`, an `error` object with non-empty
  string `code` and string `message`, and the matching child return code `2`.

Any other shape is a parse failure.

Row limits are applied in deterministic order. If the summary exceeds 32768
bytes after row caps, the builder drops one trailing finding row at a time
until it fits, then trailing affected claim rows, then trailing workspace
member rows, updating the omission marker after each drop. If the fixed
header alone still exceeded the cap, the defensive minimal summary in section
3.3 is returned. The omission marker is always the last non-empty line. Tests
must assert the byte count is at most 32768, the marker exact bytes and that
no partial UTF-8 sequence is produced.

Failure and broken-pipe discipline:

- A child validation return code outside `0`, `1` or `2`, a start failure, a
  signal termination or a killed child maps to Action error `2` and status
  `error`; no partial JSON from that child becomes a findings or clean
  summary.
- Cancellation or timeout is a runner failure or cancellation. The launcher
  must not catch it and return `0`, and no `if: always()` success step is
  added. If the launcher regains control after an unexpected child exit it
  emits the error summary; if the runner kills the launcher no summary is
  guaranteed.
- On stdout broken pipe or closed reader, the launcher catches the
  `OSError`/`BrokenPipeError`, sets the outcome to error `2` and status
  `error`, writes `exit-code=2` and `status=error` to `GITHUB_OUTPUT`, and
  redirects standard output to the null device with `os.dup2` plus a new
  `sys.stdout` before returning so interpreter shutdown does not print an
  ignored `BrokenPipeError` or change the exit code to `120`. If a step
  summary was already written for a non-error outcome, the launcher appends
  the exact correction line
  `_Correction: Action output failed while writing the summary or outputs; final Action status is error (exit 2)._`.
  If the correction append also fails, the process still exits `2`,
  `GITHUB_OUTPUT` error fields or error overrides remain authoritative, and
  the already-written summary bytes may remain uncorrected.
- Startup `GITHUB_OUTPUT` validation fails closed before validation or any
  step summary: a missing, relative, workspace-contained or otherwise unsafe
  path logs the fixed sanitized error
  `GITHUB_OUTPUT must be an absolute path outside GITHUB_WORKSPACE; exit code 2.`
  and emits the canonical error summary to stdout inside its stop-commands
  frame when stdout is writable. The step summary is skipped because runner
  path containment has not been checked. Nothing is validated or installed,
  `Scope`, `Path` and `Strict` are `not validated`, and the process exits `2`.
- After the startup path check succeeds, summaries are emitted before the
  final `GITHUB_OUTPUT` write. The three output lines are built into one
  buffered append payload and written once after recording the pre-write file
  size; a short return, exception or file size mismatch is a failed or partial
  write and the launcher attempts to truncate the file back to the pre-write
  size before continuing. On failure or partial write the outcome becomes
  error `2` and status `error`, the fixed sanitized error
  `Could not write GITHUB_OUTPUT; exit code 2.` is logged, the fixed framed
  correction line is attempted on stdout when writable, and the same
  correction line is attempted on any step summary already written. This is
  the same correction line used for broken pipe and summary write failures.
  The launcher then attempts one best-effort appended override block containing
  `exit-code=2` and `status=error`, preceded by one LF when the non-empty file
  does not end with LF or its tail cannot be read safely. The override append
  records its own pre-write size and attempts the same rollback truncation on
  a short return or exception. If the override append also fails, the fixed
  sanitized error `Could not append GITHUB_OUTPUT error overrides; exit code
  2.` is logged and the process still exits `2`. If the stdout or step-summary
  correction also fails, a fixed sanitized error is logged and the process
  still exits `2`. If the write fails after a clean or findings summary was
  emitted, the correction marks the final error status when the correction
  writes succeed; if a correction write also fails, the already-written clean
  summary may remain uncorrected, but exit `2` and the error output fields
  remain authoritative and no clean output is committed when rollback
  succeeds.
- A `GITHUB_STEP_SUMMARY` refusal or failure maps to error `2` as described in
  section 3.2, rebuilds the stdout error summary, and writes error output
  fields. A failure or partial write of final output fields after that still
  logs, attempts correction and error overrides, and exits `2`. A clean
  summary is final and uncorrected only when the Action exits `0` and every
  `GITHUB_OUTPUT`, step summary and stdout write succeeded. When rollback
  truncation succeeds, no output write failure leaves a clean Action exit or a
  clean `status` output or raw clean lines from the failed payload. If the
  rollback truncate itself fails, the failed payload bytes remain in the file:
  a successful override append leaves last-value-wins outputs as
  `exit-code=2` and `status=error` with the raw clean lines retained, while a
  failed override append leaves those clean lines in the file with process exit
  `2` authoritative. Where a correction write also fails, exit `2` and error
  output fields or overrides remain authoritative even if a clean summary
  remains visible.

## 4. Design-only prototype and golden summaries

A disposable prototype under the working directory, not tracked in the
repository, parsed actual `flagmark ... validate --strict --json` output from
disposable copies of `examples/generic-experiment` and
`examples/workspace-study`. The amended prototype includes the `@` visible
`\x40` escape, the case-insensitive `www.` dot escape and its application to a
truncation suffix, named-prefix redaction that preserves generic JSON Pointer
locators, the tightened experiment, workspace, member, claim and impact
consistency rules, the startup `GITHUB_OUTPUT` refusal case, the single
buffered three-field `GITHUB_OUTPUT` payload, partial-write error overrides and
double correction failure. The changed baseline metric copy changes
`runs/baseline/metrics.json` `accuracy` from `0.5` to `0.4`, so only
`claim-tuning-helps` is affected and `claim-tuned-perfect` stays supported.
The missing manifest copy removes `runevidence.json`; the corrupt workspace
copy replaces `tuned/runevidence.json` with invalid JSON; the invalid workspace
copy replaces `rungraph.json` with invalid JSON. A synthetic tricky fixture
injects Markdown, HTML, ANSI, control, newline, bidi, zero-width, email,
`mailto:` and `xmpp:` autolink attempts with raw, backslash-escaped and
HTML-entity encodings, `www.` spellings, a field truncated immediately after
`www`, a multi-component JSON Pointer locator, stable BMP Unicode, long ID and
long path strings, and a truncation fixture injects 60 long findings. The
prototype also simulated closed stdout, startup invalid `GITHUB_OUTPUT`, a
failed full `GITHUB_OUTPUT` write, partial `GITHUB_OUTPUT` writes with error
overrides, double correction failure, and step summary path checks. No
repository file was modified by the prototype. A cmark-gfm 2025.10.22 render
probe over the tricky golden confirmed that only the intended relative link
renders as a link, email, `mailto:`, `xmpp:`, `www.`/`www...`, `http` and
`javascript:` autolink forms do not render as links, and `\x40` and `www\...`
render as plain text.

Observed CLI and summary records, with commands expressed relative to the
disposable workspace:

| Case | Command | CLI exit | Golden bytes | Golden SHA-256 |
| --- | --- | --- | --- | --- |
| Clean experiment | `flagmark experiment validate --strict --json -- fixtures/clean-experiment` | `0` | `500` | `e2ae6204d7ebc4e3eae679030d8859e9690343fbd2fad957b8fd1daa132549de` |
| Changed baseline metric | `flagmark experiment validate --strict --json -- fixtures/changed-baseline-metric` | `1` | `1608` | `f5822829b57bfc16d36e62ba74fd86bfb601980928c420c06749c0aa3c923a36` |
| Missing manifest | `flagmark experiment validate --strict --json -- fixtures/missing-manifest` | `2` | `756` | `152fd9b893b5ecc241b4b2c671cd7c0cb746e329f3fed882b9e52998bbb1a8fc` |
| Corrupt workspace member | `flagmark workspace validate --strict --json -- fixtures/corrupt-member-workspace` | `1` | `1166` | `06913d309a730a987116a3a08c625dc1b0d421afd74c4e24fba81cb9ee5b3652` |
| Invalid workspace document | `flagmark workspace validate --strict --json -- fixtures/invalid-workspace` | `2` | `521` | `bdb8c9403df6f5c42ce166ff8ebd0a2390261bc62cf0d50f523dd13f5a697714` |
| Action usage error | not run | not run | `442` | `0a9d0eb476038352971d067777e11848aec9d9f5a1246b04adb2e272a84296e6` |
| Startup invalid `GITHUB_OUTPUT` path | not run | not run | `462` | `075b28968fb92f9493278399b176e20d7929902bf22c1f344a4d2ef37468fb8b` |
| Assurance failure after clean validate | validation `0`, assurance nonzero | `0` validation, Action `2` | `525` | `6f4e925e92d508fbcd764261bd4c38229708da9fc8b6c281b9fdc5db8133f7d7` |
| Partial validation JSON | truncated JSON after CLI `0` | `0` CLI, Action `2` | `495` | `b0057926cea1aa2278d718e9eeda2ce783aee23787c7d5914225d3a5ab8cf856` |
| Tricky strings | synthetic JSON from existing schema | `1` | `2773` | `ec053b4ee8221bd45ae35821c77dbe230d7ab31326347e530fcd2e65b7c37425` |
| Truncation, long fields | 60 long findings | `1` | `32373` | `169b0c756e499d230de9efcce051d8d557416da3c8896abe85244509c02e7eef` |
| Truncation, compact | 55 short findings | `1` | `11962` | `f23dc3f9ae3f9da6f826278db6b1670e45b3131dc9ecec96db1aefcf670bc61e` |
| Clean workspace | `flagmark workspace validate --strict --json -- fixtures/clean-workspace` | `0` | `800` | `247edb3760d34ec2c24136122413a73f6467142ddbb5e7fdaf22252aa11b3ecd` |

All golden summaries were checked to contain no `/tmp`, home, drive or UNC
absolute path from the disposable run. Golden tests use ASCII plus long-stable
BMP Unicode (`é` and `测试`) and visible escapes for controls and invisible
characters; they avoid emoji and newer Unicode code points whose width or
printability could vary with the Python Unicode database version. The command
stdout hashes for the six real fixture commands are recorded in the local
prototype evidence record; they are not part of the public contract.

### 4.1 Clean experiment golden summary

Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: clean (exit code 0)
- Validation CLI exit code: 0
- Scope: experiment
- Path: fixtures/clean-experiment
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: completed (non-gating)

## Result

Validation exited 0 under the selected checks in this run. Recorded evidence is consistent with the manifest; this is not a claim of scientific validity. Scientific validity: not evaluated.

## Findings

No findings.

## Affected claims

None.
```

### 4.2 Changed baseline metric golden summary

The summary identifies `baseline-metrics`, `baseline-accuracy` and only the
affected claim `claim-tuning-helps`, and links the relative changed file.
Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: findings (exit code 1)
- Validation CLI exit code: 1
- Scope: experiment
- Path: fixtures/changed-baseline-metric
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation exited 1 with evidence findings or strict warnings. Changed evidence is not necessarily a false scientific claim: the manifest no longer matches the checked bytes or values. Review the findings and either restore the recorded evidence or intentionally update and review the manifest with the normal authoring tools. Scientific validity: not evaluated.

## Findings

| Severity | Code | Subject | Path | Message | Hint |
| --- | --- | --- | --- | --- | --- |
| error | hash-mismatch | baseline-metrics | [fixtures/changed-baseline-metric/runs/baseline/metrics.json](fixtures/changed-baseline-metric/runs/baseline/metrics.json) | Artifact 'baseline-metrics' changed since it was recorded\: sha256 40939c89b9f7... recorded, 73f2eeea9f3c... on disk. | If the change is intended, accept it with \`runevidence rehash &lt;folder&gt; baseline-metrics\`; otherwise restore the original file. |
| error | result-value-mismatch | baseline-accuracy | none | Result 'baseline-accuracy' (test\_accuracy) records 0.5 but runs/baseline/metrics.json at /eval/accuracy contains 0.4 | none |
| error | claim-at-risk | claim-tuning-helps | none | Claim 'claim-tuning-helps' rests on evidence that is missing or changed\: baseline-accuracy, baseline-metrics | Claim\: 'Tuning improves accuracy over the baseline.' |

## Affected claims

- claim-tuning-helps: at-risk
```

### 4.3 Missing manifest golden summary

The CLI exit is `2`, the Action is error, the absolute finding path is
converted to a relative path for display and the absolute paths in message
and hint are replaced with `<workspace>`. Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: 2
- Scope: experiment
- Path: fixtures/missing-manifest
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation could not check the evidence (exit 2). This is a could-not-check result, not a clean result. Scientific validity: not evaluated.

## Findings

| Severity | Code | Subject | Path | Message | Hint |
| --- | --- | --- | --- | --- | --- |
| error | manifest-not-found | none | fixtures/missing-manifest/runevidence.json | No manifest at &lt;workspace&gt;/fixtures/missing-manifest/runevidence.json | Create one with\: runevidence init &lt;workspace&gt;/fixtures/missing-manifest |

## Affected claims

None.
```

### 4.4 Corrupt workspace member golden summary

The present corrupt member manifest remains findings exit `1`, not error `2`;
the member load error is sanitized and the affected claim labels are shown.
Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: findings (exit code 1)
- Validation CLI exit code: 1
- Scope: workspace
- Path: fixtures/corrupt-member-workspace
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation exited 1 with evidence findings or strict warnings. Changed evidence is not necessarily a false scientific claim: the manifest no longer matches the checked bytes or values. Review the findings and either restore the recorded evidence or intentionally update and review the manifest with the normal authoring tools. Scientific validity: not evaluated.

## Workspace members

| Member | Path | Errors | Warnings | Load error |
| --- | --- | --- | --- | --- |
| baseline | [fixtures/corrupt-member-workspace/baseline](fixtures/corrupt-member-workspace/baseline) | 0 | 0 | none |
| tuned | [fixtures/corrupt-member-workspace/tuned](fixtures/corrupt-member-workspace/tuned) | 0 | 0 | Could not read manifest as UTF-8 JSON\: Expecting property name enclosed in double quotes\: line 1 column 2 (char 1) |

## Findings

No findings.

## Affected claims

- tuned-higher (workspace): at-risk, uncited, unresolved
```

### 4.5 Invalid workspace error golden summary

The `rungraph-error` envelope produces an error summary with a sanitized
failure line. Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: 2
- Scope: workspace
- Path: fixtures/invalid-workspace
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation could not check the evidence (exit 2). This is a could-not-check result, not a clean result. Scientific validity: not evaluated.

## Failure

workspace: workspace document is not valid JSON\: Expecting property name enclosed in double quotes\: line 1 column 2 (char 1)
```

### 4.6 Action usage error golden summary

Input validation fails before install, so validation is `not run` and no clean
claim is made. Exact canonical bytes:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: not run
- Scope: not validated
- Path: not validated
- Strict: not validated
- FlagMark version: not installed
- Assurance diagnostic: not run

## Result

The Action could not run validation (error exit 2). No clean result is claimed. Scientific validity: not evaluated.

## Failure

scope must be exactly experiment or workspace; exit code 2.
```

### 4.7 Assurance failure and partial output golden summaries

Assurance failure after a clean validation shows validation CLI exit `0` and
Action error `2`:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: 0
- Scope: experiment
- Path: fixtures/clean-experiment
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: failed

## Result

Validation exited 0, but the non-gating assurance diagnostic failed. The Action reports error (exit 2) and does not claim success. Scientific validity: not evaluated.

## Failure

FlagMark assurance diagnostic failed; exit code 2.

## Findings

No findings.

## Affected claims

None.
```

Partial JSON after CLI exit `0` maps to Action error `2`, not a clean summary.
The experiment assurance diagnostic runs after validation returns `0` and
before the captured JSON is verified, so this golden honestly shows
`Assurance diagnostic: completed (non-gating)` even though JSON verification
then fails the Action:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: 0
- Scope: experiment
- Path: fixtures/clean-experiment
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: completed (non-gating)

## Result

Validation exited 0, but the Action could not verify a complete and consistent result. The Action reports error (exit 2) and does not claim success. Scientific validity: not evaluated.

## Failure

Validation output was not complete JSON.
```

### 4.8 Tricky string golden summary

The tricky summary injects HTML, Markdown link syntax, ANSI escapes, a newline,
workflow-command text, a mention, email and `mailto:`/`xmpp:` autolink attempts
with raw, backslash-escaped and HTML-entity spellings, bidi and zero-width
controls, a control byte, stable BMP Unicode, a long ID, a long path, `www.`
autolink spellings in two letter cases, a field truncated immediately after
`www`, a multi-component JSON Pointer locator, and absolute path tokens. The
rendered bytes preserve the normal Unicode text and link encoding while
neutralizing all syntax, replacing every `@` with the visible `\x40` escape,
escaping the dot after `www` as `\.` including the truncation suffix
(`www\...`), preserving `/metrics/test/accuracy` as a readable locator and
redacting named absolute paths:

```markdown
# FlagMark verification summary

- Action status: findings (exit code 1)
- Validation CLI exit code: 1
- Scope: experiment
- Path: fixtures/tricky
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation exited 1 with evidence findings or strict warnings. Changed evidence is not necessarily a false scientific claim: the manifest no longer matches the checked bytes or values. Review the findings and either restore the recorded evidence or intentionally update and review the manifest with the normal authoring tools. Scientific validity: not evaluated.

## Findings

| Severity | Code | Subject | Path | Message | Hint |
| --- | --- | --- | --- | --- | --- |
| error | hash-mismatch | artifact-&lt;img src=x onerror=alert(1)&gt;\|\x40user\:\`x\` | [fixtures/tricky/runs/é 测试/metrics.json](fixtures/tricky/runs/%C3%A9%20%E6%B5%8B%E8%AF%95/metrics.json) | Artifact 'bad\|id' changed\: &lt;script&gt;alert(1)&lt;/script&gt; \[link\](javascript\:alert(1)) \:\:error\:\: \x1b\[31mred\x1b\[0m line1\x0aline2 \x40user \`code\` \*em\* \_u\_ \~s\~ \#h www\.example.invalid/path WWW\.EXAMPLE.INVALID | Hint with \| pipe and \[brackets\] and http\://example.invalid/path and \\ backslash |
| error | result-value-mismatch | rrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrr... | fixtures/tricky/runs/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long... | Result records 1.0 but /eval/accuracy contains 0.75; /metrics/test/accuracy locator stays readable; absolute &lt;absolute-path&gt; and &lt;absolute-path&gt; and &lt;absolute-path&gt; | none |
| error | claim-at-risk | claim-\u202eid-\u200b-\x07 | none | Claim 'claim-\u202eid' rests on changed evidence | Claim\: 'é 测试 \| &lt;b&gt;x&lt;/b&gt; \[y\](https\://evil.invalid)' |
| error | result-value-mismatch | autolink-cases | none | Autolink probes\: user\x40example.invalid user\\\x40example.invalid user\\\x40example\\.invalid user&amp;\#64;example.invalid mailto\:user\x40example.invalid mailto\\\:user\x40example.invalid xmpp\:user\x40example.invalid xmpp\\\:user\x40example.invalid | none |
| error | result-value-mismatch | truncation-suffix-www | none | Truncation suffix aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaawww\... | none |

## Affected claims

- claim-\u202eid-\u200b-\x07: at-risk
```

### 4.9 Bounded output and truncation

The 60-finding long fixture produces a summary of `32373` bytes, below the
`32768` byte cap, with SHA-256
`169b0c756e499d230de9efcce051d8d557416da3c8896abe85244509c02e7eef`. The
exact final line and bytes are:

```text
_Summary truncated: omitted 22 finding(s); see the job log for the complete output._
```

The omitted count combines the 10 findings beyond the 50-row cap and the 12
additional trailing findings dropped to fit the byte cap. A test that plants
more findings, members and claims must assert the byte cap, the exact omission
marker and that no partial UTF-8 sequence is emitted.

The compact 55-finding fixture exercises the row cap alone and produces
`11962` bytes with SHA-256
`f23dc3f9ae3f9da6f826278db6b1670e45b3131dc9ecec96db1aefcf670bc61e`. Its
exact canonical bytes are:

```markdown
# FlagMark verification summary

- Action status: findings (exit code 1)
- Validation CLI exit code: 1
- Scope: experiment
- Path: fixtures/changed-baseline-metric
- Strict: true
- FlagMark version: 0.2.0a2
- Assurance diagnostic: not run

## Result

Validation exited 1 with evidence findings or strict warnings. Changed evidence is not necessarily a false scientific claim: the manifest no longer matches the checked bytes or values. Review the findings and either restore the recorded evidence or intentionally update and review the manifest with the normal authoring tools. Scientific validity: not evaluated.

## Findings

| Severity | Code | Subject | Path | Message | Hint |
| --- | --- | --- | --- | --- | --- |
| error | result-value-mismatch | result-0 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r0' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-1 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r1' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-2 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r2' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-3 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r3' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-4 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r4' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-5 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r5' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-6 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r6' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-7 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r7' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-8 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r8' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-9 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r9' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-10 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r10' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-11 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r11' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-12 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r12' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-13 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r13' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-14 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r14' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-15 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r15' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-16 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r16' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-17 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r17' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-18 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r18' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-19 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r19' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-20 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r20' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-21 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r21' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-22 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r22' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-23 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r23' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-24 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r24' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-25 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r25' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-26 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r26' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-27 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r27' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-28 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r28' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-29 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r29' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-30 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r30' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-31 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r31' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-32 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r32' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-33 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r33' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-34 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r34' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-35 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r35' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-36 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r36' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-37 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r37' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-38 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r38' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-39 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r39' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-40 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r40' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-41 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r41' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-42 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r42' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-43 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r43' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-44 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r44' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-45 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r45' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-46 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r46' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-47 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r47' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-48 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r48' records 1 but value.json contains 0 | none |
| error | result-value-mismatch | result-49 | [fixtures/changed-baseline-metric/runs/tuned/metrics.json](fixtures/changed-baseline-metric/runs/tuned/metrics.json) | Result 'r49' records 1 but value.json contains 0 | none |

## Affected claims

None.

_Summary truncated: omitted 5 finding(s); see the job log for the complete output._
```

### 4.10 Broken-pipe, output-failure and step-summary prototype evidence

A disposable emitter prototype wrote the summary inside a stop-commands frame,
appended to `GITHUB_STEP_SUMMARY`, simulated a closed stdout reader, simulated
a startup invalid `GITHUB_OUTPUT` path, simulated a failed final
`GITHUB_OUTPUT` write after summaries were emitted, simulated partial
`GITHUB_OUTPUT` writes with and without a trailing LF, and simulated correction
and override append failures. The observed results were (the partial-write rows
record the post-review rollback behavior verified by the implementation tests):

| Probe | Exit | Observed result |
| --- | --- | --- |
| Normal clean validation | `0` | Step summary is the exact `500` byte clean summary; stdout summary is stop-commands framed; `GITHUB_OUTPUT` records clean values |
| Startup invalid `GITHUB_OUTPUT` path | `2` | No validation or install; stdout carries the framed `462` byte error summary; no step summary is written; fixed sanitized error is logged; no output file is written |
| Closed stdout on clean validation | `2` | `GITHUB_OUTPUT` records `exit-code=2` and `status=error`; step summary ends with the exact correction line; no traceback and no shutdown exit `120` |
| Closed stdout on findings validation | `2` | Same error mapping; a failed findings check never becomes green |
| Closed stdout on missing manifest | `2` | Same error mapping; error remains error |
| `GITHUB_STEP_SUMMARY` inside the workspace | `2` | File not created; `GITHUB_OUTPUT` error; stdout carries the error summary |
| `GITHUB_OUTPUT` write failure after clean summary | `2` | Stdout carries the framed clean summary followed by the fixed framed correction line; step summary ends with the exact correction line; fixed sanitized error is logged; `25`-byte error overrides are appended; no clean output is committed |
| Partial `GITHUB_OUTPUT` write after clean summary, trailing LF | `2` | Single buffered payload delivered only `exit-code=0` plus LF before failing; with rollback truncation succeeding the launcher removes the partial payload and appends the exact `25`-byte `exit-code=2` / `status=error` overrides to the empty file, emits framed stdout correction, appends step-summary correction, logs fixed sanitized error and exits `2` |
| Partial `GITHUB_OUTPUT` write after clean summary, no trailing LF | `2` | With rollback truncation succeeding a mid-line partial write is removed before the override; a pre-existing non-LF prefix is then followed by one leading LF and the exact `26`-byte override block, while an initially empty file receives the `25`-byte block; exit `2`, corrections and error overrides as above |
| Partial `GITHUB_OUTPUT` write omitting only the final LF, override also fails | `2` | With rollback truncation succeeding the complete-looking payload without its final LF is removed, the failed override append is also truncated back to its own pre-write size, and the output file contains no `exit-code=0` or `status=clean` line from the Action; exit `2`, corrections and fixed sanitized errors are still logged |
| Double correction failure after `GITHUB_OUTPUT` write failure | `2` | Stdout correction write and step-summary correction append both fail; fixed sanitized errors are logged, error override append is still attempted, process exits `2`, and exit `2` plus error outputs or overrides are authoritative although the already-written clean summary remains uncorrected |
| Normal step summary append on changed metric | `1` | Step summary is the exact `1608` byte changed-metric summary; stdout summary is stop-commands framed and ends with the resume marker |

### 4.11 Startup `GITHUB_OUTPUT` path and output-failure correction golden

A startup invalid or unsafe `GITHUB_OUTPUT` path emits this exact canonical
error summary to stdout inside its stop-commands frame when stdout is writable
(`462` bytes, SHA-256
`075b28968fb92f9493278399b176e20d7929902bf22c1f344a4d2ef37468fb8b`) and
writes no step summary:

```markdown
# FlagMark verification summary

- Action status: error (exit code 2)
- Validation CLI exit code: not run
- Scope: not validated
- Path: not validated
- Strict: not validated
- FlagMark version: not installed
- Assurance diagnostic: not run

## Result

The Action could not run validation (error exit 2). No clean result is claimed. Scientific validity: not evaluated.

## Failure

GITHUB\_OUTPUT must be an absolute path outside GITHUB\_WORKSPACE; exit code 2.
```

If the final `GITHUB_OUTPUT` write fails after a summary was emitted, the
fixed correction line is exactly:

```text
_Correction: Action output failed while writing the summary or outputs; final Action status is error (exit 2)._
```

Its UTF-8 bytes including the trailing LF are `112` bytes with SHA-256
`efbf171ad5ea60812cc0c513d657dcbef0d47fefa75644bb741513b1cedcd2fb`.
The launcher attempts to emit this line inside a fresh stop-commands frame on
stdout when stdout is writable and attempts to append a leading LF, the line
and a trailing LF to any step summary already written, so the step summary ends
with the correction line when that append succeeds. The process exits `2`, logs
the fixed sanitized error `Could not write GITHUB_OUTPUT; exit code 2.` on
standard error, attempts to truncate any partial payload back to its pre-write
size, attempts the error output overrides described in section 4.12, and does
not commit clean output values. If the stdout correction write or the
step-summary correction append also fails, a fixed sanitized error is logged
and the process still exits `2`; exit `2` and error output fields or overrides
are authoritative even though the already-written clean summary remains
uncorrected.

### 4.12 Partial `GITHUB_OUTPUT` write override golden

The launcher builds the three output lines for `exit-code`,
`flagmark-version` and `status` into one buffered append payload, records the
pre-write file size, and writes it once. A failed write, short return,
partial payload or file-size mismatch attempts to truncate the file back to
the pre-write size and maps the Action to error `2`, logs the fixed sanitized
error, attempts the framed stdout correction and step-summary correction on a
best-effort basis, and attempts one append of the fixed error override block:

```text
exit-code=2
status=error
```

When rollback truncation succeeds, the override starts from the bytes that
existed before this Action wrote its outputs. When that existing content is
empty or ends with LF, the appended override block is exactly those `25` bytes
with SHA-256
`4ae08294dfa5d4843e7c27226b693bdf977bc49a15c5e52dbc02f90afd84fc95`. When
the existing file is non-empty and does not end with LF, or its tail cannot be
read safely, the launcher prefixes one LF before the same block, so the append
is `26` bytes with SHA-256
`33f1b5d63698fa978af6f386692dea8c69b4e2f60663213963afe23cdef08be1`. The
override append records its own pre-write size, checks the returned count and
file growth, and attempts to truncate back to that size on a short return or
exception; when that truncation succeeds a failed override leaves no partial
override fragment. When rollback truncation succeeds, a short clean write that
omitted only its final LF is removed like any other partial write, so a
subsequent failed override leaves no complete-looking
`exit-code=0`/`status=clean` line from the Action in the file. If the
`os.ftruncate` rollback itself fails, the failed payload bytes remain in the
file. A successful override append then follows those raw clean lines with
`exit-code=2` and `status=error`, so last-value-wins outputs are error while
the raw `exit-code=0` or `status=clean` lines remain in the file; a failed
override append also leaves those clean lines in the file. In all of these
cases the process still exits `2`, and a failed or partial override append logs
the fixed sanitized error
`Could not append GITHUB_OUTPUT error overrides; exit code 2.`. If a
correction write also fails, the clean summary may remain uncorrected while
exit `2` and error output fields or overrides remain authoritative.

## 5. Implementation and test plan for Q09 if accepted

Implementation scope after acceptance: update the composite Action launcher
and its focused tests, and update `docs/ci-verification.md` to document the
summary, the `--json` validation invocation, the log change, the step summary
contract and the failure and broken-pipe rules. The Action metadata outputs
and inputs stay unchanged; no CLI source, schema, adapter, workflow under
`.github/workflows/`, release automation or packaging file changes. No
implementation starts before design acceptance. Implementation is ordered
after Q08: it waits until Q08 PR #364 is accepted and merged, or until the
owner records an explicit deviation in the implementation gate record.

Required implementation behaviour and tests:

- Launcher parsing and streaming: invoke the existing CLI with `validate
  --json` once per validation, pipe stdout and stderr separately, drain both
  concurrently through a tee inside the existing stop-commands frame, capture
  at most the first 2097152 bytes of stdout, and parse and validate the exact
  experiment, workspace and `rungraph-error` shapes with the tightened
  consistency rules in section 3.5. Map malformed, truncated, capture-limit,
  missing or inconsistent JSON to error `2` with the distinct fixed reasons,
  including a CLI exit `1` changed to Action error `2`; keep the original CLI
  exit code visible in the summary. Assert a failed tee write maps to error
  `2` while both pipes continue draining and the child cannot hang.
- Golden summaries: exact byte tests for clean experiment, clean workspace,
  changed metric with only its affected claim, missing manifest, corrupt
  workspace member, invalid workspace error envelope, usage error, startup
  invalid `GITHUB_OUTPUT` path, assurance failure, partial output, tricky
  strings, truncation, the exact correction line for a failed
  `GITHUB_OUTPUT` write after summary emission and the exact `25` and `26` byte
  error override blocks for a partial write with and without a trailing LF.
  Assert the Action outputs, process exit and failure surface for each; assert
  `## Findings` and `## Affected claims` are omitted for usage-error,
  `rungraph-error` and partial/malformed output. Golden fixtures use ASCII and
  stable BMP Unicode with pinned bytes, avoiding emoji and newer
  version-dependent Unicode.
- Tricky strings and GFM autolinks: Markdown emphasis, links, images, tables,
  backticks, headings, HTML tags, ANSI ESC, CR, LF, tab, NUL, C1 controls,
  bidi controls, zero-width characters, combining and stable BMP Unicode,
  `www.example.invalid/path`, `WWW.EXAMPLE.INVALID`, `www...`, `http://...`,
  `javascript:...`, `user@example.invalid`, `user\@example.invalid`,
  `user\@example\.invalid`, `user&#64;example.invalid`,
  `mailto:user@example.invalid`, `mailto\:user@example.invalid`,
  `xmpp:user@example.invalid`, `xmpp\:user@example.invalid`, long IDs and long
  paths. Assert visible escapes, every `@` rendered as `\x40` with no raw `@`
  in untrusted text, `\.` after case-insensitive `www` including the first dot
  of a truncation suffix (`www\...` not `www...`), no raw newline, no raw `::`
  at line start, no HTML tag, no Markdown link target outside the relative
  path renderer, no `www.`, `www...`, scheme, email, `mailto:` or `xmpp:`
  autolink in a cmark-gfm render, and no absolute local or runner path in the
  summary. Assert `\x40` and `www\...` render plain. Assert a multi-component
  JSON Pointer locator such as `/metrics/test/accuracy` remains readable while
  named `/home/`, `/tmp/` and drive or UNC paths are redacted.
- Safe links: relative existing paths inside the workspace render as encoded
  relative links; missing files render plain; traversal, absolute outside
  workspace, Windows drive, UNC, colon, backslash, control characters and
  symlink escape are refused or redacted; workspace member and finding paths
  combine member path correctly; no claim source links are invented. Record
  a hosted run check for relative link resolution on the GitHub run page and
  implement the plain-text fallback if links resolve against the run URL and
  fail; do not synthesize `blob/<commit-sha>` or other remote URLs.
- Redaction and no-secret checks: set fake credential environment variables,
  workspace and runner temp paths, and assert none appear in the summary;
  assert the summary contains no environment dump, no absolute workspace,
  `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY` or runner temp path, and that
  existing CLI log absolute manifest paths are not copied. Run source hashes
  before and after and assert no checkout writes.
- Bounds and truncation: more than 50 findings, more than 25 members, more
  than 25 claims, long fields, a field truncated immediately after `www` and
  byte overflow; assert row caps, byte cap, exact omission marker,
  deterministic order, UTF-8 validity and that the suffix renders `www\...`
  plain rather than `www...`. Exercise the
  1048576-byte step summary ceiling with the 256-byte correction reserve at
  both sides of the boundary and assert the correction line can still be
  appended at the permitted limit. Exercise stdout larger than 2097152 bytes
  and assert the distinct capture-limit reason, continued draining and Action
  error `2`.
- Consistency rejection tests: experiment exit `0` with an error or strict
  warning, experiment exit `1` with no error or strict warning, workspace
  exit `1` with clean counts and only supported claims, workspace exit `0`
  with a load error or strict warning, member counts with missing, negative
  or mismatched error/warning values, member `load_error` with nonzero counts,
  duplicate or malformed claim labels, malformed `label` precedence, duplicate
  claim ids within the same member or workspace scope, claim members naming
  unknown members, impact items with unknown members or claims or claim id
  repetitions beyond the number of matching claim entries, and wrong
  top-level shapes. Also assert that the same claim id used by different
  members, or by a member and a workspace claim, is accepted and that impact
  lists may repeat such an id up to the matching claim count. Assert each
  rejected case maps to fixed consistency error `2` even when the CLI exited
  `1`.
- Failure-state tests: validation exit `0`/`1`/`2`, unexpected child exit and
  signal, assurance nonzero after clean validate, assurance-before-JSON
  verification order for partial output, install/input/platform failures,
  startup invalid and unsafe `GITHUB_OUTPUT` paths, malformed JSON after every
  exit, `GITHUB_STEP_SUMMARY` unset, valid, relative, inside workspace,
  symlink, directory, missing parent, unwritable and over the size cap.
  Simulate a `GITHUB_OUTPUT` write failure after summaries are emitted,
  partial writes that stop after the first complete line with trailing LF,
  mid-line without LF, or immediately before the final LF, pre-existing
  output file content, and partial or failing override appends. Assert one
  buffered three-field payload write, rollback truncation to the pre-write
  size on every failed or partial payload write and override write, the framed
  stdout correction, best-effort step summary correction line, fixed sanitized
  error logs, the exact `25` or `26` byte override block on a fresh line
  boundary, exit `2`, preserved pre-existing bytes, and no clean output
  committed. In particular, assert a final-LF-omitted short write followed by
  a failed override leaves no `exit-code=0` or `status=clean` line from the
  Action. Make the stdout correction write, the step-summary correction append
  and the override append fail in turn and together; assert fixed sanitized
  error logs, exit `2`, error output fields or overrides authoritative, and
  that a clean summary already written may remain uncorrected only on such a
  double failure.
- Broken-pipe tests: close the stdout reader during summary emission for
  clean, findings and error outcomes; assert Action exit `2`, `GITHUB_OUTPUT`
  error status, no traceback, no shutdown exit `120`, exact correction line
  when a step summary was written, and that the process cannot hang.
- Workflow-command and stop-commands interaction: plant `::error::`,
  `::warning::`, `::notice::`, `::add-mask::`, `::stop-commands::` and guessed
  tokens in filenames, IDs, messages and hints; assert all summary bytes are
  inside a fresh stop-commands frame, the frame token is unique and appears
  only in its two marker directives, and no token is passed to child
  environment, argv or outputs.
- Static and boundary checks: action metadata has no new inputs or outputs,
  no third-party `uses:`, no write permission requirement, no secret, no PR
  comment, no annotation, no upload, no network or API call and no repository
  write path. Launcher source has no new shell interpolation, `eval`, write
  to `GITHUB_ENV`/`GITHUB_PATH`, or write inside `GITHUB_WORKSPACE`, and it
  builds all three `GITHUB_OUTPUT` fields into one buffered payload write and
  appends error overrides only after a detected failure or partial write.
- Platforms: Linux and Windows remain the promised Action platforms on Python
  3.10 or newer; macOS remains unsupported and fails closed with error `2`.
  Path containment, symlink checks and step summary path checks are tested on
  Linux; Windows-specific path normalization and `lstat` behaviour are tested
  where the local harness supports them, and hosted Windows execution is
  recorded as unverified until a Windows CI run exists. No new platform
  promise is made.
- Documentation and public-text checks: update `docs/ci-verification.md`,
  keep the Q05 design document linked as the governing contract, update
  qualification counts if test count changes with
  `python scripts/refresh_counts.py`, run
  `python scripts/check_public_text.py` on changed Markdown and Python files,
  and run the docs contract tests, public text tests, action tests, full CI
  and `git diff --check`. No em dash, AI attribution or tool attribution in
  commits, trailers or public text.

Out of scope:

- Any change to `validate`, `workspace validate`, `assurance`, JSON format
  codes or fields, finding codes, schemas, exit codes, default text output,
  package versions or release automation.
- Replacing or rewriting CLI output, adding a second validation invocation,
  reading manifests directly from the summary builder, inferring run IDs not
  present in the CLI JSON or inventing source links.
- Claim rewriting, scientific adjudication, provenance policy gates,
  automatic manifest updates, PR comments, check annotations, artifact
  uploads, telemetry, remote evidence fetch, network access, write tokens or
  new GitHub permissions.
- New platforms, new Action inputs, configurable summary templates or
  arbitrary user-supplied Markdown.

Compatibility: the CLI commands and outputs are unchanged. The Action's three
outputs and `0`/`1`/`2` process exit semantics are unchanged. The Action's
validation child log changes from the CLI human text output to the existing
CLI `--json` output plus the readable summary; the summary becomes the
primary readable surface and the raw JSON remains in the log. Callers that
grepped the Action job log for `OK: 0 errors` should read the summary, inspect
the JSON, or run the CLI directly. This is an explicit Action log compatibility
change owned by this amendment. A second validation invocation to preserve or
duplicate the CLI human text is rejected, as is launcher-side reimplementation
of CLI human text formatting. The child stdout/stderr relative interleaving
in the job log also changes because both pipes are drained concurrently
through a tee rather than merged by the child. Two deliberate tightening
changes make a finding CLI exit become Action error: validation JSON larger
than 2097152 bytes fails with the distinct fixed capture-limit reason, and
JSON that fails the tightened consistency rules fails with the fixed
consistency reason; in both cases the original CLI exit remains visible and
the Action exits `2` rather than emitting a clean or findings summary.
Relative links on hosted run pages are checked before claiming they resolve
from the run page; plain text fallback is documented if they do not, and
trusted `blob/<commit-sha>` links remain a separate amendment. Q09
implementation is ordered after Q08 as stated at the top.

Failure discipline: if the design panel rejects this RFC, no implementation
starts. An accepted implementation that is rejected receives at most two
bounded redesign attempts. Every implementation gate records its base, commit,
commands, exits, expected and observed output, CI run and panel verdict.
Commits use the authorised repository identity only, with focused commits, no
force pushes or history rewrites on shared branches, and no AI or tool
attribution in commits, trailers or public text.

## 6. Resolved decisions, accepted answers and verification

Resolved decisions:

1. Single validation invocation with `--json` is the structured source for the
   summary. A second read-only invocation is rejected because evidence could
   change between runs and a green gate with a contradicting summary would be
   false-green-sensitive. Launcher-side rendering of duplicate CLI human text
   is also rejected because it duplicates CLI formatting and risks divergence.
2. The summary is emitted to both stdout inside a fresh stop-commands frame
   and `GITHUB_STEP_SUMMARY` when set. The runner file path is bounded,
   outside the workspace, non-symlink, size-capped with a 256-byte correction
   reserve and fail-closed when set but unsafe or unwritable. A startup
   invalid or unsafe `GITHUB_OUTPUT` path emits the fixed stdout error summary
   and skips the step summary. The final `GITHUB_OUTPUT` write is one buffered
   payload for all three fields; a failed or partial write after summaries
   attempts rollback truncation to its pre-write size, attempts the fixed
   framed stdout correction, attempts to append the same correction line to any
   written step summary, logs a fixed sanitized error, attempts one appended
   `exit-code=2` and `status=error` override block on a fresh line boundary
   (with the same rollback truncation attempted if the override append is short
   or raises), and exits `2`. When rollback truncation succeeds, failed payload
   and override bytes are removed so no clean status pair remains from the
   Action. If the `os.ftruncate` rollback fails, the failed payload bytes
   remain: a successful override append leaves last-value-wins outputs as
   `exit-code=2` and `status=error` with the raw `exit-code=0` or
   `status=clean` lines retained, while a failed override append leaves those
   clean lines in the file with exit `2` authoritative. If a correction write
   or the override append also fails, exit `2` and error outputs or overrides
   remain authoritative and an already-written clean summary may remain
   uncorrected.
3. Untrusted text is rendered with visible control escapes, HTML entities and
   Markdown backslash escaping; `@` is rendered as the visible `\x40` escape
   and the dot after case-insensitive `www`, including the first dot of a
   truncation suffix, is escaped as `\.` to block GFM email, `mailto:`,
   `xmpp:` and `www.` autolinks, verified with cmark-gfm. Colon escaping blocks
   workflow commands and the tested direct `http`, `https` and `javascript`
   schemes, not every scheme. Absolute path redaction uses named local or
   system prefixes, Windows drive and UNC spellings, and workspace or runner
   roots; generic JSON Pointer locators such as `/metrics/test/accuracy` stay
   readable. Relative links only point to existing paths inside the workspace;
   absolute paths are redacted, a hosted run check is required and plain text is
   the fallback if relative links resolve against the run URL; trusted
   `blob/<commit-sha>` links need a separate amendment.
4. Partial, malformed, inconsistent, capture-limited or truncated validation
   JSON maps to error `2` regardless of the CLI return code, using distinct
   fixed capture-limit, parse and consistency reasons. This deliberately turns
   a CLI exit `1` into Action error `2` when JSON exceeds 2097152 bytes or
   fails consistency. Assurance runs after a clean validation exit and before
   JSON verification, so the partial-output golden honestly shows completed
   assurance. Assurance failure after clean validation maps to error `2`.
   Broken pipe and `GITHUB_OUTPUT` failure or partial write map to error `2`
   with the fixed correction line attempted on a best-effort basis, rollback
   truncation attempted for failed output payload and failed override writes,
   and safe stdout suppression; a failed rollback or override append still
   exits `2` with exit `2` and error output fields or overrides authoritative.
5. Run IDs are not present in `validate --json` and are not inferred. The
   summary reports CLI finding subjects (claim, result and artifact IDs),
   workspace member IDs and workspace claim IDs.
6. Structured consistency rules are strict: experiment exit `0` requires zero
   error and zero strict warnings; experiment exit `1` requires an error or
   strict warning; workspace exit `1` is allowed with zero findings only for a
   member load error or non-supported claim; member counts cover only error
   and warning; workspace member counts, load errors, claim label shapes and
   precedence, scoped claim identity `(member, id)` allowing the same claim id
   across different members or a workspace claim, and impact item shapes are
   checked, including impact claim id repetition bounded by the matching claim
   count.
7. `## Findings` and `## Affected claims` appear only for parsed experiment or
   workspace results and are omitted for usage errors, `rungraph-error`,
   partial or malformed output and validation-not-run failures.

Accepted answers to the four open design questions:

1. Action log compatibility is accepted as CLI JSON plus the readable summary
   with no second validation and no duplicate CLI human text rendering. The
   `OK: 0 errors` grep break in the Action job log is documented as an
   explicit compatibility change; callers read the summary, inspect the JSON
   or run the CLI directly.
2. Step summary fail-closed policy is accepted, including set-but-unsafe and
   unwritable paths mapping to Action error `2`, with stdout still carrying
   the rebuilt error summary when writable. The startup invalid `GITHUB_OUTPUT`
   path, buffered output payload, partial-write overrides and double-failure
   behavior are defined in sections 3.1, 3.5, 4.11 and 4.12.
3. Bounds are accepted as 50 finding rows, 25 workspace member rows, 25
   affected claim rows, 32768 summary bytes, 1048576 step summary file bytes
   with a 256-byte correction reserve, and 2097152 validation JSON capture
   bytes. Oversize JSON maps to Action error `2` with the distinct capture
   limit reason and deliberately changes CLI exit `1` to Action exit `2`.
4. Run IDs remain omitted. No CLI JSON schema or field change is made and the
   summary reports only IDs the CLI already provides.

No open design questions remain after this amendment round.

Verification for the v3 documentation-only amendment:

- `python3 scripts/check_public_text.py docs/action-summary-rfc.md` exited `0`
  with no findings.
- `PYTHONPATH=src python3 -m pytest tests/test_docs_contract.py -q` was run
  with the disposable prototype virtual environment and passed `52` tests
  with `1` skipped because the optional TensorBoard adapter extra was not
  installed (exit `0`).
- `PYTHONPATH=src python3 -m pytest tests/test_public_text.py -q` passed
  `104` tests (exit `0`).
- `git diff --check` exited `0` with no whitespace errors.
- Disposable prototype CLI commands and exits reproduced clean experiment `0`,
  changed baseline metric `1`, missing manifest `2`, corrupt workspace member
  `1`, invalid workspace `2`, clean workspace `0`. Golden summary byte lengths
  and SHA-256 values are recorded in section 4; the v3 tricky golden is `2773`
  bytes with SHA-256
  `ec053b4ee8221bd45ae35821c77dbe230d7ab31326347e530fcd2e65b7c37425`, while
  the other golden summaries and the `462` byte startup invalid
  `GITHUB_OUTPUT` summary and `112` byte correction line are unchanged.
- Partial-write and double-failure probes exited `2` with fixed sanitized
  error logs. A clean `GITHUB_OUTPUT` payload was `50` bytes in one buffered
  write; a partial write ending after the first complete line accepted the
  exact `25`-byte override block with SHA-256
  `4ae08294dfa5d4843e7c27226b693bdf977bc49a15c5e52dbc02f90afd84fc95`; a
  mid-line partial write accepted one leading LF plus that block (`26` bytes,
  SHA-256 `33f1b5d63698fa978af6f386692dea8c69b4e2f60663213963afe23cdef08be1`);
  a failed or partial override append logged
  `Could not append GITHUB_OUTPUT error overrides; exit code 2.` and still
  exited `2`; and simulated stdout and step-summary correction failures still
  exited `2` with error outputs or overrides authoritative even though the
  clean summary remained uncorrected. These original v3 probes did not test
  the later rollback truncation path; its behavior is covered in section 4.12
  and the post-review implementation record below.
- A cmark-gfm 2025.10.22 render probe confirmed `www.example.com` and
  `www...` autolink, while `www\.example.com`, `WWW\.example.com`,
  `www\...` and `http\://example.invalid/path` render plain text; it also
  confirmed raw, backslash-escaped and HTML-entity email forms and escaped
  colon `mailto:`/`xmpp:` forms autolink when `@` remains, while sanitizer
  outputs using `\x40` (`user\x40example.invalid`,
  `mailto\:user\x40example.invalid`, `xmpp\:user\x40example.invalid`)
  render plain text. Rendering the v3 tricky golden produced only the one
  intended relative href and no `www`, `www...`, `http`, `https`,
  `javascript`, email, `mailto:` or `xmpp:` autolink.

## 7. Amendment history

Revision v1 was the initial design-gate proposal on PR #365 based on `main` at
`ac5a6c2f`. The first review round produced two blocking findings and several
non-blocking limitations. The direct-route first security seat rejected v1 on
B1 (GFM `www.` autolinks were not blocked by colon escaping) and B2 (a
`GITHUB_OUTPUT` write failure after summaries could leave a clean summary
while exiting `2`). The second eligible security seat rejected v1 on B2 as
well. The third eligible security seat remained unavailable after a rate
limit (429). No hosted fallback, alternate-family fallback or non-security
seat was used, and the eligible panel remains the three-seat security-adjacent
panel only with the first seat on its direct route.

Revision v2 was the second design-gate amendment round. It folded every
blocking and non-blocking finding from the first round:

- B1 `www.` autolinks: the sanitizer escapes the dot after case-insensitive
  `www` as `\.`, the tricky golden and test plan add `www.` and `WWW.` cases,
  the claim that colon escaping prevents autolinks is narrowed, redaction is
  changed to named prefixes so `/metrics/test/accuracy` remains useful, and
  cmark-gfm behavior is recorded.
- B2 `GITHUB_OUTPUT` ordering and failure: startup invalid or unsafe
  `GITHUB_OUTPUT` paths emit the fixed error summary on stdout and skip the
  step summary; summaries are emitted before the final `GITHUB_OUTPUT` write;
  a failed final output write emits a fixed framed correction on stdout when
  writable, appends the same correction line to any written step summary,
  logs a fixed sanitized error and exits `2`. Tests and goldens cover startup
  invalid path refusal and failed output after summary, with the invariant
  that a clean summary is final and uncorrected only when exit is `0` and
  every output and summary write succeeded.
- Relative links: documents that GitHub run pages may resolve relative links
  against the run URL, requires a hosted run check and plain-text fallback,
  and keeps trusted `blob/<commit-sha>` URLs for a separate amendment.
- Consistency: tightens experiment exit `0` and `1` warning and error rules,
  allows workspace exit `1` with zero findings for load errors or unsupported
  claims, limits member counts to error and warning, and pins member count
  matching, load-error consistency, claim label shape and precedence, and
  impact item shape.
- Template optionality: makes `## Findings` and `## Affected claims` present
  only for parsed experiment or workspace results.
- Compatibility and streaming: documents deliberate CLI exit `1` to Action
  exit `2` changes for oversize JSON and consistency failure, adds the
  distinct capture-limit reason, records the Action log change and the
  `OK: 0 errors` grep break, rejects second validation and duplicate CLI text
  rendering, and specifies concurrent stdout/stderr tee draining to avoid
  deadlock while continuing to drain on tee failure and accepting log
  interleaving changes.
- Bounds and ordering notes: adds the 256-byte step summary correction
  reserve, pins stable BMP Unicode in golden tests instead of emoji or newer
  Unicode, and records that assurance runs before JSON verification so the
  partial-output golden is honest.
- Queue order and open questions: records Q08 status (PR #364 open at the v2
  point-in-time head `972b2ea9`, refreshed in v3 to `3fe8f932`) and that Q09
  implementation waits for Q08 or a recorded owner deviation, and records
  accepted answers to all four open questions.

Revision v3 is this third design-gate amendment round against the same base
`ac5a6c2f`. The second review of v2 produced one blocking finding and several
non-blocking limitations. The direct-route first security seat rejected v2 on
B3 (escaping `@` does not stop GFM email autolinks: cmark-gfm still forms
`mailto:` links from `user\@example.com`, `user\@example\.com` and
`user&#64;example.com`, and from `mailto:` and `xmpp:` scheme text with an
escaped colon). The second eligible security seat accepted v2 with
non-blocking limitations. The third eligible security seat remained
unavailable after a rate limit (429). No hosted fallback, alternate-family
fallback or non-security seat was used, and the eligible panel remains the
three-seat security-adjacent panel only with the first seat on its direct
route.

Revision v3 folds every blocking and non-blocking finding:

- B3 email, `mailto:` and `xmpp:` autolinks: untrusted `@` is rendered as the
  visible `\x40` escape and not escaped as `\@`; the tricky golden, test plan
  and render probe add email, backslash-escaped, HTML-entity, `mailto:` and
  `xmpp:` cases; the colon claim is narrowed to workflow commands and the
  tested direct `http`, `https` and `javascript` schemes; `www.` dot escaping
  and named-prefix redaction are preserved, and `\x40` renders plain in
  cmark-gfm.
- Truncation suffix: the `www` dot rule applies to the first dot of the
  appended truncation suffix, so a field truncated immediately after `www`
  renders `www\...` plain instead of autolinking `www...` to `http://www`; the
  tricky golden, test plan and probe cover it.
- Partial `GITHUB_OUTPUT` write: all three output fields are built into one
  buffered append payload and written once; a failed, short, partial or
  wrong-size write is treated as failure, truncated back to the pre-write
  size, and followed by fresh-line `exit-code=2` and `status=error` overrides
  on a best-effort basis with the same rollback for a partial or failed
  override. The `25`-byte and `26`-byte override goldens, partial-write tests
  and probe results are recorded in sections 4.10, 4.12 and 5.
- Double failure: if the stdout correction write, step-summary correction
  append or override append also fails, "no clean summary remains uncorrected"
  is qualified as best-effort: the process still exits `2`, fixed sanitized
  errors are logged, and exit `2` with error output fields or overrides is
  authoritative even if already-written clean summary bytes remain.
- Q08 snapshot: the queue reference is refreshed as a point-in-time snapshot
  to PR #364 open at head `3fe8f932` instead of the v2 snapshot `972b2ea9`.

Post-review correction to implementation PR #369: the final `GITHUB_OUTPUT`
payload and error override appends now record their pre-write file size and
attempt to truncate back to it on a short return, exception or size mismatch.
When rollback truncation succeeds, a short write that omits only the final LF
followed by a failed override leaves no readable `exit-code=0`/`status=clean`
pair from the Action in the file. If `os.ftruncate` fails, the failed payload
bytes remain in the file: a successful override append leaves last-value-wins
outputs as `exit-code=2` and `status=error` with the raw `exit-code=0` or
`status=clean` lines retained, and a failed override append leaves those clean
lines in the file with process exit `2` authoritative. Workspace consistency
validation now scopes claim identity by `(member, id)`, accepting duplicate
claim ids across different members or between a member claim and a workspace
claim while rejecting duplicate scope entries, unknown claim members, and
impact claim repetitions beyond the matching claim count; real-CLI and
exact-JSON regressions cover the accepted and rejected shapes.
