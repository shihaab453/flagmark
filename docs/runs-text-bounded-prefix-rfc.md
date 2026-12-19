# Single-manifest runs text bounded-prefix RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at
`95303d85100980bf57c97032be39fc5ed549e392` (tree
`56adb6ba8b694f7993be882398d7eda617fa07e8`, FlagMark `0.2.0a2` plus workspace
matrix text/latest streaming and single-manifest matrix/runs JSON streaming).
It is the C-runs text dict+list fold selected third in
`progress/SINGLE-MANIFEST-C0-SELECTION-2026-12-19.md` and pre-registered in
`progress/C-RUNS-TEXT-FEASIBILITY-2026-12-19.md`; measured figures are
one-host observations, not bounds. No public limit, flag, error, exit, schema,
API, budget, P7 or 300 MiB / 2.5x claim extension is proposed. Security
classification: non-security memory/output scope only while loaders, read
limits, permissions, path handling, parse order and member-failure behavior
remain untouched; reclassify security-adjacent if any are touched.

## 1. Summary and scope

In scope is single-manifest `runevidence runs PATH --metadata` text output
(and `flagmark experiment runs ... --metadata`) through
`src/runevidence/run_inventory.py::format_runs`.

The route loads one manifest, builds rows via `runs_manifest` (metadata
dict/list values referenced, not copied), then `format_runs` calls
`_shown(value) = json.dumps(value, ensure_ascii=True, allow_nan=False)` for
each displayed field and slices `[:240]` or `[:80]`. On the 32 MiB metadata
fixtures the full ~33.5 MB encoded string is built only to keep its first 240
characters, adding ~32 MiB above the 96.0 MiB loader floor for a 398 B output.
C0 confirmed both dict and list text cells at ~128 MiB with terms ~32 MiB;
they share the same `format_runs` `_shown(row['metadata'])[:240]` line, so
this unit folds both. The 25% peak bar sits within about 0.23 MiB of the whole
metadata term, as pre-registered; no threshold is lowered post hoc.

The prototype adds private bounded-prefix helpers to `run_inventory.py` and
uses them for `format_runs` params, conditions, started_at, metadata and
summaries (the small manifest line stays on `_shown`):

1. `_validate_json_value(value, active)` walks the whole value first without
   encoding strings, checking types, non-finite floats with the encoder's
   `allow_nan=False` ValueError message, valid object key types, unsupported
   values with the encoder's TypeError message, and cycles with `Circular
   reference detected`. It also calls `int.__repr__` for integers and integer
   keys so the interpreter's int-to-string digit-limit ValueError is raised
   before any prefix is returned (unreachable through loaded JSON manifests
   because `json.loads` already refuses such integers, but covered anyway).
   This preserves full JSON-safety validation even when the emitted prefix
   would not reach an invalid value later in the object.
2. `_shown_prefix(value, limit)` validates the full value, then recursively
   emits at most `limit` characters of the same
   `json.dumps(value, ensure_ascii=True, allow_nan=False)` representation:
   object/list separators `", "` and `": "`, insertion key order, non-string
   keys converted as the encoder does, finite scalar `repr` values, and
   per-code-point `encode_basestring_ascii` prefixes for strings. A large
   string is sliced to at most the remaining prefix length (each raw code
   point encodes to at least one character) before escaping, so no full
   encoded string is allocated; escaping, `\uXXXX` and astral surrogate
   pairs match the whole-string encoder exactly. Validation and emission are
   wrapped in `try/except Exception`; any exception, including the
   `RecursionError` from Python recursion on containers nested near or beyond
   the interpreter recursion limit, falls back to `_shown(value)[:limit]`.
   The base `json.dumps` C encoder succeeds at the measured deep nesting
   depths (1000, 1200, 3000), and the fallback reproduces its exact bytes and
   errors; direct-call edge differences such as non-string key TypeError
   message spelling or huge-int digit limits are also resolved by the
   fallback. Extra memory only occurs on that deep/error fallback path, which
   the measured fixtures never take.
3. `format_runs` replaces `_shown(field)[:limit]` with
   `_shown_prefix(field, limit)` for the five truncated fields. Text lines,
   indentation, trailing newline behavior, truncation boundary (no ellipsis
   added here), ordering and public signatures are unchanged.

Out of scope and unchanged: workspace `runs` text mode (`_report_text`, which
keeps its own full serialization residual), JSON emitters, `format_runs`
signature, loaders, caps, flags, errors, schema, API, budgets, P7 and claims.

## 2. Measured evidence

Pre-registration: `progress/C-RUNS-TEXT-FEASIBILITY-2026-12-19.md`. Final
scratch measurement on new main `95303d85` (fresh archive sha256
`caeab79741e6e65a2850ceef88249ec5b3c7b77b02ba44981627d021ed20b9c8`) with the
final hardened prototype (diff sha
`fdcfff57c287f8a5a31cf0fc1b0a92cebfa9d6c4dede99b44dc583f45cf2cfad`, source
file sha `aac3d0d11c4240a77280aa8ced98b9c0e1d8f6b85163b2ffe491934e34ccd3e0`):
`evidence/session4/` 48/48 fresh plain children ok (16 cells x 3), 27.5 s,
Python 3.12.3 / Pydantic 2.14.4, provenance written before measurement, clean
roots no `__pycache__`, stderr empty persisted, exit 0 and identical output
bytes/SHA on every cell (session-summary sha
`3ae7a52c0358947dd2ea91d68bea48958ba5b7408a781810daa574b61db6fc79`, log sha
`b81639881e0057dc285b2b3b6bb2bda829ea841b4fe94611d215aed7d0adcfd5`,
provenance sha
`75e37fd47aa6951b53f4869843e801eafcd6af99cf8f7d0d8f5458865e363c88`, raw sha
`4c6afccae0eac871c0e80a2026a1dc6fd5278a63996b8996eff65a9b2172dfcc`).

| Cell | Base MiB | Prototype MiB | Cut | Wall ratio |
| --- | ---: | ---: | ---: | ---: |
| single runs-dict-text (primary) | 128.000 | 95.926 | 32.074 MiB (25.058%), term 100.23% | 0.627x |
| single runs-list-text (primary) | 128.016 | 96.000 | 32.016 MiB (25.009%), term 100.00% | 0.651x |
| workspace runs-dict-text control | 128.816 | 129.168 | +0.352 MiB (+0.27% noise) | 1.154x |
| workspace runs-list-text control | 128.758 | 129.109 | +0.352 MiB (+0.27% noise) | 1.072x |
| single runs-dict-json control | 95.941 | 96.000 | +0.059 MiB (noise) | 0.891x |
| single runs-list-json control | 96.000 | 96.000 | 0.000 MiB | 0.928x |

All output SHAs are identical across base/prototype pairs: 398 B single text
`fe8b868a...` and `35b95fb8...`; 321 B workspace text `d3ed5876...` and
`6206f8f5...`; 33,554,933/33,554,955 B JSON `15b90626...` and `b4028652...`.
Earlier sessions (initial prototype 25.000%/25.009%; two post-big-int-hardening
pre-fallback sessions 25.040%-25.091%, with transient single-session control
wall noise) also met the rules; no `__pycache__` was present before this final
re-measurement.

Deep-nesting parity was also checked directly against base `95303d85` using
scratch manifests with metadata nesting 250, 990, 1000, 1200 and 3000: base
and final prototype both exit 0 with empty stderr and identical stdout bytes
(388 B at 1000, 1200 and 3000; SHA-256 prefixes `c1b791d7...`, `8b5cf548...`,
`0c545c14...`), where the pre-fallback recursive validator had raised
`RecursionError`.

The primary dict cell cuts 25.058% and list 25.009% in the final-code session,
clearing the pre-registered 25% and 50%-of-term thresholds at the measured
medians with the pre-registered tight margin disclosed (the 25% bar sits
within about 0.23 MiB of the whole metadata term; the smallest cut seen across
sessions was 25.000%). No threshold was changed post hoc. Workspace text
controls stay within the +0.5 MiB absolute noise branch (+0.352 MiB each) with
identical output SHAs; JSON controls stay at the 96 MiB floor with identical
output SHAs. All wall ratios, including controls, are 0.627x to 1.154x. All
figures are one-host observations, not bounds.

## 3. Design constraints and risks

- **Full validation before bounded output, with base-preserving fallback.**
  `_shown` raises ValueError for non-finite floats, cycles and out-of-range
  integer digit limits, and TypeError for unsupported values and object keys,
  regardless of position; `_validate_json_value` walks the whole value first
  and preserves type/message for those cases, so an invalid scalar after the
  240-char prefix still refuses as before and no partial string is returned.
  Any exception during validation or bounded emission, including
  `RecursionError` on deeply nested containers, falls back to
  `_shown(value)[:limit]`, preserving base bytes/errors at depths 1000 to 3000
  where the base C encoder succeeds. The fallback may allocate full encoding
  on such deep/error paths only; the measured fixtures never take it.
- **Exact prefix semantics.** JSON separators, key conversion/order, float
  and int repr, booleans/null, tuple-as-list, escaping and `\uXXXX`/surrogate
  pairs are emitted per code point through `encode_basestring_ascii`; tests
  compare directed values against `_shown(value)[:limit]` for every limit
  from 0 through len+2 and random values at sampled boundaries, covering
  long strings, lone surrogates and non-string keys.
- **No large-string allocation.** Strings are sliced to at most the remaining
  prefix length before escaping; identifier/container walking adds no copies
  of large string payloads. Rows still retain the loaded Manifest and
  metadata references; loader/model floor ~96 MiB remains the residual.
- **Wide-metadata validator cost.** The Python validator walks values where
  base used the C encoder; direct helper timing on very wide metadata (1M
  ints) was 2.0x to 2.6x slower (0.065 s to 0.170 s), while CLI timing is
  dominated by manifest loading and stayed within noise (0.85 to 1.0 s on
  both sides, unrepeated observations). This is a recorded non-blocking
  limitation and extends no claim.
- **Tight threshold margin.** The 25% bar nearly equals the whole metadata
  term; initial measured cuts were 25.000% (dict) and 25.009% (list), and the
  final-prototype confirmation cuts were 25.040% to 25.091%. Any run-to-run
  floor variance can move these by fractions of a point; the design records
  that margin honestly and does not relax the threshold. The unit earns a
  design gate only if the measured rule holds as pre-registered. Before the
  implementation-time rerun it is written down explicitly that a miss below
  25% returns to the panel under the stop rule; it is not a silent pass and
  the threshold is never lowered.
- **Formatting/error behavior.** `format_runs` line format, newline join,
  field limits (240/80, no ellipsis added), params/conditions/summaries lines
  and errors remain unchanged; text CLI output and workspace text route are
  unchanged bytes.
- **Out of scope residuals.** Workspace runs text `_report_text` still builds
  full strings for large metadata (workspace text peak ~129 MiB unchanged);
  single-manifest runs still retains its loaded model/source bytes/rows;
  matrix text/public eager and matrix large-scalar limits remain separate
  residuals; base `runs --json` already fails at nesting depth 1000 and above
  (pre-existing, unchanged here). No memory bound or claim extension.

## 4. Rejected alternatives

- **Truncate metadata strings before validation.** Would skip nonfinite/type
  checks beyond 240 chars and change error behavior; rejected in favor of
  full validation.
- **Only replace `metadata` line.** Params/conditions/summaries have the same
  serialize-before-truncate limit and share the helper at no extra cost.
- **Change workspace `_report_text` too.** Workspace text route uses a
  different helper, includes ellipsis/string rules and its own error/contract
  surface; leave it as a named residual outside this fold.
- **Lower the 25% bar or add an ellipsis.** Pre-registered threshold and
  delivered text bytes must stay fixed; no post-hoc change.

## 5. Tests and verification plan

- New module `tests/test_runs_text_bounded_prefix.py` (5 tests, 242 lines):
  directed and random `_shown_prefix` parity with a full limit loop from 0
  through len+2 for directed values (including lone surrogates, non-ASCII,
  control, astral and non-string keys) and sampled boundaries for 150 random
  values; full JSON-safety error parity (non-finite and >4300-digit integers
  after long strings, unsupported values/keys, cycles) with matching
  exception type/message through the fallback; deep nesting 1000/1200/3000
  across `_shown_prefix` and `format_runs`; `format_runs` exact text reference
  parity for large dict/list/empty metadata, params/conditions/summaries with
  5000-char fields, `started_at` longer than 80 characters with escapes,
  no-runs documents and bounded output size; CLI `runs --metadata` byte parity
  for manifests with metadata nested 1000/1200/3000.
- Existing `tests/test_cli_runs.py`, `tests/test_runs_text_streamed.py`,
  `tests/test_runs_metadata_streamed.py`,
  `tests/test_runs_large_string_streaming.py` stay green (106 passed, 19
  skipped in prototype run with optional base env unset).
- Implementation delivery: counts refresh for new nodes, docs contract,
  public text checker, full suite with pinned bases, fresh 3-run
  confirmation/controls on final merged base including exact threshold margin
  disclosure and stop-rule return to panel on miss, native CI Linux/Windows
  3.10/3.14 and macOS 3.12; no claim extension.

## 6. Documentation changes

The docs-first PR adds this RFC and amends the single-manifest runs text
residual pointer in `docs/runs-text-mode-output-rfc.md` to point here. The
implementation PR updates `docs/scale-measurement.md` to present tense with
delivered 3.12 figures, controls, tight threshold margin and residuals without
extending any claim.
