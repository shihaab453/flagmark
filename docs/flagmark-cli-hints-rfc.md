# FlagMark-facing CLI hint spelling RFC (Q25)

Status: proposed design gate. Draft for panel review. Design-only branch: no
production code, tests, manifests or public documentation pages are changed
here. Design acceptance is not implementation acceptance.

The code, test, documentation and fixture inventory below is written against `main` at
`eddaed20deff30219fc4f29b0f9d56c9e62324cc` (20 December 2026, the
current `origin/main` after the merged Q08, Q16, Q15, Q13, Q11, Q07 and Q06
work). The working branch is `docs/flagmark-cli-hints-rfc`, created from that
exact base SHA in an independent temporary clone.

Classification: **[DESIGN GATE] [SECURITY-ADJACENT]**. The proposal changes
human-facing hint text, and several affected hint lines interpolate
user-supplied paths, artifact IDs or other manifest identifiers (for example
`Next: runevidence validate {args.path}` and the missing-manifest hint
carrying `{path.parent}`). Even though no path resolution, containment,
redaction or interpolation semantics change, the design covers presentation
text next to those untrusted values, so the stricter classification applies.
Eligible panel for this design gate: Opus (direct route only, not the
Google-hosted fallback), Sol and DeepSeek. Neon and Gemini are excluded. Every
eligible seat must be attempted; an unavailable seat is recorded as
unavailable and is never treated as ACCEPT. No panel verdict is recorded on
this design draft.

## 1. Problem statement and evidence

The published FlagMark command has two explicit scopes:

- `flagmark experiment ...` delegates to the legacy `runevidence` CLI.
- `flagmark workspace ...` delegates to the legacy `rungraph` CLI.

`src/runevidence/flagmark_cli.py` is a thin in-process dispatcher. It changes
neither argv nor streams nor exit handling. As a result, human-readable output
shown after a `flagmark` invocation can still tell the user to run
`runevidence validate`, `runevidence rehash`, `runevidence migrate`,
`runevidence result edit` or another legacy spelling. The known examples were
recorded during the Celeste-RL dogfood pass:

- `flagmark experiment init` prints `Next: add results and evidence claims,
  then run:` followed by `  runevidence validate PATH`.
- `flagmark experiment validate` on a changed artifact prints a `hint:` line
  containing `` `runevidence rehash <folder> ARTIFACT_ID` ``.
- Write commands such as `add`, `result add` and `rescan` print
  `Next: runevidence validate PATH`.

Existing public notes already acknowledge this:

- `docs/tutorial-celeste-rl.md` lines 250 to 254 say that some human-readable
  write, check and footer messages still print legacy `runevidence` command
  names next to a `flagmark` invocation, and tell the reader to use the
  `flagmark experiment ...` form.
- `docs/migration-to-flagmark.md` lines 32 to 38 say that because the
  `flagmark` command delegates without rewriting text output, some messages
  still name the legacy form, and the hint text is preserved for compatibility
  with the legacy command.
- `README.md` line 50 shows the published `0.2.0a1` captured mismatch output
  with the legacy `runevidence rehash` hint, while the surrounding text uses
  `flagmark experiment rehash`.
- `docs/tensorboard-guide.md` lines 142 to 164 show a `flagmark experiment
  rescan` example followed by `Next: runevidence validate /lab/runs`.

These notes are accurate for the current tree, but they are a workaround for
naming friction rather than a fix. Q25 asks whether the FlagMark entry point
can present consistent FlagMark command spellings in human hint lines while
every legacy output remains byte-identical. This RFC proposes a bounded
presentation-only mechanism and records its exact inventory and compatibility
matrix.

## 2. Current dispatcher and entry-point behaviour

### 2.1 FlagMark wrapper

At `src/runevidence/flagmark_cli.py`:

- `main(argv)` reads `sys.argv[1:]` when `argv` is `None`; it installs a
  SIGPIPE default handler for the process entry point when available.
- It handles `--version` and `--help`/`-h` itself, then requires the first
  argument to be exactly `experiment` or `workspace`. Missing or unknown
  scopes print one line to stderr and return exit code 2.
- For `experiment`, it calls `runevidence.cli.main(args[1:])`.
- For `workspace`, it calls `runevidence.rungraph_cli.main(args[1:])`.
- Calls happen in the same Python process with the same `sys.stdout` and
  `sys.stderr` objects and the same inherited stdin. There is no subprocess,
  no redirection, no output capture and no environment change.
- The wrapper returns the delegated integer result. It catches
  `BrokenPipeError` and calls the delegated module's `_broken_pipe()`; it
  catches `SystemExit` and converts `None`, booleans, integers and string or
  other codes with `_exit_code()`. Exit-code meanings are `0` ok, `1` evidence
  problems or warnings under `--strict`, and `2` could not check.
- A string `SystemExit` is printed to stderr inside the `except` block, after
  the delegated `main` call has unwound.

### 2.2 Legacy entry points and pinned help

`src/runevidence/cli.py` builds an `argparse` parser with `prog="runevidence"`;
`src/runevidence/rungraph_cli.py` builds one with `prog="rungraph"`. The
existing `tests/test_flagmark_cli.py` pins scope help delegation unchanged:
`flagmark experiment --help` must byte-match `runevidence --help`, including
`usage: runevidence`, and `flagmark workspace --help` must byte-match
`rungraph --help`, including `usage: rungraph`. Those help and usage texts are
out of scope in this RFC and stay byte-identical.

`flagmark --help` is the wrapper's own text. It currently says:

```text
Scopes:
  experiment    Delegate to the runevidence CLI, unchanged.
  workspace     Delegate to the rungraph CLI, unchanged.
```

If the mechanism below is implemented, the word `unchanged` becomes slightly
misleading for human hint text. Section 6 records this as a small optional
public help wording decision; it is not required by the hint mechanism.

### 2.3 Machine-readable and persisted surfaces

These are invariants for the proposal:

- JSON format discriminators stay unchanged: all `runevidence-*-v1` values,
  all `rungraph-*` values including the dynamic `f"rungraph-{command}"`
  values, `rungraph-workspace`, `runevidence-directory-v1` and all fingerprint
  format labels.
- Manifest and workspace filenames and keys stay unchanged:
  `runevidence.json`, `runevidence.json.bak`, `.bak.N`, `rungraph.json`,
  schema `$id` URNs and all frozen schema bytes.
- For every command, FlagMark JSON bytes are proposed to remain byte-identical
  to legacy JSON bytes. That includes finding `hint` fields, report `note`
  fields and error envelopes. Only human text rendering changes under
  FlagMark.
- Legacy `runevidence` and legacy `rungraph` stdout, stderr, exit codes and
  disk effects remain byte-identical to the base tree.

## 3. Complete current inventory

The inventory below was obtained by source search over `src/runevidence`,
`docs`, `tests`, `examples` and by running the current entry points on
disposable fixtures under `/tmp/opencode/q25` (Appendix A). Strings are
grouped by output role. All line numbers are at the base SHA above.

### 3.1 Strings already using FlagMark spelling on both entry points

These exist today and are printed identically by legacy and FlagMark
invocations. They must not be changed by Q25, because legacy byte parity is
required and the public docs already record the author-batch form.

1. `src/runevidence/cli.py:1638`, `cmd_author_batch` text success line:
   `Next: flagmark experiment validate {args.path}`. Pinned by
   `tests/test_batch_authoring.py:116` and `docs/authoring-files.md:448`.
   Legacy `runevidence author-batch` therefore already prints one FlagMark
   command name. Q25 preserves this exact legacy output rather than silently
   changing it back.
2. `src/runevidence/run_assurance_gate.py:80`, human text footer
   `_FOOTER`:
   `Read-only assurance policy gate. Exit 1 means a requested policy or manifest integrity requirement failed, not that the experiment is scientifically false. Run 'flagmark experiment validate' separately.`
   This footer is text-only; the assurance-gate JSON uses the separate `_NOTE`
   at line 68, which names no command. Parity is pinned by
   `tests/test_assurance_gate.py`.

### 3.2 Human `Next:` and write-output lines

These are in `src/runevidence/cli.py`; none enters a JSON document.

| Site | Command(s) reaching it | Current exact human line(s) | JSON role |
| --- | --- | --- | --- |
| `cli.py:1486` `_author_manifest` | `result add/edit/remove`, `evidence add/edit/remove`, `artifact edit/remove`, `relationship add/remove`; text non-dry-run success | `Wrote {loaded.path}` then `Next: runevidence validate {args.path}` | JSON branch at lines 1483 to 1484 emits `runevidence-authoring-v1`; no Next line |
| `cli.py:1638` `cmd_author_batch` | `author-batch`; text success | `Wrote {loaded.path}`, `Saved the previous manifest to {backup}`, `Next: flagmark experiment validate {args.path}` | Already FlagMark; JSON branch separate |
| `cli.py:2208` `_rescan_text` | `rescan` text report when orphaned or not-found artifacts exist | `Next: if a file was renamed, retarget any claim that cites the old result with evidence edit, then remove the old artifact with artifact remove --with-results. If it was deleted, remove the old artifact the same way.` | Text report only; names subcommands without a binary token |
| `cli.py:2581` `cmd_rescan` | `rescan` text no-op | `The manifest is unchanged and no backup was made` then `Next: runevidence validate {args.path}` | JSON branch separate |
| `cli.py:2655` `cmd_rescan` | `rescan` text write | `Wrote {out}` then `Next: runevidence validate {args.path}` | JSON branch separate |
| `cli.py:3110-3111` `_init_under_lock` caller text | `init` text success | `Next: add results and evidence claims, then run:` then `  runevidence validate {args.path}` | `init` has no `--json` |
| `cli.py:3536` `_finish_edit` | `rehash` (including `--refresh-locators`), `add`; text write success | `Wrote {loaded.path}` then `Next: runevidence validate {args.path}` | `rehash` and `add` have no `--json` |
| `cli.py:3792` `_print_directory_result` | `add --directory`, `rehash --directory`; text write success | `Next: runevidence validate {args.path} --directory-artifacts` | Directory authoring is text-only |
| `cli.py:2199-2212` | `rescan` text report | The `Next:` line above is the only binary-free hint; no `runevidence` token | Text only |
| `cli.py:1677,1685` | `artifact` argument refusals | `ERROR: --with-results is only valid with artifact remove` and `ERROR: artifact remove needs a non-empty --id` | Text branch and JSON branch share the same `error` string in JSON |

`capture` prints no command hint (`Recorded ... and an environment snapshot for
RUN_ID.`); `claim-correct` previews or applies without a legacy command hint;
`claim-review` and `assurance` human footers also name no legacy command. Those
were verified by running them on the disposable generic fixture (Appendix A).

### 3.3 Finding hints shared by human text and JSON

Finding hints are stored in `Finding.hint` (`src/runevidence/findings.py:88`).
`src/runevidence/report.py:16-21` prints them in human output, while
`to_json()` at `report.py:151-168` serializes every finding with
`model_dump(mode="json")`, so the same `hint` string is a JSON field in
`validate --json` and `inspect --json`. The FlagMark display spelling must
therefore not mutate `Finding.hint` for JSON output.

Exact command-bearing hints in this shared surface:

1. `src/runevidence/manifest.py:411` (missing manifest finding, text and JSON):
   before: `Create one with: runevidence init {path.parent}`
   proposed FlagMark human text: `Create one with: flagmark experiment init {path.parent}`
   JSON `hint`: unchanged legacy string.
2. `src/runevidence/checks/files.py:1372-1376` (refreshable structured-locator
   `hash-mismatch`):
   before: `This artifact feeds recorded values read through a structured locator. If every recorded TensorBoard locator still matches, refresh the bytes with \`runevidence rehash <folder> {art.id} --refresh-locators\`; otherwise restore the original file.`
   proposed FlagMark human text replaces the backticked command with
   `\`flagmark experiment rehash <folder> {art.id} --refresh-locators\``;
   JSON `hint` unchanged.
3. `src/runevidence/checks/files.py:1379-1381` (non-refreshable
   structured-locator `hash-mismatch`):
   before: `This artifact feeds recorded values read through a structured locator, so \`runevidence rehash\` cannot accept its bytes. Restore the original file, or regenerate the manifest with the adapter that produced it.`
   proposed FlagMark human text replaces `\`runevidence rehash\`` with
   `\`flagmark experiment rehash\``; JSON `hint` unchanged.
4. `src/runevidence/checks/files.py:1384-1385` (targeted structured branch
   plain `hash-mismatch`):
   before: `If the change is intended, accept it with \`runevidence rehash <folder> {art.id}\`; otherwise restore the original file.`
   proposed FlagMark human text replaces the backticked command with
   `\`flagmark experiment rehash <folder> {art.id}\``; JSON `hint` unchanged.
5. `src/runevidence/checks/files.py:1427-1428` (`no-digest` warning):
   before: `Record it with \`runevidence rehash <folder> {art.id}\` (or "sha256": "{digest}"); if its bytes change on every rerun, add --volatile`
   proposed FlagMark human text replaces the backticked command with
   `\`flagmark experiment rehash <folder> {art.id}\``; JSON `hint` unchanged.
6. `src/runevidence/checks/files.py:1448-1449` (non-structured
   `hash-mismatch`):
   before: `If the change is intended, accept it with \`runevidence rehash <folder> {art.id}\`; otherwise restore the original file.`
   proposed FlagMark human text replaces the backticked command with
   `\`flagmark experiment rehash <folder> {art.id}\``; JSON `hint` unchanged.
7. `src/runevidence/checks/files.py:59-64` `RESCAN_RECOVERY_HINT` (used at
   line 1082 for a missing rescan-readable artifact):
   `If this file was renamed, run rescan to add the new file, retarget any claim that cites the old result with evidence edit, then remove the old artifact with artifact remove --with-results. If it was deleted, remove the old artifact the same way.`
   No `runevidence` or `rungraph` binary token is present; see section 4.4 for
   the scope-clarity decision.
8. `src/runevidence/checks/files.py:949, 995, 1019, 1072, 1086, 1088, 1132,
   1186, 1211, 1220, 1249, 1268, 1372...` other hints contain paths, IDs,
   relocated names or flags (for example `Store it relative ...`, `A file
   matching it exists at {relocated!r}`, `Use the exact on-disk spelling
   {actual!r}`, `Point the result at a JSON file artifact, or drop the
   locator.`). They contain no legacy command name and stay unchanged.
   `checks/results.py:85,98` profile hints and `checks/graph.py` hints likewise
   contain no command names.

`checks/__init__.py:309-311` appends a summary note to an existing
`hash_mismatch` hint via `model_copy(update={"hint": ...})`. The implementation
sketch must handle that appended note for any display-only FlagMark hint; see
section 5.4.

### 3.4 Human-only report footers and notes

These strings appear in text formats only. The corresponding JSON report uses
separate `note` fields (listed in section 3.5) that must stay byte-identical.

| Source | Command / text formatter | Exact current human footer |
| --- | --- | --- |
| `run_compare.py:367` | `compare` | `\nNo artifact files were opened or checked. Run 'runevidence validate' separately before trusting recorded values.` |
| `run_claim.py:191` | `claim` | `Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.` |
| `run_impact.py:138` | `impact` | `Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.` |
| `run_impact_diff.py:280` | `impact-diff` | `Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.` |
| `run_lineage.py:236` | `lineage` | `Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.` |
| `run_coverage.py:140` | `coverage` | `Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.` |
| `run_coverage_diff.py:133` | `coverage-diff` | `Recorded structural review flags only. Run 'runevidence validate' separately.` |
| `run_review_diff.py:140` | `review-diff` | `Recorded review suggestions only. Run 'runevidence validate' separately.` |
| `run_review_gate.py:20` | `review-gate` | `Recorded review policy only. Run 'runevidence validate' separately.` |
| `run_coverage_gate.py:20` | `coverage-gate` | `Recorded structural review policy only. Run 'runevidence validate' separately.` |
| `run_matrix.py:191` | `matrix` text | `Recorded values only. Run 'runevidence validate' separately to check artifact evidence.` |
| `run_leaderboard.py:144` | `leaderboard` text | `Recorded values only. Run 'runevidence validate' separately before relying on artifact evidence.` |
| `run_details.py:261` | `run` details text | `Recorded associations only. Run 'runevidence validate' separately before trusting the evidence.` |
| `run_fingerprint.py:212` | `fingerprint` and both sides of `fingerprint-compare` text view | `Recorded assertions only, not artifact/file integrity. Run 'runevidence validate' separately.` |
| `cli.py:1006-1017` | `fingerprint-compare` text note (shared variable also put into JSON before split) | `Equality of recorded manifest assertions under the same fingerprint v1 format only. No artifact contents were checked, and this is not scientific validation. Run 'runevidence validate' separately.` (and the v2 spelling of the same sentence) |
| `run_assurance_gate.py:77-81` | `assurance-gate` text | Already FlagMark: `... Run 'flagmark experiment validate' separately.` |

In each of the first fifteen rows the proposed FlagMark human text changes
only the command token to `flagmark experiment validate` (and the fingerprint
v1/v2 note changes only the same token in text). The JSON `note` fields remain
the current legacy strings.

`docs/cli-reference.md:363` also describes the report footer behaviour in
prose (`run \`runevidence validate\` separately`); that is command
documentation, not CLI output, and is left as a separate documentation choice.
Existing docs contract tests check the pages named in section 3.7.

### 3.5 JSON-only strings that must not change

The following command-bearing `note` strings are serialized into JSON. The
proposal leaves them byte-identical on both entry points, even when the
matching human footer is re-rendered:

- `run_impact.py:115-122`
- `run_impact_diff.py:255-263`
- `run_lineage.py:210-216`
- `run_coverage.py:118-124`
- `run_coverage_diff.py:108-115`
- `run_review_diff.py:115-124`
- `run_coverage_gate.py:68-75`
- `run_fingerprint.py:187-197`
- `run_fingerprint_v2.py:55-69` (`_RESULT_NOTE` and `_COMPARISON_NOTE`)
- `cli.py:1006-1022` (`fingerprint-compare` JSON `comparison.note`)
- `report.py:151-168` finding `hint` fields
- JSON error envelopes in `_MIGRATE_ERROR_FORMAT` and
  `_CONDITIONS_ERROR_FORMAT` (they carry closed codes, not the text tables)
- all workspace JSON documents produced by `workspace_consumers.py` and
  `rungraph_cli.py` (`rungraph-*` formats).

The existing JSON parity tests compare legacy and FlagMark JSON bytes; this
RFC keeps all of those comparisons valid.

### 3.6 Human-only error and refusal texts naming commands

These are printed in text mode only and are not in a JSON payload (except the
two artifact argument errors noted in section 3.2, which repeat their message
in the authoring JSON error). They also need FlagMark rendering if the
human-hint contract is to be complete.

1. `src/runevidence/edit.py:782-786` (`rehash --refresh-locators` scalar
   mismatch):
   before: `Cannot refresh result {result.id!r} ({display_recorded_name(result.name)}): {text}. Record the intended value with 'runevidence result edit' first.`
   after FlagMark human text: same sentence with `'flagmark experiment result edit'`.
2. `src/runevidence/edit.py:787-790` (unknown refresh mismatch):
   before: `Cannot refresh result {result.id!r}: recorded value does not match the current locator. Record the intended value with 'runevidence result edit' first.`
   after FlagMark human text replaces the quoted command with
   `'flagmark experiment result edit'`.
3. `src/runevidence/edit.py:915-919` (refresh type mismatch):
   before: `Cannot refresh result {result.id!r}: the recorded value is not a TensorBoard {label}. Fix it with 'runevidence result edit' first.`
   after FlagMark human text replaces the quoted command with
   `'flagmark experiment result edit'`.
4. `src/runevidence/edit.py:1099-1102` (`add` duplicate tracked file):
   before: `{rel} is already tracked as {id!r}. To accept a change to it, use: runevidence rehash <folder> {id}`
   after FlagMark human text: `... use: flagmark experiment rehash <folder> {id}`.
5. `src/runevidence/directory_publication.py:217-224` `_PHASE_SUFFIX`
   `at-replace`:
   before: `The manifest may have been replaced; run runevidence validate with --directory-artifacts.`
   after FlagMark human text: `The manifest may have been replaced; run flagmark experiment validate with --directory-artifacts.`
6. `src/runevidence/directory_publication.py:226-238`
   `_INTERNAL_PHASE_TEXT` `at-replace`:
   before: `ERROR (INTERNAL_ERROR): the directory update failed internally after the manifest may have been replaced. Run runevidence validate PATH --directory-artifacts.`
   after FlagMark human text: same with `Run flagmark experiment validate PATH --directory-artifacts.`
7. `src/runevidence/cli.py:2693-2760` ten `INIT_*_REFUSAL` constants. All are
   printed by `_init_under_lock` at lines 2849-2869. Schema 0.2, 0.3 and 0.4
   use `then runevidence migrate --to X`; schema 0.5 through 0.11 use
   `then run runevidence migrate PATH --to X (unless the adapter writes X
   itself)`. Under FlagMark only the command token becomes
   `flagmark experiment migrate` (for example `then run flagmark experiment
   migrate PATH --to 0.5 (unless the adapter writes 0.5 itself)`). Schema
   0.4 example captured in Appendix A. Tests pin versions 0.4 and 0.5 in
   `tests/test_init_backups.py:445` and `tests/test_migrate_0_5.py:38,44,50,56`.
8. `src/runevidence/cli.py:3276-3280` `_CONDITIONS_ERROR_TEXT`
   `UNSUPPORTED_VERSION` (printed text mode; JSON envelope carries only the
   code):
   before: `ERROR (UNSUPPORTED_VERSION): the conditions command requires an explicit schema 0.2 or later manifest. A schema 0.1 manifest can be migrated with runevidence migrate PATH --to 0.2. Nothing was written.`
   after FlagMark human text: `... migrated with flagmark experiment migrate PATH --to 0.2. Nothing was written.`
   Pinned by `tests/test_cli_conditions.py:698` and
   `tests/test_migrate_0_5.py:44,50,56`.
9. `src/runevidence/directory_authoring.py:166-169` contains the internal
   `DirectoryAuthoringError` message `Artifact {id!r} is a file; re-record
   files with runevidence rehash.`. Running `flagmark experiment rehash PATH
   tuned-metrics --directory` on a file artifact prints the generic
   `ERROR (NOT_A_DIRECTORY_ARTIFACT): the artifact is not a directory
   artifact. Nothing was written.` refusal instead (verified in Appendix A);
   no test pins the internal text. It is recorded for completeness and needs
   no CLI change unless it later becomes user-visible.

Complete explicit-binary inventory: every user-visible human output occurrence
of an explicit legacy binary command token (`runevidence ...` or `rungraph ...`)
is enumerated in sections 3.2 to 3.6 and re-rendered under FlagMark. The only
remaining explicit legacy token in a producer string outside those paths is the
internal, currently unprinted `DirectoryAuthoringError` message in item 9,
which is intentionally unchanged unless it becomes user-visible. JSON-only
strings stay canonical as listed in section 3.5. Binary-free subcommand phrases
remain unchanged as stated in section 4.4.

Binary-free or subcommand-only error strings exist too:
`_MIGRATE_ERROR_TEXT["INVALID_ARGUMENTS"]` at `cli.py:3122-3125` says
`Use: migrate PATH --to VERSION (for example, migrate . --to 0.3).`;
`cli.py:2208-2211` and `checks/files.py:59-64` say `evidence edit` and
`artifact remove --with-results`; `cli.py:1677,1685` say `artifact remove`;
`authoring.py:260` says `use 'add' or 'rehash'`. Section 4.4 records the
decision to leave these unchanged in the minimal implementation and asks the
panel whether a separate scope-qualification pass is wanted.

### 3.7 Workspace entry points and human hints

No human text output in `src/runevidence/rungraph_cli.py`,
`src/runevidence/workspace.py` or `src/runevidence/workspace_consumers.py`
contains a `runevidence` or `rungraph` command hint. Searches for `Next:`,
`runevidence ` commands and `rungraph ` commands found only help/usage and
JSON format labels. Current workspace text output (`discover`, `init`,
`validate`, `graph --format dot`, `report`, `impact`, `compare`, `matrix
--text`, `runs`, `stats`, `leaderboard`, db routes) emits counts, labels,
paths and status lines without command hints. `rungraph --help` and
`flagmark workspace --help` contain `usage: rungraph` and the description
`Offline workspace composition over RunEvidence manifests.`; scope help is
pinned byte-identical by `tests/test_flagmark_cli.py` and stays unchanged.

Workspace JSON (`rungraph-*`) embeds member findings from the shared core, but
the current report shape records only `code`, `severity`, `subject`, `path` and
`message`; it omits the finding `hint` entirely. No workspace JSON or text
output therefore renders a finding `hint` today, and workspace JSON remains
byte-identical between legacy and FlagMark entry points. If a future workspace
text view reuses `report.format_finding`, the same context helper would render
`flagmark experiment ...` for a `runevidence` command hint and `flagmark
workspace ...` for a `rungraph` command hint, preserving scope clarity.

### 3.8 Tests, goldens and documentation that pin current strings

Legacy output tests and goldens (must remain unchanged; not edited for
FlagMark output):

- Exact string pins found by search across `tests` (29 matching lines in 18
  files):
  `tests/test_batch_authoring.py:116` (existing FlagMark author-batch Next),
  `tests/test_cli_claim_coverage_diff.py:243`,
  `tests/test_cli_claim_coverage_gate.py:151`,
  `tests/test_cli_claim_coverage.py:194`,
  `tests/test_cli_claim_details.py:237`,
  `tests/test_cli_claim_review_diff.py:205`,
  `tests/test_cli_claim_review_gate.py:252`,
  `tests/test_cli_conditions.py:698`,
  `tests/test_cli_directory_authoring.py:64,209`,
  `tests/test_cli_fingerprint_v2_fail_closed.py:465,471`,
  `tests/test_cli_migrate.py:684` (usage line),
  `tests/test_cli_writer_admission.py:1479,1491` (Next lines),
  `tests/test_edit.py:509`,
  `tests/test_init_backups.py:445`,
  `tests/test_locator_tensorboard.py:420`,
  `tests/test_migrate_0_5.py:38,44,50,56`,
  `tests/test_refresh_locators.py:782,831,836,1188,1228`,
  `tests/test_rescan_cli.py:159,550`.
- Tests that pin all FlagMark/legacy parity today:
  `tests/test_flagmark_cli.py` (`_assert_equivalent` lines 141-160 for
  validate/workspace/init cases, `test_scope_help_delegates_unchanged` lines
  406-417, closed-stdout tests lines 420-514, string `SystemExit` cases lines
  516-562 and legacy behaviour lines 564-592);
  `tests/test_authoring.py:236-255` `_run_both_routes` (used for authoring
  refusals);
  `tests/test_batch_authoring.py:807-825` and
  `tests/test_batch_csv_locators.py:249-265`,
  `tests/test_batch_jsonl_locators.py:222-240` (author-batch parity, already
  FlagMark Next on both routes);
  `tests/test_claim_correct.py:675-710` (`claim-correct` preview/apply parity;
  no legacy command hint in output);
  `tests/test_cli_migrate.py:104-112,430,445` (migrate parity; no legacy
  command name in success/refusal used there);
  `tests/test_assurance_gate.py:1288-1345` (assurance-gate parity, already
  FlagMark footer and JSON parity);
  `tests/test_workspace_latest.py:339-355`,
  `tests/test_matrix_cell_streamed.py:519-534,1668-1680`,
  `tests/test_runs_metadata_streamed.py:496-563`,
  `tests/test_runs_text_streamed.py:449-468,528-546` (workspace and runs raw
  byte parity; no command hint change expected).
- Existing docs contract tests in `tests/test_docs_contract.py` pin README
  matching output lines, CLI reference route names, links and anchors; the
  public-text checker `scripts/check_public_text.py` checks em dashes, HTML
  comments and co-author trailers. `tests/test_repo_hygiene.py` and schema
  freeze tests pin files and frozen schemas.

Documentation pages that describe or display hints and would need review in an
implementation PR (this design branch changes only this RFC):

- `docs/migration-to-flagmark.md:32-38` (current-facing explanation of legacy
  hint preservation; must be rewritten if human hints change under FlagMark,
  while still stating that legacy output is preserved).
- `docs/tutorial-celeste-rl.md:250-254` (current-facing workaround note;
  should either be removed/replaced with the new behaviour or narrowed to
  legacy output).
- `README.md:35-53` (shows output captured from published `0.2.0a1`, which
  legitimately contains the old hint; keep the version capture honest or add
  a version note rather than silently rewriting history).
- `docs/tensorboard-guide.md:142-164` (FlagMark `rescan` example followed by
  legacy `Next:` line; update example to the FlagMark spelling in the
  implementation docs change).
- `docs/authoring-files.md:448` (already states the author-batch FlagMark
  `Next:` line; no change needed).
- `docs/cli-reference.md:363,809` and historical `-rfc.md` captures under
  `docs/` (category C historical records stay untouched; current reference
  prose can be reviewed separately).

## 4. Presentation mechanism decision

### 4.1 Options evaluated

1. **Docs-only only (no executable change).** The current notes in
   `docs/migration-to-flagmark.md` and `docs/tutorial-celeste-rl.md` already
   explain the mismatch. This is the safest possible option and remains the
   fallback if implementation is rejected. It leaves the user-visible
   friction in `flagmark experiment init`, `validate` and write commands
   unresolved, so it is not preferred when a bounded presentation mechanism
   exists.
2. **Rewrite assembled stdout in `flagmark_cli`.** Rejected. It cannot
   reliably distinguish human text from JSON or JSON errors without parsing
   every output shape; it would require buffering streamed/bounded output and
   would break or complicate broken-pipe and large-output paths; and a string
   replacement would also alter `runevidence.json` filenames, user paths or
   IDs containing command-like text. This is exactly the global replacement
   risk to avoid.
3. **Environment variable set by the FlagMark wrapper and read by producers.**
   Rejected. It leaks to child processes, can be set by external callers and
   makes tests order/environment dependent. No existing environment signal is
   needed because the wrapper runs the legacy `main` in the same process.
4. **Change producer strings directly to FlagMark spelling.** Rejected. It
   would change legacy `runevidence`/`rungraph` output and break every legacy
   golden and the compatibility promise.
5. **In-process invocation context plus explicit human-text templates
   (proposed).** A small internal helper stores a `ContextVar` set only while
   `flagmark_cli.main` is delegating. Human text templates call a command
   spelling helper; JSON, persistence and legacy default paths keep the
   canonical legacy strings. This is bounded, testable, does not touch paths,
   argv, streams, signals, subprocesses, schemas or stored documents, and
   leaves all legacy bytes unchanged by default.

### 4.2 Invocation context signal

Proposed new internal module, for example
`src/runevidence/_invocation_text.py` (internal, not exported in
`runevidence/__init__.py`, no new dependency):

- `ContextVar[Optional[Literal["experiment", "workspace"]]]` with default
  `None`.
- A context manager (for example `flagmark_invocation(scope)`) that sets the
  context for the delegated call and resets it with `ContextVar.reset(token)`
  in `finally`, including on exceptions, `SystemExit` and `BrokenPipeError`.
  Command paths are single-threaded: a raw `threading.Thread` starts with the
  default context and falls back to the legacy spelling; any future threaded
  output would need an explicit context copy.
- `cli_command(family, suffix)`:
  - With context `None` (legacy default): returns
    `f"{family} {suffix}"`, byte-for-byte the current spelling.
  - With FlagMark context active: `family == "runevidence"` returns
    `f"flagmark experiment {suffix}"`; `family == "rungraph"` returns
    `f"flagmark workspace {suffix}"`.
- The family mapping is independent of the scope argument. A
  `runevidence` command hint always renders `flagmark experiment ...`, which
  is the only valid invocation, even if a workspace command ever renders a
  shared experiment hint. A `rungraph` hint renders `flagmark workspace ...`.
  No bare `flagmark ...` form is ever generated.

In `src/runevidence/flagmark_cli.py`, `main` selects the delegated module and
wraps only `module.main(args[1:])` in `flagmark_invocation(scope)`. The
existing `BrokenPipeError` and `SystemExit` handling remains around the call
unchanged, and the helper resets before returning to legacy callers in the
same interpreter. No argv list element is added or removed, no stream is
replaced and no exit code changes.

### 4.3 Human-only rendering rules

- Apply `cli_command` only where text is built for human output: the `Next:`
  lines in section 3.2, the report footers in section 3.4, the error texts in
  section 3.6 and the display variant of shared Finding hints in section 3.3.
- Never apply `cli_command` to persisted documents, JSON `format` or `note`
  fields, JSON error envelopes, manifest paths, schema `$id` values or
  filenames.
- For `fingerprint-compare`, build the canonical legacy note once for the
  JSON payload and a separate rendered note for the text branch. Do not
  mutate the payload after building it.
- For `Finding.hint`, keep the existing canonical legacy string in
  `Finding.hint` for JSON serialization. Add a text-only display companion
  (for example an excluded Pydantic field or private attribute populated
  alongside command-bearing hints) and have `report.format_finding` and the
  load-reporter text branch in `cli.py:183-184` consult it only when FlagMark
  context is active. The implementation must cover the
  `checks/__init__.py:309-311` `model_copy` hint append for affected
  `hash_mismatch` findings and audit the other `model_copy(update={"hint":
  ...})` sites (all currently use command-free hints).

### 4.4 Scope clarity and subcommand-only phrases

The proposed minimal rule rewrites only explicit legacy command names
(`runevidence ...` to `flagmark experiment ...`, `rungraph ...` to
`flagmark workspace ...`). It does not guess or rewrite bare subcommand
phrases such as `evidence edit`, `artifact remove --with-results`,
`migrate PATH --to VERSION`, `add` or `rehash`. Those phrases do not name the
legacy binary and are already present in current FlagMark output; changing
them would expand the public text diff and require new templates beyond the
naming fix.

Recommended initial scope: leave those subcommand-only phrases unchanged and
record them as a follow-up UX question. If the panel wants complete scope
qualification, the same helper can supply `flagmark experiment ...` for
`RESCAN_RECOVERY_HINT`, `_rescan_text` orphaned hints, `_MIGRATE_ERROR_TEXT
["INVALID_ARGUMENTS"]` and the `artifact remove` refusal messages, with exact
tests and the same JSON canonical rule. That is an explicit option, not a
hidden part of the minimal mechanism.

### 4.5 Why the proposed mechanism is justified

- The mechanism is small: one context module, one dispatcher wrapper change,
  explicit edits to the enumerated human-only sites, one display companion
  path for shared finding hints, and focused tests. No schema, database,
  lock, adapter, scanner or writer code changes.
- It preserves all legacy bytes by default because the context is absent for
  legacy calls; it preserves all JSON bytes because canonical strings stay in
  data models and JSON branches.
- It avoids global output rewriting, so untrusted paths and IDs are not
  re-parsed or substituted.
- It demonstrably resolves the known Celeste-RL and README friction and
  removes the need for the tutorial/migration-guide workaround note after
  implementation.
- If the implementation proves invasive or a golden/JSON/path parity failure
  appears, the design explicitly falls back to the existing docs-only note
  and marks implementation NOT JUSTIFIED/SKIP rather than weakening parity.

## 5. Compatibility and golden matrix

| Entry point | Human text hints | Human text non-hint bytes | stdout/stderr streams and exit | JSON bytes | Help/usage | Disk/manifest |
| --- | --- | --- | --- | --- | --- | --- |
| `runevidence ...` (legacy) | Byte-identical to base: every legacy string in sections 3.2 to 3.6 unchanged | Unchanged | Unchanged | Unchanged | Unchanged (`usage: runevidence`) | Unchanged |
| `rungraph ...` (legacy) | No human command hints; unchanged | Unchanged | Unchanged | Unchanged | Unchanged (`usage: rungraph`) | Unchanged |
| `flagmark experiment ...` | Only enumerated hint substrings change to `flagmark experiment ...`; all other bytes unchanged | Unchanged except bounded human formatters: their prefix budget uses the rendered footer length, so the 8-character-longer FlagMark footer truncates a near-cap prefix earlier while keeping the 16,384-character cap and the full footer | Unchanged; same return codes and broken-pipe behaviour | Byte-identical to legacy for every command, including finding `hint` and report `note` fields | Scope `--help` byte-identical to legacy; wrapper `flagmark --help` scope lines now say human hints use FlagMark spellings | Unchanged except existing normal write effects; `runevidence.json` keys unchanged |
| `flagmark workspace ...` | Currently no human command hints; output byte-identical to `rungraph` | Unchanged | Unchanged | Byte-identical to `rungraph` | Byte-identical to `rungraph` scope help | Unchanged; `rungraph.json` keys unchanged |

Additional invariants:

- JSON format discriminators and all frozen manifest schema bytes stay
  unchanged.
- Existing already-FlagMark strings (author-batch Next line and
  assurance-gate footer) stay unchanged on both entry points; legacy output
  is not "fixed" where it already differs.
- `flagmark --version` and wrapper scope errors are unchanged.
- Broken pipe/SIGPIPE tests in `tests/test_flagmark_cli.py` remain green;
  closed stdout fd fallback and string `SystemExit` paths are unchanged.
- No new ambiguity is introduced between experiment and workspace: command
  family determines scope, and no combined command or bare FlagMark form is
  invented.

Performance and security notes:

- A `ContextVar` read costs a small constant lookup per human hint; no data
  is copied, buffered or re-parsed. No extra I/O, process, lock or network
  operation occurs.
- Each rewritten command adds exactly eight characters in the current
  strings (`runevidence ` 12 chars to `flagmark experiment ` 20 chars; a
  `rungraph` hint would add ten). Existing bounded text formatters compute
  their prefix budget from the actual footer length, so output stays within
  the same caps; tests for those caps should derive expected length from the
  selected footer rather than a hard-coded legacy length.
- No untrusted path or ID is interpolated differently. The command text is a
  fixed literal chosen by template; `{path}`, `{path.parent}`, `{art.id}` and
  `{rel}` remain interpolated by the existing expressions at the same points.
  Prototype checks with adversarial paths containing spaces and the literal
  text `runevidence validate` preserve the path verbatim (Appendix A).

## 6. Exact before/after examples and implementation impact

### 6.1 Known examples

1. `init` next step.
   Before (both entry points today, captured):
   ```text
   Wrote /tmp/flagmark-example/runevidence.json
     1 runs, 2 artifacts, 0 results (adapter: generic)
   Next: add results and evidence claims, then run:
     runevidence validate /tmp/flagmark-example
   ```
   After FlagMark human output (legacy unchanged):
   ```text
   Wrote /tmp/flagmark-example/runevidence.json
     1 runs, 2 artifacts, 0 results (adapter: generic)
   Next: add results and evidence claims, then run:
     flagmark experiment validate /tmp/flagmark-example
   ```
2. Mismatch finding hint from `flagmark experiment validate` on the changed
   `tuned-metrics` fixture.
   Before (and legacy after):
   ```text
         hint: If the change is intended, accept it with `runevidence rehash <folder> tuned-metrics`; otherwise restore the original file.
   ```
   After FlagMark human text:
   ```text
         hint: If the change is intended, accept it with `flagmark experiment rehash <folder> tuned-metrics`; otherwise restore the original file.
   ```
   The JSON finding remains:
   ```json
   "hint": "If the change is intended, accept it with `runevidence rehash <folder> tuned-metrics`; otherwise restore the original file."
   ```
   The refreshable and structured variants change only the command token:
   `runevidence rehash` to `flagmark experiment rehash`, and
   `` `runevidence rehash <folder> {art.id} --refresh-locators` `` to
   `` `flagmark experiment rehash <folder> {art.id} --refresh-locators` ``.
3. `rehash` write next step.
   Before (both):
   ```text
   Wrote /tmp/flagmark-example/runevidence.json
   Next: runevidence validate /tmp/flagmark-example
   ```
   After FlagMark:
   ```text
   Wrote /tmp/flagmark-example/runevidence.json
   Next: flagmark experiment validate /tmp/flagmark-example
   ```
4. `author-batch` next step. Already on both entry points:
   ```text
   Next: flagmark experiment validate /tmp/opencode/q25/batch-flag
   ```
   No change to either entry point (legacy parity keeps this existing
   inconsistency).
5. `rescan` write next step. Before:
   ```text
   Wrote /tmp/flagmark-example/runevidence.json
   Next: runevidence validate /tmp/flagmark-example
   ```
   After FlagMark: the same two lines with `Next: flagmark experiment
   validate /tmp/flagmark-example`. No-op rescan changes only its Next line to
   the same FlagMark spelling.
6. `conditions` schema 0.1 refusal. Before:
   ```text
   ERROR (UNSUPPORTED_VERSION): the conditions command requires an explicit schema 0.2 or later manifest. A schema 0.1 manifest can be migrated with runevidence migrate PATH --to 0.2. Nothing was written.
   ```
   After FlagMark: `... with flagmark experiment migrate PATH --to 0.2. Nothing
   was written.`
7. `init --force` on a schema 0.4 manifest. Before:
   ```text
   ERROR: the existing manifest declares schema 0.4. init --force would regenerate it as schema 0.1 and cannot carry over first-class values or locators. Nothing was written. Move the manifest aside, run init, then runevidence migrate --to 0.4 and reapply the first-class values and locators.
   ```
   After FlagMark: the same line with `then flagmark experiment migrate --to
   0.4`.
8. `claim-correct`, `claim-review` and `assurance`: current human output has
   no legacy command name. Captured text includes `Evidence verification: not
   performed. Scientific validity: not evaluated.` for claim-correct preview,
   `Recorded consistency and heuristic claim-text hints only; no prose was
   rewritten and scientific validity was not evaluated.` for claim-review,
   and `Read-only assurance report. ...` for assurance. No before/after
   string change is proposed for them.
9. `assurance-gate`: footer already contains `Run 'flagmark experiment
   validate' separately.`; unchanged on both entry points.
10. Report footers: every row in section 3.4 changes only the quoted command
    token in FlagMark human text, for example
    `Recorded assertions only. Run 'runevidence validate' separately before
    trusting evidence.` becomes `Recorded assertions only. Run 'flagmark
    experiment validate' separately before trusting evidence.` The matching
    JSON `note` field stays the legacy sentence.
11. `fingerprint-compare` text view. Before the final note line:
    ```text
    Equality of recorded manifest assertions under the same fingerprint v1 format only. No artifact contents were checked, and this is not scientific validation. Run 'runevidence validate' separately.
    ```
    After FlagMark text:
    ```text
    Equality of recorded manifest assertions under the same fingerprint v1 format only. No artifact contents were checked, and this is not scientific validation. Run 'flagmark experiment validate' separately.
    ```
    The JSON `comparison.note` remains the legacy sentence. The fingerprint
    text footer (`Recorded assertions only, not artifact/file integrity. Run
    'runevidence validate' separately.`) changes to the FlagMark spelling in
    text only while the JSON `note` remains canonical.
12. `workspace` text output: no hint lines today. For example
    `flagmark workspace validate examples/workspace-study` prints the member
    counts, claim labels and `OK: exit 0`, byte-identical to `rungraph
    validate`.
13. Directory publication at-replace refusal suffix:
    `The manifest may have been replaced; run runevidence validate with
    --directory-artifacts.` becomes `... run flagmark experiment validate
    with --directory-artifacts.` in FlagMark text; the internal phase line
    changes `Run runevidence validate PATH --directory-artifacts.` to `Run
    flagmark experiment validate PATH --directory-artifacts.`

### 6.2 Affected call sites and implementation sketch

Implementation would touch only these source groups:

- New internal `src/runevidence/_invocation_text.py` (context manager and
  `cli_command`, no public export).
- `src/runevidence/flagmark_cli.py`: wrap delegated `main` call in context,
  preserving all existing catches and returns.
- `src/runevidence/cli.py`: `Next:` print lines, init refusal rendering
  (turn constants into templates or format at print time), conditions text
  table rendering (or helper at print time), fingerprint-compare text note
  split from JSON note, load-reporter display hint path.
- `src/runevidence/manifest.py` and `src/runevidence/checks/files.py`: build
  canonical `hint` plus display-only FlagMark hint for the six command-bearing
  finding hints; audit `checks/__init__.py:309-311` append.
- `src/runevidence/edit.py`: four human-only error strings.
- `src/runevidence/directory_publication.py`: two `at-replace` texts via
  runtime error message construction.
- `src/runevidence/run_compare.py`, `run_claim.py`, `run_impact.py`,
  `run_impact_diff.py`, `run_lineage.py`, `run_coverage.py`,
  `run_coverage_diff.py`, `run_review_diff.py`, `run_review_gate.py`,
  `run_coverage_gate.py`, `run_matrix.py`, `run_leaderboard.py`,
  `run_details.py`, `run_fingerprint.py`: text footer construction via
  helper; leave every JSON `note` string untouched.
- No changes to `rungraph_cli.py`, `workspace*.py`, adapters, schemas, SQLite,
  validation checks' logic, writers or CLI argument parsers.

Tests to add or adjust in the implementation PR:

- New focused tests (for example `tests/test_flagmark_cli_hints.py`) for
  context default/active/reset/family mapping and exact before/after strings
  for every site group: init, add/rehash/author-batch/rescan, finding hints
  including JSON canonical bytes, edit refresh errors, directory at-replace
  text, init schema refusals, conditions refusal, each text footer and
  fingerprint-compare text vs JSON, claim-correct/claim-review/assurance
  unchanged, workspace parity.
- Update only FlagMark-specific expectations that currently assert full byte
  equality for cases whose human text intentionally changes:
  `tests/test_flagmark_cli.py` (init write case and any new hint fixtures;
  keep JSON/help/broken-pipe/legacy expectations strict). `test_authoring.py`
  `_run_both_routes` covers refusals only today; verify every success helper
  and add explicit intended-difference assertions if reused for a command
  with Next. Review the other parity tests listed in section 3.8; they should
  stay byte-equal because their outputs have no changed human hint, and any
  unexpected failure is a blocker, not a test update.
- Do not edit legacy string pins; add a guard test that runs representative
  legacy commands and asserts they still contain the old spelling.
- Documentation updates after design acceptance: migration guide paragraph,
  tutorial note, tensorboard-guide captured Next line, and README version
  capture note if needed; run docs contract/links/anchors/public-text checks.
- Full CI, Windows parity job, wheel/entry-point smoke and count refresh only
  if new test nodes are added.

### 6.3 Optional `flagmark --help` wording decision

Because the wrapper help currently says `Delegate to the runevidence CLI,
unchanged.` and `Delegate to the rungraph CLI, unchanged.`, implementation
may update those two lines under FlagMark only, for example to:

```text
  experiment    Delegate to the runevidence CLI; human hints use FlagMark spellings.
  workspace     Delegate to the rungraph CLI; human hints use FlagMark spellings.
```

This does not affect legacy help or scope help. It is an open design question
because Q25 is scoped to hints; the stricter alternative is to leave wrapper
help unchanged and explain the presentation rule in its own documentation.

## 7. Failure discipline, out of scope and open design questions

### 7.1 Failure discipline for implementation

The implementation branch starts from the accepted RFC base, records the base
SHA and runs red/green CLI parity probes before editing. It must stop and
report rather than ship if any of these occurs:

- any legacy `runevidence` or `rungraph` stdout/stderr/exit/disk difference on
  the existing goldens or a new differential probe;
- any FlagMark JSON byte difference from legacy JSON for the same command,
  including finding `hint`, report `note` or error envelope fields;
- any path or ID containing command-like text being changed, escaped
  differently or otherwise not emitted verbatim where it was verbatim before;
- any change to help/usage parity for scoped `--help`, broken-pipe/SIGPIPE
  behaviour, locks, atomics, caps or schema bytes;
- meaningful growth of the mechanism beyond the enumerated human-only sites
  (for example needing a new dependency, process-wide monkeypatch, output
  buffering or environment variable).

At most two bounded redesign attempts are allowed if a finding is localized.
If preserving both spellings still proves invasive or risky, revert to the
existing docs-only explanation/tutorial note and record the implementation
disposition as NOT JUSTIFIED/SKIP with the evidence; do not weaken legacy
parity.

### 7.2 Out of scope

- Changing JSON format labels, frozen manifest keys, schema `$id` values,
  filenames, backups, lock names or adapter distribution metadata.
- Renaming the binary `runevidence` or `rungraph`, changing argv or adding a
  combined `flagmark` scope, or changing exit codes.
- Global search/replace of `runevidence` or `rungraph` in output, docs or
  source comments.
- Changing the two existing already-FlagMark strings on legacy output
  (author-batch Next and assurance-gate footer), or changing `usage:
  runevidence`/`usage: rungraph` scope help.
- Changing "RunEvidence" brand prose in writer-lock errors or docstrings that
  is not a command hint.
- Rewriting historical `-rfc.md` captured outputs, historical dogfood
  records, or published-version release notes.
- New runtime policy, telemetry, network access or filesystem behavior.

### 7.3 Open design questions for the panel

1. Does the panel accept the strict JSON-byte-parity rule (finding `hint`
   and report `note` fields stay legacy even under `flagmark --json`), or
   should FlagMark JSON hint fields also change? This RFC recommends keeping
   JSON byte-identical across both entry points because JSON is a machine
   contract and existing tests compare it.
2. Should the two `flagmark --help` scope lines be updated to avoid saying
   `unchanged` once human hints change (section 6.3), or should wrapper help
   remain byte-stable?
3. Should the minimal implementation leave binary-free subcommand phrases
   (`evidence edit`, `artifact remove`, `migrate PATH`, `add`/`rehash`)
   unchanged, as recommended, or qualify them with `flagmark experiment ...`
   under FlagMark in the same change?
4. For shared Finding hints, is an excluded display-companion field on the
   internal `Finding` output model acceptable, or does the panel prefer a
   private attribute or another display-only representation? Either must keep
   `model_dump()` JSON bytes identical.
5. Is the security-adjacent three-seat classification accepted even though
   only literal command tokens are inserted and all path interpolation stays
   in the existing expressions? The conservative answer is yes because
   affected lines carry untrusted paths/IDs.

## Appendix A: Design-only evidence and reproduction

All evidence was produced in the independent temporary clone
`/tmp/opencode/q25-rfc` (worktree for this branch) and disposable fixtures
under `/tmp/opencode/q25`. No tracked file outside this RFC was edited.
Commands used `PYTHONPATH=/tmp/opencode/q25-rfc/src` and the local Python
3.12 interpreter.

Inventory search examples (exit 0):

```text
grep -rn "Next:" src/runevidence --include='*.py'
grep -rn "runevidence validate\|runevidence rehash\|runevidence result edit\|runevidence migrate\|runevidence impact-diff\|run runevidence validate\|Next: runevidence\|Next: flagmark" tests --include='*.py'
grep -rn "flagmark" src/runevidence --include='*.py'
```

Current entry-point captures on disposable fixture copies:

- `python -m runevidence.flagmark_cli experiment init /tmp/opencode/q25/init-flag`
  and legacy `python -m runevidence.cli init /tmp/opencode/q25/init-legacy`:
  both exit 0; after normalizing the fixture directory name, stdout is
  byte-identical and stderr is 0 bytes; output ends with `Next: add results
  and evidence claims, then run:\n  runevidence validate <DIR>`.
- `flagmark experiment validate` and legacy `runevidence validate` on the
  deliberately changed `tuned-metrics` fixture: both exit 1; text output is
  byte-identical after path normalization and contains the legacy rehash
  hint; `--json` output is byte-identical after path normalization and
  contains the legacy `hint` field value.
- `flagmark experiment rehash`, `add`, `result add`, `rescan`,
  `author-batch`, `conditions --clear environment`, `init --force` on schema
  0.4, `compare`, `claim`, `lineage`, `impact`, `coverage`, `fingerprint`,
  `leaderboard`, `matrix`, `coverage-gate`, `review-gate`, `coverage-diff`,
  `review-diff`, `impact-diff`, `fingerprint-compare`, `assurance-gate`,
  `assurance`, `claim-review`, `claim-correct` preview and `workspace
  validate`/`report`: exits as expected (0/1/2 according to case); captured
  outputs confirm the inventory above. Representative exits: clean workspace
  validate 0; validate mismatch 1; conditions schema 0.1 refusal 2; schema
  0.4 `init --force` refusal 2; directory rehash on a file artifact 2;
  claim-correct preview 0. Workspace text/JSON/help were byte-identical
  between `flagmark workspace` and legacy `rungraph`.
- Prototype command-line and context simulation:
  `/home/user/projects/rungraph/.venv/bin/python
  /tmp/opencode/q25/prototype_context.py` exits 0. It verifies legacy
  templates match captured legacy bytes, FlagMark templates replace only the
  command token, a path containing `runevidence validate` stays verbatim in
  `Next: flagmark experiment validate ...`, workspace/experiment family
  mapping is independent of scope, resets after exceptions, and canonical
  JSON hint/note bytes stay unchanged. The script is design-only and not
  committed.

Verification on this design-only branch (after writing this RFC):

```text
python scripts/check_public_text.py docs/flagmark-cli-hints-rfc.md
python scripts/refresh_counts.py --check
git diff --check
PYTHONPATH=src python -m pytest tests/test_docs_contract.py -q
PYTHONPATH=src python -m pytest tests/test_flagmark_cli.py -q
```

Observed result: all commands exit 0; `test_docs_contract.py` has 53 passed,
`test_flagmark_cli.py` has 41 passed. This RFC contains no em dash, no HTML
comment and no attribution trailer; no co-author or model attribution is
present in the commit.
