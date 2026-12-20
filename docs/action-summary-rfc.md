# Readable GitHub Action failure and findings summary RFC

Status: design proposal v1, documentation only, design-gate amendment to the
Q05 CI verification RFC for Q09. Nothing in this document changes source,
tests, schemas, adapters, workflows, release automation or runtime behaviour.
It is written against `main` at
`ac5a6c2fe98edb71920ed2fec85037403e70ad81` (FlagMark `0.2.0a2`, including the
merged Q07 composite Action, Q15 and Q16 batch locators and Q13 claim-text
correction). Security classification: design gate and security-adjacent,
because the summary renders pull-request-controlled text in CI output and
because false-green output is the main hazard. The eligible review panel is
the same three-seat security-adjacent panel as Q05: the direct-route first
security seat, the second security seat and the third security seat only. No
non-security additional seat, no hosted fallback seat and no other model
family is eligible. No implementation is authorised until that panel
unanimously accepts this RFC.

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
  no second validation invocation.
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
  visible escapes, HTML and Markdown syntax is neutralized, colon is escaped
  so workflow-command and autolink sequences cannot form, and absolute local
  or runner paths are redacted.
- Relative links are rendered only for paths that resolve inside the workspace
  to an existing path and pass strict relative-path checks. Absolute paths,
  schemes such as `http:`, `https:`, `javascript:` and `file:`, traversal,
  Windows drives, UNC paths and invented source links are refused.
- The original CLI exit code and the Action status and exit code are shown
  separately. When they differ, for example a clean validation followed by a
  failed assurance diagnostic, the Action reports error `2` and the summary
  says it does not claim success.
- Partial, truncated, malformed, inconsistent, unverified, cancelled or
  failed output never becomes a clean summary. Broken pipe on standard output
  maps the Action to error `2`, updates `GITHUB_OUTPUT` to error, corrects any
  already written step summary, and suppresses interpreter shutdown pipe noise
  so the process exits `2` rather than a traceback or exit `120`.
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
- Requires `GITHUB_WORKSPACE` and `RUNNER_TEMP` to be absolute paths with
  `RUNNER_TEMP` outside the workspace. `GITHUB_OUTPUT` must be an absolute path
  outside the workspace; otherwise the launcher exits `2`.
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
- Logs fixed bounded metadata lines for OS and Python, scope, strict flag,
  sanitized input path, requested version or source revision, installed
  version, `--version` output and the final line
  `FlagMark Action: exit-code=<n> status=<status> flagmark-version=<json>`.
  Existing CLI output in the job log can contain the absolute manifest path
  under `GITHUB_WORKSPACE`; Q05 accepts that log data and forbids promoting it
  into Action outputs or a Q09 summary.
- Writes only `exit-code`, `status` and `flagmark-version` to `GITHUB_OUTPUT`.
  It does not read `GITHUB_STEP_SUMMARY`, does not create annotations or step
  summaries, does not comment on pull requests and does not upload artifacts.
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
`label`. The `impact` list names a member, subject, node, code and affected
claim IDs.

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
  neutralize workflow-command lines, escape Markdown and HTML, refuse
  untrusted `javascript:` and `http:` link targets, and make relative paths
  safe links only inside the known workspace layout.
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

1. Log the existing fixed metadata lines and run the validation and assurance
   children inside their stop-commands frames.
2. Validate the structured validation result and compute the final Action
   outcome. If a clean validation result cannot be verified as complete and
   consistent, the outcome becomes error `2` before any summary is written.
3. Build the canonical summary for the final outcome.
4. If `GITHUB_STEP_SUMMARY` is set, validate and append the summary. If that
   write is refused or fails, set the outcome to error `2`, log a fixed
   sanitized error on standard error, skip the step summary write and rebuild
   the summary for the error outcome so the stdout summary does not claim
   success.
5. Emit the canonical summary to standard output inside its stop-commands
   frame. If this write fails, set the outcome to error `2`, suppress further
   standard output safely, and if a non-error step summary was already written
   attempt to append the fixed correction line from section 3.5.
6. Emit the existing final metadata line. If that write fails, apply the same
   error outcome, safe stdout suppression and step summary correction.
7. Write the existing three fields to `GITHUB_OUTPUT`. A write failure keeps
   the existing error `2` behaviour. Return the final Action exit code.

The summary is emitted for these terminal outcomes:

| Outcome | Validation CLI exit | Action status and exit | Summary behaviour |
| --- | --- | --- | --- |
| Clean experiment or workspace | `0` | `clean`, `0` | Clean summary with no findings, or warnings shown with the strict-disabled explanation when `strict` is `false` |
| Findings or strict warnings | `1` | `findings`, `1` | Findings summary with affected IDs, paths and claims; explanation that changed evidence is not necessarily a false scientific claim |
| Missing manifest or workspace load refusal | `2` | `error`, `2` | Error summary with the finding or `rungraph-error` failure, never a success claim |
| Corrupt or unreadable present workspace member manifest | `1` | `findings`, `1` | Members table with sanitized load error and affected claims; still findings, not could-not-check |
| Assurance diagnostic nonzero exit after clean validation | `0` | `error`, `2` | Error summary with validation CLI exit `0`, assurance failure reason and no success claim |
| Input, platform, install, version or entry-point failure | not run | `error`, `2` | Error summary with fixed failure reason and `not run`; no clean claim |
| Malformed, truncated, missing or inconsistent validation JSON | any | `error`, `2` | Error summary naming the original CLI exit and fixed parse or consistency reason; no findings claim and no success claim |
| Cancellation, timeout, killed launcher or killed child | non-zero or cancelled | error `2` if the launcher regains control; otherwise cancelled or failed job | Never green. No summary is guaranteed after an external kill; if the launcher handles the unexpected child return or signal it emits an error summary. A partially written summary never changes the job result to green. |
| Broken pipe or closed stdout reader | unchanged | `error`, `2` | Outcome becomes error `2`, `GITHUB_OUTPUT` records `exit-code=2` and `status=error`, any written non-error step summary is corrected, and stdout is redirected to the null device so Python shutdown does not override the exit code. |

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
- Existing file size plus the canonical summary byte length is at most
  1048576 bytes, the per-step summary ceiling used by this design. The
  summary itself is already capped at 32768 bytes.
- The file is opened in append mode with UTF-8 encoding and LF newlines. On
  POSIX the open uses `O_APPEND`, `O_CREAT`, `O_WRONLY` and `O_NOFOLLOW` where
  available; on Windows the launcher checks `lstat` and regular-file state
  before opening because Python does not expose `O_NOFOLLOW` there. Any race
  or open error fails closed.

If `GITHUB_STEP_SUMMARY` is set but any check fails, or the append fails, the
launcher refuses to write the file, logs a fixed sanitized error such as
`Could not write the Action step summary; exit code 2.` on standard error,
maps the outcome to error `2` and status `error`, skips the step summary and
emits the stdout error summary. It never writes inside the workspace to
recover and never silently drops a requested runner summary while reporting
clean. The runner file is a runner-provided file outside the checkout; it
requires no GitHub token permission, no secret and no new workflow
permission. The Action still makes no repository writes, no PR comments, no
annotations, no uploads and no API calls.

If the runner path variables are invalid before a workspace root is
available, for example an unsupported platform failure before runner path
validation, the step summary is skipped with the same fixed error log and the
stdout error summary is still emitted when stdout is writable. The Action
never writes to a path whose containment could not be checked.

### 3.3 Exact Markdown template and ordering

The canonical summary has this fixed order: metadata lines, `## Result`,
optional `## Failure`, optional `## Workspace members`, `## Findings`,
`## Affected claims`, and the optional truncation marker line. There are no
blank lines inside a table, no trailing spaces, no tabs and no CR characters.
Every untrusted value passes through the sanitizer in section 3.4 before it
appears in a template slot.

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
`| Member | Severity | Code | Subject | Path | Message | Hint |`. Findings
keep CLI JSON order, and workspace findings keep member order then finding
order. `Severity` is one of `error`, `warning` or `info`; `Code` is the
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
   - Prefix `\`, `|`, `[`, `]`, backtick, `*`, `_`, `~`, `:`, `@`, `#` and `!`
     with a backslash. This escapes Markdown emphasis, code, links, images,
     headings, table separators and mention syntax. Escaping colon prevents
     both workflow-command `::` sequences and `http://` or `javascript:`
     autolinks from forming in raw text.
   - Keep printable Unicode letters, digits, spaces and ordinary punctuation.
3. Append `...` when the raw field was truncated.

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

Absolute local and runner paths in free text are redacted before text
escaping:

- Replace the raw and real `GITHUB_WORKSPACE` path with `<workspace>` and the
  `RUNNER_TEMP`, work root, install directory and run directory paths with
  `<runner-temp>`, longest match first, including backslash spellings where
  relevant.
- Replace any absolute finding path value outside the workspace with
  `<redacted-path>` in messages and hints.
- Replace path-like tokens that start with common local or system prefixes
  such as `/home/`, `/Users/`, `/tmp/`, `/var/`, `/private/`, `/opt/`,
  `/mnt/`, `/workspace/`, `/github/`, `/runner/`, `/builds/`, `/root/`,
  `/etc/`, `/usr/`, `/srv/` or `/data/`, Windows drive or UNC spellings, and
  POSIX tokens with three or more path components, with `<absolute-path>`.
  Two-component JSON Pointer locators such as `/eval/accuracy` remain
  readable. The finding `path` field is always handled structurally and never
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
| Step summary file append ceiling | 1048576 bytes total |
| Validation JSON capture buffer | 2097152 bytes of stdout; full output still streams to the job log |

The launcher streams the validation child's stdout and stderr to the job log
inside the stop-commands frame while keeping at most the first 2097152 bytes
of stdout for JSON parsing. If the stdout buffer exceeds that cap, the child
is still drained to completion so it cannot block, the log still receives the
stream, and the parser marks the result truncated. A truncated, malformed,
missing or inconsistent JSON result maps the Action to error `2` with a fixed
parse or consistency reason, regardless of the CLI return code; the summary
shows the original CLI exit code and never claims clean.

Structured validation rules are strict. For experiment scope the JSON must be
an object with `manifest` string, `ok` boolean equal to `exit_code == 0`,
`exit_code` equal to the child return code, `counts` with non-negative integer
`error`, `warning` and `info` matching the finding severities, and a
`findings` list whose entries have non-empty string `code`, severity in
`error`, `warning` or `info`, string `message`, and string or null `subject`,
`path` and `hint`. For workspace scope the JSON must be either
`rungraph-validate` with `exit_code` equal to the child return code, `members`
with `id`, `path`, `load_error`, `counts` and `findings` whose entries have
non-empty string `code`, severity in `error`, `warning` or `info`, string
`message`, and string or null `subject` and `path` with `hint` optional or
absent, plus `claims` with string `id` and list of string `labels`, and an
`impact` list, or `rungraph-error` with `exit_code: 2`, string `error` code
and string `error` message. Any other shape is a parse failure.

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
  `error`, writes `exit-code=2`, `status=error` to `GITHUB_OUTPUT`, and
  redirects standard output to the null device with `os.dup2` plus a new
  `sys.stdout` before returning so interpreter shutdown does not print an
  ignored `BrokenPipeError` or change the exit code to `120`. If a step
  summary was already written for a non-error outcome, the launcher appends
  the exact correction line
  `_Correction: Action output failed while writing the summary; final Action status is error (exit 2)._`.
  If the correction append also fails, the process still exits `2` and
  `GITHUB_OUTPUT` still records error.
- A `GITHUB_OUTPUT` write failure keeps the existing error `2` return. A
  `GITHUB_STEP_SUMMARY` refusal or failure maps to error `2` as described in
  section 3.2. No output failure can leave a clean Action exit or a clean
  `status` output.

## 4. Design-only prototype and golden summaries

A disposable prototype under the working directory, not tracked in the
repository, parsed actual `flagmark ... validate --strict --json` output from
disposable copies of `examples/generic-experiment` and
`examples/workspace-study`. The changed baseline metric copy changes
`runs/baseline/metrics.json` `accuracy` from `0.5` to `0.4`, so only
`claim-tuning-helps` is affected and `claim-tuned-perfect` stays supported.
The missing manifest copy removes `runevidence.json`; the corrupt workspace
copy replaces `tuned/runevidence.json` with invalid JSON; the invalid
workspace copy replaces `rungraph.json` with invalid JSON. A synthetic tricky
fixture injects Markdown, HTML, ANSI, control, newline, bidi, zero-width,
Unicode, long ID and long path strings, and a truncation fixture injects 60
long findings. The prototype also simulated closed stdout and step summary
path checks. No repository file was modified by the prototype.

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
| Assurance failure after clean validate | validation `0`, assurance nonzero | `0` validation, Action `2` | `525` | `6f4e925e92d508fbcd764261bd4c38229708da9fc8b6c281b9fdc5db8133f7d7` |
| Partial validation JSON | truncated JSON after CLI `0` | `0` CLI, Action `2` | `495` | `b0057926cea1aa2278d718e9eeda2ce783aee23787c7d5914225d3a5ab8cf856` |
| Tricky strings | synthetic JSON from existing schema | `1` | `1988` | `8584fd004bfcf1d505d4eb9bd6c04dfec5ef3643f1271bd32174da14d67f3310` |
| Truncation, long fields | 60 long findings | `1` | `32373` | `169b0c756e499d230de9efcce051d8d557416da3c8896abe85244509c02e7eef` |
| Truncation, compact | 55 short findings | `1` | `11962` | `f23dc3f9ae3f9da6f826278db6b1670e45b3131dc9ecec96db1aefcf670bc61e` |
| Clean workspace | `flagmark workspace validate --strict --json -- fixtures/clean-workspace` | `0` | `800` | `247edb3760d34ec2c24136122413a73f6467142ddbb5e7fdaf22252aa11b3ecd` |

All golden summaries were checked to contain no `/tmp`, home, drive or UNC
absolute path from the disposable run. The command stdout hashes for the six
real fixture commands are recorded in the local prototype evidence record;
they are not part of the public contract.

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

Partial JSON after CLI exit `0` maps to Action error `2`, not a clean summary:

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
workflow-command text, a mention, bidi and zero-width controls, a control byte,
Unicode, emoji, a long ID, a long path and absolute path tokens. The rendered
bytes preserve the normal Unicode text and link encoding while neutralizing
all syntax and redacting absolute paths:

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
| error | hash-mismatch | artifact-&lt;img src=x onerror=alert(1)&gt;\|\@user\:\`x\` | [fixtures/tricky/runs/é 测试/metrics.json](fixtures/tricky/runs/%C3%A9%20%E6%B5%8B%E8%AF%95/metrics.json) | Artifact 'bad\|id' changed\: &lt;script&gt;alert(1)&lt;/script&gt; \[link\](javascript\:alert(1)) \:\:error\:\: \x1b\[31mred\x1b\[0m line1\x0aline2 \@user \`code\` \*em\* \_u\_ \~s\~ \#h | Hint with \| pipe and \[brackets\] and http\://example.invalid/path and \\ backslash |
| error | result-value-mismatch | rrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrrr... | fixtures/tricky/runs/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long/long... | Result records 1.0 but /eval/accuracy contains 0.75; absolute &lt;absolute-path&gt; and &lt;absolute-path&gt; and &lt;absolute-path&gt; | none |
| error | claim-at-risk | claim-\u202eid-\u200b-\x07 | none | Claim 'claim-\u202eid' rests on changed evidence | Claim\: 'مرحبا 世界 😀 \| &lt;b&gt;x&lt;/b&gt; \[y\](https\://evil.invalid)' |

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

### 4.10 Broken-pipe and step-summary prototype evidence

A disposable emitter prototype wrote the summary inside a stop-commands frame,
appended to `GITHUB_STEP_SUMMARY` and simulated a closed stdout reader. The
observed results were:

| Probe | Exit | Observed result |
| --- | --- | --- |
| Closed stdout on clean validation | `2` | `GITHUB_OUTPUT` records `exit-code=2` and `status=error`; step summary ends with the exact correction line; no traceback and no shutdown exit `120` |
| Closed stdout on findings validation | `2` | Same error mapping; a failed findings check never becomes green |
| Closed stdout on missing manifest | `2` | Same error mapping; error remains error |
| `GITHUB_STEP_SUMMARY` inside the workspace | `2` | File not created; `GITHUB_OUTPUT` error; stdout carries the error summary |
| Normal step summary append | `1` | Step summary is the exact `1608` byte changed-metric summary; stdout summary is stop-commands framed and ends with the resume marker |

## 5. Implementation and test plan for Q09 if accepted

Implementation scope after acceptance: update the composite Action launcher
and its focused tests, and update `docs/ci-verification.md` to document the
summary, the `--json` validation invocation, the log change, the step summary
contract and the failure and broken-pipe rules. The Action metadata outputs
and inputs stay unchanged; no CLI source, schema, adapter, workflow under
`.github/workflows/`, release automation or packaging file changes. No
implementation starts before design acceptance.

Required implementation behaviour and tests:

- Launcher parsing: invoke the existing CLI with `validate --json` once per
  validation, stream captured child output inside the existing stop-commands
  frame with the bounded JSON capture buffer, parse and validate the exact
  experiment, workspace and `rungraph-error` shapes, and map malformed,
  truncated, missing or inconsistent JSON to error `2` with fixed reasons.
  The original CLI exit code remains visible in the summary.
- Golden summaries: exact byte tests for clean experiment, clean workspace,
  changed metric with only its affected claim, missing manifest, corrupt
  workspace member, invalid workspace error envelope, usage error, assurance
  failure, partial output, tricky strings and truncation. Assert the Action
  outputs and process exit for each.
- Tricky strings: Markdown emphasis, links, images, tables, backticks,
  headings, HTML tags, ANSI ESC, CR, LF, tab, NUL, C1 controls, bidi controls,
  zero-width characters, combining and ordinary Unicode, emoji, long IDs and
  long paths. Assert visible escapes, no raw newline, no raw `::` at line
  start, no HTML tag, no Markdown link target outside the relative path
  renderer and no absolute local or runner path in the summary.
- Safe links: relative existing paths inside the workspace render as encoded
  relative links; missing files render plain; traversal, absolute outside
  workspace, Windows drive, UNC, colon, backslash, control characters and
  symlink escape are refused or redacted; workspace member and finding paths
  combine member path correctly; no claim source links are invented.
- Redaction and no-secret checks: set fake credential environment variables,
  workspace and runner temp paths, and assert none appear in the summary;
  assert the summary contains no environment dump, no absolute workspace or
  runner temp path, and that existing CLI log absolute manifest paths are not
  copied. Run source hashes before and after and assert no checkout writes.
- Bounds and truncation: more than 50 findings, more than 25 members, more
  than 25 claims, long fields and byte overflow; assert row caps, byte cap,
  exact omission marker, deterministic order and UTF-8 validity.
- Failure-state tests: validation exit `0`/`1`/`2`, unexpected child exit and
  signal, assurance nonzero after clean validate, install/input/platform
  failures, malformed JSON after every exit, `GITHUB_STEP_SUMMARY` unset,
  valid, relative, inside workspace, symlink, directory, missing parent,
  unwritable and over the size cap. Assert partial or unverified output never
  produces clean status or exit `0`.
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
  to `GITHUB_ENV`/`GITHUB_PATH`, or write inside `GITHUB_WORKSPACE`.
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
change owned by this amendment.

Failure discipline: if the design panel rejects this RFC, no implementation
starts. An accepted implementation that is rejected receives at most two
bounded redesign attempts. Every implementation gate records its base, commit,
commands, exits, expected and observed output, CI run and panel verdict.
Commits use the authorised repository identity only, with focused commits, no
force pushes or history rewrites on shared branches, and no AI or tool
attribution in commits, trailers or public text.

## 6. Resolved decisions, open design questions and verification

Resolved decisions:

1. Single validation invocation with `--json` is the structured source for the
   summary. A second read-only invocation is rejected because evidence could
   change between runs and a green gate with a contradicting summary would be
   false-green-sensitive.
2. The summary is emitted to both stdout inside a fresh stop-commands frame
   and `GITHUB_STEP_SUMMARY` when set. The runner file path is bounded,
   outside the workspace, non-symlink, size-capped and fail-closed on refusal.
3. Untrusted text is rendered with visible control escapes, HTML entities and
   Markdown backslash escaping; colon is escaped to block workflow-command and
   autolink formation. Relative links only point to existing paths inside the
   workspace; absolute paths are redacted.
4. Partial, malformed, inconsistent or truncated validation JSON maps to error
   `2` regardless of the CLI return code. Assurance failure after clean
   validation maps to error `2`. Broken pipe maps to error `2` with corrected
   step summary and safe stdout suppression.
5. Run IDs are not present in `validate --json` and are not inferred. The
   summary reports CLI finding subjects (claim, result and artifact IDs),
   workspace member IDs and workspace claim IDs.

Open design questions for the panel:

1. Action log compatibility: the design changes the Action validation log from
   CLI human text to CLI JSON plus the summary. Is that acceptable, or does
   the panel require the Action to preserve a human text line in the log?
   Preserving it would need either a second validation run (rejected for
   race and double work) or launcher-side rendering of CLI text (duplicates
   CLI formatting and risks divergence).
2. Step summary fail-closed policy: the design maps a set-but-unsafe or
   unwritable `GITHUB_STEP_SUMMARY` to Action error `2`. Is that preferred, or
   should it degrade to stdout-only with a fixed warning while keeping the
   validation result? The design chooses fail-closed because a requested
   runner summary that cannot be written safely is an Action output failure.
3. Bounds: the proposed constants are 50 findings, 25 workspace members, 25
   affected claims, 32768 summary bytes, 1048576 step summary file bytes and
   2097152 validation JSON capture bytes. The panel may request smaller or
   larger constants without changing the template or security model.
4. Run IDs: if the panel requires run IDs in the summary, the CLI JSON would
   need a new structured field or the Action would need another read-only CLI
   route. Both are outside Q09's no-schema/no-JSON-change boundary and need a
   separate design decision.

Verification for this documentation-only RFC:

- `python scripts/check_public_text.py docs/action-summary-rfc.md` exited `0`
  with no findings.
- `PYTHONPATH=src python -m pytest tests/test_docs_contract.py -q` passed
  `52` tests and skipped `1` count-collection test because not every optional
  adapter extra is installed in the disposable checkout (exit `0`).
- `PYTHONPATH=src python -m pytest tests/test_public_text.py -q` passed
  `104` tests (exit `0`).
- `git diff --check` exited `0` with no whitespace errors.
- Disposable prototype CLI commands and exits: clean experiment `0`, changed
  baseline metric `1`, missing manifest `2`, corrupt workspace member `1`,
  invalid workspace `2`, clean workspace `0`. Golden summary byte lengths and
  SHA-256 values are recorded in section 4. Closed stdout probes exited `2`
  with `GITHUB_OUTPUT` error status and the correction line; an inside
  workspace step summary path was refused with exit `2` and no file created.
