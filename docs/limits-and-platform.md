# Limits, platform behaviour and machine-readable output

FlagMark was previously developed as RunEvidence / RunGraph. Existing evidence manifests retain their original filenames and formats for compatibility.

## Limits and guarantees

Read these before relying on a green `validate` for anything important.

- **Consistency, not truth.** A clean result means the folder still matches
  what the manifest recorded: the files exist with the same bytes, recorded
  JSON values match their files, and every claim cites valid evidence. It
  does not mean the experiment was right, the metric is meaningful or fresh,
  the comparison is fair or the claim is scientifically true. FlagMark
  checks that your evidence trail is intact, not what it proves.
  `runevidence --help` says the same next to the exit codes.
- **One cooperating writer at a time (POSIX directory flock).** Where
  `fcntl.flock` is available, `init` (including `--force`), `add`, `rehash`,
  `migrate`, `conditions` and a real `rescan` take one non-blocking lock on the
  manifest folder before loading it and hold it through the save; a second
  FlagMark CLI writer exits `2` with a fixed `BUSY` line (or `error.code:
  "BUSY"` in the existing migrate/conditions JSON envelope) and writes
  nothing. There the lock is mandatory: if it cannot be taken for any other
  reason, the command exits
  `2` with a fixed `LOCK_UNAVAILABLE` refusal and writes nothing, never an
  unlocked write. Admission resolves the target, locks its folder, and
  re-resolves the target before loading; a retarget in that gap is retried a
  bounded number of times and then refused with `LOCK_UNAVAILABLE`. Admission
  applies the loader's directory step exactly once, so `add DIR` and
  `add DIR/runevidence.json` agree with what the loader can read: an operand
  whose manifest path is still a directory keeps the legacy load refusal and
  is never written beside. The
  admitted command loads and saves the resolved manifest path, so retargeting
  the original alias afterwards cannot move the load or save outside the locked
  folder. `--dry-run` takes no lock. `init` is the exception: it writes the
  `runevidence.json` entry in the folder you name, so a symlink there is
  replaced in place with its backup in the same folder, and a directory at that
  name is refused rather than descended into. After admission, an external actor that
  replaces or renames the resolved parent directory can still redirect a
  path-based load or save outside the held lock; that is nonparticipating
  namespace mutation and is not covered, like the non-CAS limitation above.
  On hosts without POSIX directory
  flock (for example Windows), these commands keep the legacy unlocked writer
  behavior: no `BUSY`, no `LOCK_UNAVAILABLE`, and no serialization guarantee;
  no Windows parity is claimed. The guarantee also only covers this version's
  CLI: editors, scripts, older versions and other writers are not locked out.
  The stale-write checks remain but are not compare-and-swap, so a
  nonparticipant can still change the file between the final check and the
  replacement.
- **MLflow metric summaries are verified on 0.1/0.2.** MLflow metric logs are
  plain text, so their results have no JSON locator. On schema 0.1/0.2,
  `validate` re-reads each summary through the installed `mlflow` adapter and
  compares value, step and timestamp exactly; a difference is
  `result-value-mismatch` and the claim-at-risk path follows. `rehash`
  refreshes a selected summary from the bytes it accepts and repairs a summary
  that already disagrees with an unchanged file. If no installed adapter claims
  the result, `validate` reports `result-unverified`; it never passes silently.
  A volatile metric file is not read: `validate` warns, `rehash` leaves the
  summary alone, and `--no-volatile` records the digest and refreshes it. The
  digest of the bytes parsed must equal the recorded or planned digest, so a
  file that changes mid-check is reported instead of accepted. Schemas
  0.3–0.11 keep their existing `result-unverified` warning for locator-less
  results and are not refreshed this way.
- **MLflow metric histories are bounded.** A history is read at most 50 MiB,
  with at most 1,000,000 lines and at most 64 KiB per line. A history over any
  limit, malformed, non-finite or not valid UTF-8 is not summarized: it is
  recorded in `metadata.mlflow.unreadable` and `unreadable_reasons`, and
  `validate` warns. `rehash` refuses the edit while a selected result's
  summary cannot be read; a history that was already unreadable at `init` has
  no result, so accepting its bytes only updates the digest and the warning
  persists until `init --force`. `init` and `validate` use the same bounded
  reader, which refuses symlinks and non-regular files.
- **Very long integers.** Python limits how many digits it will turn into an
  integer (see `sys.set_int_max_str_digits`; the limit is configurable and
  can be disabled). A manifest containing a longer number is reported as
  `manifest-unreadable` (exit 2). A longer number in a 0.1/0.2 JSON file read
  through a locator makes that result `result-unverifiable`, a warning (exit 1
  only with `--strict`). In 0.3 the strict profile refuses it as
  `locator-unreadable` (error), and integer literals over 512 digits are
  refused. Integers within the limit but too large for a float are compared
  exactly for int-to-int. Whether the manifest schema accepts such very large
  integers as result values on every supported Pydantic version has not been
  separately verified.
- **Locator path diagnostics (schema 0.3).** A targeted artifact whose parent
  component is a symbolic link that resolves **inside** the folder is refused
  with `artifact-changed` and the fixed message `a parent directory is a
  symbolic link; use the real path` (for example an in-folder
  `latest -> run_2025` layout). A parent or leaf that physically resolves
  **outside** keeps `path-escapes-root`, even when every component is spelled
  inside; that covers an absolute or relative leaf link whose loop entry lives
  outside and a parent link to an outside folder that contains the loop. An
  artifact path that is physically outside the folder keeps `path-escapes-root`
  with or without a locator. Three `..` cases are distinct: an artifact path
  spelled with an in-root `..` (`sub/../x.jsonl`, or the same spelling made
  absolute) is valid without a locator, but the targeted reader refuses the
  spelling with the existing `locator-unreadable` code and `artifact path uses
  '..'; write it without parent references` (never a mid-read change, and no
  new finding code); a shape refusal without a `..` (doubled separator, any
  `'.'` component, including `./x.jsonl`, `sub/./x.jsonl` or a trailing
  `x.jsonl/.`, or trailing slash) keeps `locator-unreadable` but says
  `artifact path has an empty, '.' or trailing-slash component; write the
  plain file path` instead of blaming a parent reference that is not there,
  and it is reported before the extension/kind test, so no
  `locator-kind-mismatch` also names the wrong defect; a relative
  leaf alias target that stays inside (`sub/alias.jsonl ->
  ../metrics.jsonl`) is resolved and verified, exit `0`, because its `..`
  climbs a real parent directory the walk has verified; a target with `..`
  after a component of the target itself (`alias.jsonl -> "sub/../x.jsonl"`,
  relative or absolute) is refused instead with `locator-unreadable` and the
  fixed link-target message, never normalised, because that component can be a
  link; and a leaf or parent target that resolves above or outside the folder
  keeps `path-escapes-root`, not `artifact-changed`, and is never opened (even
  when it lexically re-enters). Absoluteness follows the host: on POSIX only a
  spelling starting with `/` is absolute. An **artifact path** with
  backslashes is normalised first (with `non-posix-path`), because the manifest
  may have been written on Windows; a drive-shaped spelling such as
  `C:/x.jsonl` (or `C:\x.jsonl`, normalised to `C:/x.jsonl`) is then a literal
  relative name resolved inside the manifest folder, never against the process
  cwd, and a locator-less artifact of that spelling keeps the legacy
  `absolute-path` warning and relocation hint. A drive-relative spelling
  (`C:x`, `C:data/...`, bare `C:`) or a non-letter `1:/...` is resolved as an
  ordinary relative name and does **not** get that warning, so `--strict` can
  exit `0` where older builds exited `1`; a single-letter `X:/...` spelling is
  warned as drive-shaped even when it is a literal folder name on POSIX. A
  backslash UNC artifact
  spelling such as `\\srv\share\x.jsonl` normalises to `//srv/share/x.jsonl`,
  which is host-absolute on POSIX and is refused `path-escapes-root` even when
  a file with that literal name exists; it is never read as a literal relative
  artifact name, unless a same-digest file elsewhere in the folder matches a
  suffix of the spelling, in which case the existing `missing-file` relocation
  hint is reported (as in slice A). A **link target** is never normalised: it is split on `/`
  only, backslashes stay literal, and `C:x.jsonl` or `\\srv\share\x.jsonl`
  is resolved against the link's own directory like the kernel does. An
  empty target component the kernel can resolve (a doubled separator) is
  refused as a shape error. `./x.jsonl` as a link target is shape-refused
  with the fixed link-target message, while `x.jsonl/.` or `x.jsonl/` as a
  link target is `missing-file` because the kernel pre-stat returns `ENOTDIR`
  before the shape check. A locator-less artifact keeps ordinary `Path` semantics for
  `./x.jsonl`, a `.` component or a trailing slash: it still opens and
  verifies the file and exits `0`; only the targeted artifact reader refuses
  the spelling. An in-folder `sub -> run_2025` parent link
  keeps the fixed parent message, while `root/esc -> outside` (regular outside
  leaf or outside loop) keeps `path-escapes-root`. A path spelled with `..` is
  never normalised, because that could verify a different file than the one
  the kernel opens.
  Moved-file hints are hashed through the same protected open, so an alias
  candidate behind a symlinked parent is not named.
  Legacy 0.1/0.2 artifacts still resolve containment with `Path.resolve`, so an
  in-folder symlink self-loop differs by Python version: `path-escapes-root` on
  3.10/3.12, `missing-file` on 3.13/3.14.
- **Large JSONL artifacts under a locator.** A targeted JSONL artifact is
  validated with C-level byte scans (NUL membership and CR/CRLF counts), then
  decoded once; the 1 MiB line cap still walks one C-level `find` per newline
  in a Python loop, so a newline-dense file costs about 0.4 s per 5 MiB of bare
  newlines (about 4 s at the cap) without allocating per line. The requested
  lines are indexed in one forward scan and only their offsets are kept, so
  many distinct locators do not rescan from the start. A 52,428,744-byte file
  of short lines peaks at about 114 MiB of RSS instead of the old eager
  per-line decode's 2,003,920 KB, and a CRLF-only file of the same size takes
  about 1.8 s instead of about 7 s. Memory is still proportional to one
  artifact's bytes plus its decoded text (about twice the file size) while that
  artifact is checked; snapshots are released before the next artifact is
  read.
- **CSV cells (schema 0.4).** The `csv-cell` verifier is strict and
  numeric-only: it refuses non-RFC dialects, blank-boundary and ragged
  records, bare CR, NUL, invalid UTF-8, non-numeric cells, and recorded
  string/boolean/null values. Real writers' `nan`, `inf`, `-inf` and empty
  cells therefore cannot be verified. Structural caps are 50 MiB per file,
  1 MiB per record, 64 KiB per field, 1,024 columns, 1,000,000 data rows and
  10,000,000 cells per artifact; the per-manifest eligibility caps are 10,000
  `csv-cell` results and 16 MiB of total `header` metadata. A capped artifact
  is marked broken, so `claim-at-risk` still says "missing or changed", which
  is imprecise for a resource cap. There are no column aggregates, delimiter
  sniffing, or semicolon/TAB dialects.
- **Bounded input.** Folder scans never follow symbolic links or Windows
  junctions out of the folder, and the MLflow adapter enters each physical
  folder once, so link loops cannot make a scan repeat itself. Hydra
  `.hydra/` files are converted under fixed limits after YAML aliases are
  expanded (100,000 values, 2,000,000 characters, 64 levels); a file past a
  limit or with a self-referencing alias is recorded as unreadable instead of
  producing a huge manifest. Long `derived_from` chains (tested with 5,000
  steps) are checked without recursion.
- **Deeply nested JSON.** A manifest nested beyond Python's recursion limit is
  reported as `manifest-unreadable`/`schema-invalid`, not a traceback. A JSON
  file read through a 0.1/0.2 locator maps `RecursionError` to
  `result-unverifiable`, and the strict 0.3 profiles refuse nesting beyond 64
  levels as `locator-unreadable`. Other JSON readers outside those paths are not
  separately depth-limited. Hydra's `config.json` and `overrides.json` are
  guarded as described above.
- **Supported versions.** Python 3.10 or newer. The live `main-pr-ci-guardrails`
  branch ruleset requires six `pytest` contexts: Ubuntu and Windows on Python
  3.10 and 3.14 with the newest dependencies, and Ubuntu and Windows on Python
  3.10 with the lowest declared versions (`pydantic` 2.6.0, `PyYAML` 6.0). The
  CI workflow also includes an additional non-required macOS matrix entry on
  Python 3.12 with the newest dependencies, plus Ubuntu-only jobs outside the
  required contexts: scale memory (advisory), packaging (advisory), wheel smoke
  (advisory), durability mutations (not a required ruleset context), and the
  pull-request-only mutation proofs (advisory) and public text (advisory)
  checks. Python 3.14 with the pinned minimum
  dependencies is not directly verified. Python 3.11 and 3.13 are not in the
  required CI matrix; a bounded Linux compatibility smoke on CPython 3.11.15
  and 3.13.14 with the published release is recorded in the
  [qualification page](qualification.md), and neither version is declared
  unsupported. macOS is verified on
  Python 3.12 only. `runevidence
  schema` output is spelled slightly differently before Pydantic 2.11 (it
  omits `"additionalProperties": true` on free-form fields and `"type":
  "string"` beside the version constant). Both spellings accept exactly the
  same manifests; the committed `schema/runevidence.schema.json` uses the
  2.11+ spelling.

## Platform behaviour

- Python 3.10 or newer. The six required CI contexts run Ubuntu and Windows on Python 3.10
  and 3.14 with the newest dependencies, plus Ubuntu and Windows on Python 3.10 with the
  lowest declared dependencies. An additional non-required macOS matrix entry runs Python
  3.12 with the newest dependencies. The advisory wheel smoke job installs the eight built
  wheels into a clean venv and runs the installed `runevidence`, `rungraph` and `flagmark`
  console scripts.
- POSIX hosts with directory `flock` serialize the built-in writers (`BUSY` /
  `LOCK_UNAVAILABLE`). Hosts without it, including Windows, keep the unlocked writer
  behaviour: the stale-byte checks remain, but there is no serialization guarantee.
- Directory artifacts are checked on Linux and authored on Linux/ext4 only; other
  filesystems fail closed. Windows is not claimed for either.
- Keras, Lightning and Sacred need POSIX directory-descriptor reads. Hosts without them,
  including Windows, refuse those adapters instead of using an unprotected fallback; the
  generic, Hydra, MLflow and TensorBoard adapters remain available.
- Everything is offline. No command reads a network, launches a job or loads model weights.
- The counts refresh stages every page to a sibling temporary file, fsyncs it and replaces the
  page atomically. CI's Windows matrix runs the sweep, exclusive create, file fsync and rollback
  tests; the real `SIGKILL` reclaim child section is POSIX only, and a kill between two replaces
  is not exercised on any platform. The [qualification page](qualification.md) records what
  these tests do not verify.
- Python 3.11 and 3.13 are covered by a bounded Linux compatibility smoke with the
  published release, not by the required CI matrix, and macOS is verified on Python 3.12
  only; neither version is declared unsupported.
- The [platform page](platform.md) records which adapters need POSIX directory-descriptor
  reads and what to use on Windows instead.

## Machine-readable output

The `adapters --diagnose` option and the `runevidence-adapters-diagnosis-v1` diagnosis document
are in the current source tree (proposed `0.2.0a3`, unpublished; not in the published
`0.2.0a2` package).

Two envelope families are stable:

- `runevidence-*`: `validate`/`inspect` reports, the comparability result and error
  documents, the `assess` document, fingerprints, the review/diff routes, the
  `adapter-tags` inventory, the `adapters --diagnose` diagnosis document and the `rescan`
  merge report. `--json` is available on every analysis route, on `adapter-tags`, on
  `adapters --diagnose` and on `rescan`; `comparability --preflight` is deliberately
  text-only.
- `rungraph-*`: `discover`, `init`, `validate`, `report`, `compare`, `matrix`, `leaderboard`,
  `stats`, `member`, `claim`, `relationship` and `patch` accept `--json`; `graph` selects JSON or DOT
  with `--format`; `impact` always emits JSON. Errors use the shared `rungraph-error`
  document.

Write commands (`init`, `rehash`, `add`, `schema`, `capture` unless `--json`)
print text only and say so in their help. `adapters` prints its text list by
default, its existing `--json` list, or with `--diagnose` (current source tree, proposed
`0.2.0a3`; not in published `0.2.0a2`) the fixed diagnosis text or
`runevidence-adapters-diagnosis-v1` document with `--json`; it writes nothing. `rescan` is the
exception among the writers: it prints the text report, or one `runevidence-rescan-v1` document
with `--json`, including on a refusal. Adapter diagnosis never auto-installs.

## Non-goals (V1)

No experiment tracker, dashboard, web UI or server. No training, job
launching or GPU use. No network access. No loading of model weights.

## Roadmap

FlagMark is the public product for the experiment evidence layer and the
workspace layer. The product scope, capability status and completion criteria
are recorded in
[docs/product-completion.md](product-completion.md).

Delivered: versioned schemas 0.1–0.11 with frozen reading rules and migration;
generic, Lightning, Keras, Sacred, Hydra, MLflow file-store, TensorBoard and W&B summary adapters; file, value and
claim verification; batch validation; single-manifest analysis (run and claim
detail, lineage, impact, coverage, review gates, fingerprints, comparison,
metric matrix and leaderboard); guarded artifact, result, evidence,
relationship and condition authoring; code and environment capture; directory
artifacts; evidence-aware comparison; a workspace layer (`rungraph.json` and
single-manifest run inventory and statistics; and the `rungraph` CLI for cross-member
graphs, claims, reports, run inventory, impact, compare, matrix, leaderboard and per-metric
statistics; and a stable comparability preflight with an
experimental comparison verdict.

Every capability in the completion contract is complete except the declared
platform bound (writer concurrency without a POSIX directory lock, and
directory artifacts on non-Linux filesystems). The
[qualification record](qualification.md) holds the evidence. The completion
contract was written before publication and does not include tagging, version
bumps or package-index publication. The current release is FlagMark `0.2.0a2`,
a public GitHub prerelease, with eight distributions (`flagmark` and the seven
`flagmark-*` adapters) published on PyPI at that version; frozen schemas 0.1
through 0.11 and the limits above are unchanged. YAML manifests
remain deferred: JSON is the authority, and the
[decision memo](manifest-format-yaml-decision-memo.md)
records why.

