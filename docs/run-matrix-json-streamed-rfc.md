# Single-manifest metric matrix JSON streaming RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at `4583ebef9198c8ff3773e212f2f8ed6f427c825b`
(FlagMark `0.2.0a2` plus the delivered workspace matrix text streaming and
latest row grouping units). It
is the C-legacy matrix JSON step selected after scope A and B in
`progress/SINGLE-MATRIX-SCOPE-DIRECTION-2026-12-19.md`,
`progress/NEXT-AFTER-LATEST-DIRECTION-2026-12-19.md`,
`progress/SINGLE-MANIFEST-FEASIBILITY-2026-12-19.md` and
`progress/SINGLE-MANIFEST-C0-SELECTION-2026-12-19.md`; its measured figures
are one-host observations, not bounds. No public limit, flag, error, exit,
schema, API, budget, P7 or 300 MiB / 2.5x claim extension is proposed.
Security classification: non-security memory and output path only; loaders,
read limits, permissions, path handling, parse order and member failure
behavior are untouched. Amended (2026-12-19) against merged `main` at
`689aabbf1b6e7c4268702df0ed23bf6ced726aed`: the streaming writer is gated to
Python 3.10 through 3.12; on Python 3.13 and newer the existing one-shot
`print(json.dumps(...))` path is retained because the measured 3.13+ wall
cost exceeded the pre-registered limit while the memory benefit was small.

## 1. Summary and scope

In scope is the single-manifest legacy matrix JSON route:
`runevidence matrix PATH --json` and `flagmark experiment matrix PATH --json`
through `src/runevidence/cli.py::cmd_matrix` when `--json` is set.

The current success branch calls `metric_matrix(...)`, then
`print(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False))`. On
Python 3.10 through 3.12, `indent=2` makes `json.dumps` use the pure-Python
encoder, which builds the full list of small string chunks, joins them into
one 6.96 MB string and writes that with `print`; on Python 3.13 and newer
`json.dumps` uses the C one-shot encoder while `iterencode` remains the
pure-Python generator. On the 250 x 250 survey fixture (62,500 results), the
Python 3.12 CLI peaks at
118.055 MiB against a 69.891 MiB `_load_or_report` loader floor, so about
48.164 MiB (40.80%) is term above the loader floor. The JSON route exceeds the
unchanged text route (78.688 MiB) by about 39.4 MiB on the same fixture.

The design adds one private writer and one private module-level predicate
`_STREAM_METRIC_MATRIX_JSON = sys.version_info < (3, 13)` in
`src/runevidence/run_matrix.py`, read in the JSON success branch of
`cmd_matrix`. On Python 3.10 through 3.12 that branch calls
`_write_metric_matrix_json(data)`; on Python 3.13 and newer it keeps the
existing `print(json.dumps(data, indent=2, ensure_ascii=True,
allow_nan=False))` one-shot path unchanged. The private writer is:

1. `_write_metric_matrix_json(data, *, out=None)` resolves
   `stream = sys.stdout if out is None else out` at call time and creates
   `json.JSONEncoder(ensure_ascii=True, allow_nan=False, indent=2,
   sort_keys=False)`, the same encoder and flags as the whole-document call.
2. It iterates `encoder.iterencode(data)` and buffers chunks into batches of
   at least 4096 characters, writing one `stream.write` per batch instead of
   one call per encoder chunk. The final buffered batch, a trailing newline
   and an explicit `stream.flush()` complete the document.
3. Output begins with the first batch; on successful completion the document
   bytes, key order, indentation, escaping, number spelling, separators,
   trailing newline and CRLF text-layer translation are identical to the
   previous `print(json.dumps(...))` output.

Out of scope and unchanged: `metric_matrix` and its compact `allow_nan=False`
validation dump, the `MatrixError` JSON envelope and error paths,
`format_metric_matrix`, the text branch, loaders and read controls, the shared
`_write_runs_json_document` writer, workspace routes, flags, schema, caps,
budgets, legacy acceptance rules, P7 and claims.

## 2. Measured evidence

C0 pre-registration and result (fresh plain children, post-reset `VmHWM`,
`tracemalloc` off, `RLIMIT_AS` 2,500,000 KiB, 3 runs per cell, one Linux host,
not bounds) measured the 32 MiB single-manifest runs cells and the 250 x 250
legacy matrix cells against loader floors. The legacy matrix loader floor was
69.902 MiB (model deep size 36,896,127 B, source 4,378,542 B); legacy matrix
JSON carried 47.977 MiB above that floor (40.70%) while legacy matrix text
carried 8.469 MiB (10.81%, parse-floor residual). The detailed C0 table and
runs cells are recorded in `progress/SINGLE-MANIFEST-FEASIBILITY-2026-12-19.md`.

Final confirmation measurement on merged main `689aabbf` (fresh baseline
archive `git archive 689aabbf` sha256
`030a4ecc395333c6fa0a0573dde057f32d60c364c297ac5c82d9ae33e904b1fe`,
feature prototype worktree plus the two-file source change and expanded
prototype tests, 14 cells x 3 fresh plain children, Python 3.12.3 / Pydantic
2.14.4, provenance written before measurement, clean sources no `__pycache__`):
on Python 3.12 legacy matrix JSON fell from 118.055 MiB (118.055-118.063),
wall 0.403 s, to 75.270 MiB (75.270), wall 0.413 s; cut 42.785 MiB (36.24%,
>=25% threshold; term above the 69.891 MiB loader floor cut 88.83%, >=50%
threshold), wall ratio 1.025x (<=1.25x). Output was 6,960,809 B with sha256
`3a0262d27659aa9d583ab884c6d7586aeac3f83ccf30c2c076a632ac14782a96`
on both sides. Controls stayed within noise: legacy matrix text 78.688 ->
79.020 MiB (+0.42%, wall ratio 0.993x), load-legacy 69.891 -> 69.656
MiB, and all four runs cells changed by at most 0.07 MiB with identical
output SHAs. A 13-case raw base/proto parity script covered default, explicit
run and metric selection, `--latest`, all missing, empty, no metrics,
duplicate/unknown MatrixError envelopes, schema 0.6 tensorboard-string JSON
and text, non-ASCII run names, long string values and CRLF simulation; bytes,
stderr and exit codes matched. Evidence is under
`/tmp/opencode/c-legacy-feature-confirm/evidence/final/` (`session-summary.json`
sha256 `bb588143c91ff6dfff227cd3728269d9ee886edf4036e9b43078992baa3ff220`,
`raw/results.json` sha
`023b9a374747af43257cbee36fd481c497eae72d87f15c7f6fa1807b24d13f50`).

Python 3.14 informational measurement (pydantic 2.14.4) explains the version
gate. Measured against baseline `689aabbf` on the same fixture: first session
base 86.621 MiB wall 0.329 s -> un-gated prototype 76.734 MiB wall 0.417 s
(cut 11.41%, wall ratio 1.269x); confirmation session base 86.113 MiB wall
0.364 s -> un-gated prototype 76.199 MiB wall 0.600 s (cut 11.51%, wall ratio
1.651x), output bytes/SHA and exit identical on both sides. Because Python
3.13+ `json.dumps(indent=2)` uses the C one-shot encoder while `iterencode`
stays pure-Python, the un-gated streaming path is slower on 3.14 for only
about 10-11 MiB saved and exceeds the pre-registered 1.25x wall limit. The
version gate therefore keeps the existing one-shot path on Python 3.13 and
newer, where wall and memory remain at baseline (about 86.1 MiB on the 3.14
fixture), and applies streaming only on 3.10 through 3.12. Dense retained
`metric_matrix` data cells remain the residual floor and are disclosed; no
memory bound is claimed.

## 3. Design constraints and risks

- **Version gate and encoder identity.** On Python 3.10 through 3.12,
  `json.dumps` with `indent=2` uses the pure-Python encoder, the same path as
  `JSONEncoder.iterencode`; on Python 3.13 and newer it uses the C one-shot
  encoder while `iterencode` stays pure-Python. The private module-level
  predicate `_STREAM_METRIC_MATRIX_JSON = sys.version_info < (3, 13)`, read in
  the `cmd_matrix` JSON success branch and patchable in tests, sends 3.10-3.12
  through the streaming writer and leaves 3.13+ on the existing one-shot
  path. Byte identity between C and pure-Python encoders was matched on
  synthetic 250 x 250 data on Python 3.10, 3.12 and 3.14 and the real fixture
  CLI output on 3.14 (sha `3a0262d2...` both sides); native CI on 3.10, 3.12
  and 3.14 pins both branches. The final newline and Windows CRLF translation
  match the old `print`. All memory and wall figures in this RFC are Python
  3.12 observations; 3.10/3.11 use the streaming path with no measured figures
  claimed, and 3.13+ is a residual at baseline wall and memory.
- **Call-time stdout and flushing.** The stream is resolved when the writer
  is called, matching the old `print`, and the explicit flush surfaces write
  failures inside the route. `BrokenPipeError` propagates through
  `runevidence.cli.main` to the existing broken-pipe handling.
- **Failure timing.** `metric_matrix` already validates its dictionary with a
  compact `allow_nan=False` dump and raises `MatrixError` before `cmd_matrix`
  writes any byte; `MatrixError` and loader errors therefore keep their full
  envelope/no-partial behavior. The one-shot `print(json.dumps(...))` built
  the full string before writing through the same stdout pipe layer, so a
  write failure there left no prefix. The streaming writer can leave a partial
  prefix on a mid-encoding failure or on a write or flush failure after
  earlier batches have been written. That partial-output timing is disclosed
  and tested for the private writer; valid `metric_matrix` data contains no
  non-JSON values. On a failed stdout write, the explicit flush raises an
  `OSError` traceback from inside the route: on `/dev/full` the one-shot base
  exited 120 through interpreter shutdown ("Exception ignored") while the
  prototype exited 1 with the traceback. Successful output and errors raised
  before any output are unchanged; this follows the existing explicit-flush
  writers.
- **Wall time.** Legacy JSON baseline is fast and produces many small encoder
  chunks; on the 3.10-3.12 streaming branch the writer waits until at least
  4096 characters are pending before each `stream.write`. One encoder chunk
  can itself be larger than 4096 characters (for example a long scalar
  string), so a batch has no fixed upper bound. The Python 3.12 wall ratio
  stays under the pre-registered 1.25x limit (1.025x); the un-gated 3.14
  measurement failed that limit and is the reason for the version gate, so
  3.13+ keeps the baseline path.
- **Residual data list.** `metric_matrix` still builds the full `data` cell
  dictionaries in memory; streaming removes the whole-document encoder chunk
  list and joined string only. Dense legacy matrix remains about 75 MiB on the
  fixture, a disclosed residual; text mode remains a parse-floor residual.
- **No shared-writer change.** The workspace routes use
  `_write_runs_json_document`, which always emits `exit_code`; this route has
  no such key and is not changed. The new private writer is local to
  `run_matrix.py` and used only by the single-manifest JSON success branch.

## 4. Rejected alternatives

- **Reuse `_write_runs_json_document`.** It always writes `exit_code` and has
  workspace envelope conventions; reusing it would change bytes or couple
  unrelated routes.
- **Copy-only fix in runs list JSON.** That is the next C unit, not this one;
  here the whole-document encoder chunk list and joined string are the target.
- **Write one chunk per `iterencode` call without batching.** It risks the
  wall-time ceiling on hundreds of thousands of tiny chunks; buffered
  batching keeps one write per batch of at least 4096 pending characters,
  while a single large encoder chunk remains one write with no fixed upper
  bound.
- **Change `metric_matrix` or text formatting.** Outside scope; text is a
  parse-floor residual and both would touch more behavior and tests.

## 5. Tests and verification plan

- New module `tests/test_run_matrix_json_streamed.py`: private writer tests
  whole-document byte parity against
  `json.dumps(..., indent=2, ensure_ascii=True, allow_nan=False) + "\n"` on
  contract data with non-ASCII names, long strings, null, bool and escaping;
  call-time stdout resolution and explicit flush; closed stream `ValueError`;
  write batching on a large document; nested non-finite partial-prefix and
  root non-finite ValueError behavior; writer BrokenPipeError propagation and
  CLI-level broken pipe through `main`.
- Version gate tests: assert the private predicate equals
  `sys.version_info < (3, 13)` on the running interpreter; CLI parity for
  default, explicit `--run` and `--metric`, `--latest`, all-missing metric,
  empty/no-runs, no-metrics, duplicate/unknown MatrixError paths,
  tensorboard-string JSON/text, text branch unchanged, non-ASCII and long
  string values, CRLF simulation with the gate forced true and forced false;
  CLI broken-pipe path through `main` in both branches; existing
  `tests/test_cli_matrix.py` stays green on every Python version.
- Structural and delivery pins: only the predicate, private writer and
  `cmd_matrix` JSON success branch change; no shared writer, loader,
  read-limit, path or permission change; counts refresh for new test nodes;
  docs contract; public text checker; full suite with pinned bases; fresh
  3-run confirmation on new merged main with raw bytes/SHA parity, wall and
  control bounds on Python 3.12, plus a 3.14 pair proving the gated 3.13+
  branch stays at baseline wall (<=1.25x) and memory within noise with
  identical bytes/exit; any byte/exit mismatch stops the unit; native CI
  Linux and Windows on 3.10/3.14 and macOS 3.12 covers both branches.

## 6. Documentation changes

The docs-first RFC amendment PR records the version gate, Python 3.14 wall
trip, 3.13+ baseline residual and Python 3.12-only claim. The implementation
PR updates `docs/scale-measurement.md` to present tense with the delivered
Python 3.12 figures, the 3.10-3.12 gate and the 3.13+ baseline residual,
without extending any claim.
