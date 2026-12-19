# Runs JSON large-string streaming RFC

Status: design proposal, documentation only. Nothing in this document changes
source, test, schema, adapter, database, release or authority by itself. It is
written against merged `main` at
`d7b49cf5c9c612a7bfc08b38721d4381578e293d` (tree
`4e0bc39545ad08f81e56a9d15d27791f5e0e6ad7`, FlagMark `0.2.0a2` plus workspace
matrix text/latest streaming and single-manifest matrix JSON streaming). It is
the C-runs list JSON unit selected second in
`progress/SINGLE-MANIFEST-C0-SELECTION-2026-12-19.md` and pre-registered in
`progress/C-RUNS-LIST-JSON-FEASIBILITY-2026-12-19.md`; measured figures are
one-host observations, not bounds. No public limit, flag, error, exit, schema,
API, budget, P7 or 300 MiB / 2.5x claim extension is proposed. Security
classification: non-security memory and output path only while loaders, read
limits, permissions, path handling, parse order and member-failure behavior
remain untouched; reclassify security-adjacent if any are touched.

## 1. Summary and scope

In scope are the two runs JSON emitters that share
`src/runevidence/run_inventory.py::_write_runs_json_document`:

- single-manifest `runevidence runs PATH --metadata --json` and
  `flagmark experiment runs ... --metadata --json` through
  `src/runevidence/cli.py::_write_runs_json`;
- workspace `rungraph runs ROOT --metadata --json` and
  `flagmark workspace runs ... --metadata --json` through
  `src/runevidence/workspace_consumers.py::_runs_json_stream`.

The current writer calls `JSONEncoder.iterencode(row)` and writes chunks. A
large scalar string in metadata becomes one huge encoded chunk (about 32 MiB
for a 32 MiB string); a list-contained large string also contains a newline
in its chunk, so the writer additionally builds a full newline-replace copy.
On the 32 MiB metadata fixtures the single-manifest list JSON peaks at
160.059 MiB with about 64.113 MiB (40.06%) above the 95.945 MiB loader floor;
dict JSON peaks at 128.027 MiB with about 32.133 MiB (25.10%) above its
95.895 MiB floor; workspace runs list JSON peaks at 128.434 MiB. Removing only the newline-replace copy leaves the
single-list peak near 128 MiB, about 20% below baseline, which is known to
miss the pre-registered 25% threshold.

The prototype adds opt-in large-string streaming inside the shared writer:

1. `_write_runs_json_document` accepts a private
   `stream_large_strings: bool = False` keyword. Both runs JSON emitters pass
   `True`; the workspace matrix JSON caller keeps the default false so its
   emitted bytes and traversal path stay unchanged.
2. For a row with `stream_large_strings` enabled, a no-allocation recursive
   check detects a string (value or object key) of at least 4096 characters.
   Rows below the threshold, and all rows when the flag is false, use the
   existing chunk loop unchanged.
3. For a row with large strings, the writer prepares a copy of the row's
   container structure (sharing scalar values), chooses one random ASCII
   prefix per row, checks that prefix once against all row strings and keys in
   a single linear pass (regenerating on a rare hit), and replaces each large
   string value or object key with a unique prefix-plus-counter placeholder
   token. The caller's existing encoder encodes the prepared row, producing
   the same JSON syntax and escaping around the placeholder.
4. When a chunk contains a placeholder token, the writer finds it with one
   prefix search per token (in practice each chunk carries at most one token),
   looks the token up in the replacement dictionary in O(1), writes the
   surrounding text with the existing four-space
   newline-indent rule, and streams the original string in bounded raw pieces
   of at most 65536 characters. Each piece is encoded with
   `json.encoder.encode_basestring_ascii` and its surrounding quotes stripped;
   the opening and closing quotes are written once. Because ASCII string
   escaping is per code point, concatenated pieces are byte-identical to the
   whole-string encoder output, including quotes, backslashes, control
   escapes, non-ASCII `\uXXXX` escapes and astral surrogate pairs. A stream
   write can exceed 65536 characters when escaping expands a raw piece (up to
   about 6x for `\uXXXX` escapes); 65536 is the raw-character chunk bound,
   not an encoded-character bound. Token preparation and chunk substitution
   are linear in total string length, string count and chunk length.
5. The header, `exit_code`, trailing fields, empty list spelling, separators,
   indentation, trailing newline and explicit flush are unchanged. The text
   runs routes, loaders, caps, flags, errors, schema, APIs, budgets, P7 and
   claims are unchanged.

Out of scope: workspace matrix JSON large cell strings (the shared writer's
`stream_large_strings` remains false there, so its current single-token and
newline-replace limits remain a residual), single-manifest runs text mode,
workspace runs text mode, legacy matrix routes, and any C0 runs text/JSON
units beyond this runs JSON large-string mechanism.

## 2. Measured evidence

Pre-registration and re-gate wall-cell addition:
`progress/C-RUNS-LIST-JSON-FEASIBILITY-2026-12-19.md`. Final scratch
measurement on new main `d7b49cf5` (fresh archive sha256
`ae8ac38b6e778e64096cfdfa709fa4b440cb096843658475329bb6b691e78ac9`) after the
design-gate rework: 54/54 fresh plain children ok (18 cells x 3), 29.7 s,
Python 3.12.3 / Pydantic 2.14.4, provenance written before measurement, clean
roots no `__pycache__`, stderr empty persisted, exit 0 and identical output
bytes/SHA on every cell. Evidence
`/tmp/opencode/c-runs-feasibility/evidence/final2/` (`session-summary.json` sha
`db67b49770ca9a9098119d3ed1296a6a1fbd231d31b44d052e1a49df1d76a975`,
`provenance.json` sha
`7d8a402186704a0b19b34082b4bd5407aa9a2085ffc5b82fa274e005d67bbffb`,
`raw/results.json` sha
`e089a758383882fdeb4e2bd50eb1c99a00421f32cafa4584704ecd3dc39947a3`).

| Cell | Base MiB | Prototype MiB | Cut | Wall ratio |
| --- | ---: | ---: | ---: | ---: |
| single runs-list-json (primary) | 160.059 | 95.941 | 64.117 MiB (40.06%), term 100.00% | 0.597x |
| single runs-dict-json (related) | 128.027 | 95.891 | 32.137 MiB (25.10%), term 100.00% | 0.740x |
| single runs-many-strings-json (wall cell) | 47.000 | 46.926 | 0.074 MiB (0.16%) | 1.036x |
| workspace runs-list-json control | 128.434 | 96.746 | 31.688 MiB (24.67%) | 0.918x |
| workspace runs-dict-json control | 96.477 | 96.813 | +0.336 MiB (+0.35% noise) | 0.851x |
| single runs-dict-text control | 128.086 | 128.074 | -0.012 MiB (-0.01%) | 0.753x |
| single runs-list-text control | 127.930 | 128.074 | +0.145 MiB (+0.11%) | 0.830x |
| workspace matrix JSON dense control | 34.305 | 34.992 | +0.688 MiB (+2.00% relative noise) | 0.651x |
| workspace matrix JSON sparse control | 2.305 | 2.473 | +0.168 MiB (+7.29% relative, under +0.5 MiB absolute noise) | 0.796x |

The primary drops 40.06% (above the 25% threshold and 40.01 MiB target) and
removes 100.00% of its term above the in-session `load-list` floor
95.945 MiB; related dict JSON drops 25.10% and removes 100.00% of its term
above the 95.895 MiB `load-dict` floor, so the previously queued runs dict
JSON unit also clears its C0 floor rule and is closed as delivered by this
same shared runs-writer mechanism rather than left as a separate code unit.
The re-gate wall cell
`runs-many-strings-4000x4096` (one run metadata rows list of 4000 strings of
4096 characters, 16,396,123 B fixture sha
`1571edbae7cc397d46f114ca2324fd60b4539a2a5de5514c16316b72f07baa09`; output
16,440,502 B sha
`33080b0f673479f73af1f987a3e76e0656eb0088f018eb5acbfddc116c89b94a` identical)
has wall ratio 1.036x, at or below the pre-registered 1.25x limit, and peak
within noise. Workspace list JSON improves 24.67%; workspace dict (+0.35%)
and text controls stay within the +5% / +0.5 MiB noise allowance. Shared-writer
matrix JSON controls from `evidence/matrix-controls4/` (session-summary sha
`50dd56bdd7a6812d7c280bacdea48acc5889f0ae912d26c15006db7a2da4fcca`, raw sha
`c6d3189f1eed078ab007ed109c0cd5ed74ca7ccfdd372fefb39120438667816d`) keep
identical output SHAs. Dense is +2.00% relative, passing the +5% relative
branch while above +0.5 MiB; sparse is +0.168 MiB, passing the +0.5 MiB
absolute branch while above 5% relative; each control passes when either the
relative +5% or absolute +0.5 MiB branch is met. Output SHAs match on all cells:
single list `b4028652...`, dict `15b90626...`, workspace list `43d64954...`,
workspace dict `2d5a94ab...`, matrix dense `93fa00db...`, sparse
`ff4c1fbf...`; text SHAs unchanged. An earlier matrix sparse control session
showed dense wall ratio 1.185x (close to 1.25x) on an effectively unchanged
matrix path; final session ratios are 0.651x dense and 0.796x sparse. All
figures are one-host observations, not bounds.

## 3. Design constraints and risks

- **Exact encoder flags and escaping.** The caller's encoder still serializes
  every non-placeholder character and scalar. Only large string payloads are
  replaced with quote marks and chunks produced with
  `encode_basestring_ascii`, which matches `ensure_ascii=True` per code point.
  All callers currently use `ensure_ascii=True, indent=2, sort_keys=False`;
  enabling the flag on a caller with different string-escape flags would need
  a matching encoder callback or must stay off. The flag is passed only by
  the two runs emitters whose flags are fixed.
- **Placeholder safety and key order.** One random ASCII prefix per row is
  checked once against every string/key in the row; a collision regenerates
  the prefix. Tokens are prefix plus counter and never appear in output, so
  output bytes remain deterministic. Key placeholders depend on
  `sort_keys=False`; callers who opt in must keep `sort_keys=False` (streaming
  stays off for any caller using `sort_keys=True`), because placeholder keys
  would sort differently from originals. Circular or very deeply nested rows
  fail during the recursive rewrite checks with RecursionError after the row
  comma and indent are written but before any encoded row content, rather than
  partway through the row, which is disclosed alongside the existing encoder
  error timing.
- **Container copy cost.** Rows with large strings copy every container
  (dict/list/tuple) in the row while sharing scalar values; the huge string
  itself is referenced, not copied. Rows without large strings do no copy and
  keep the existing loop.
- **Shared writer boundaries.** Workspace matrix JSON keeps
  `stream_large_strings=False`, preserving its current bytes and memory path;
  workspace runs JSON opts in and is measured as a control. The helper never
  changes header keys, row order, separators, list indentation, newline rule
  or flush behavior.
- **Error timing.** Nonfinite values in single-manifest metadata still raise
  `ValueError` through the encoder; placeholder prep and chunk streaming can
  leave a partial prefix on mid-write failure as the existing streaming
  writer already can. Closed/broken stdout behavior stays with the existing
  flow; tests pin the nonfinite error and existing broken-pipe coverage.
- **Residuals.** Loader/model/source bytes (about 96 MiB) and row retention
  remain; workspace matrix large scalar limits remain; text mode serialization
  term (~32 MiB) remains a separate C0 residual/unit; no memory bound is
  claimed.

## 4. Rejected alternatives

- **Remove only the newline-replace copy.** Known fail: about 128 MiB remains
  on single list JSON (around 20% cut, below the 25% threshold).
- **Enable large-string streaming for the matrix JSON route too.** The
  matrix route shares the writer, but large matrix cell strings are outside
  this C-runs unit and its dense/sparse controls show small allocation noise;
  keep matrix default false and record its large-scalar limit as residual.
- **Build a whole new JSON encoder or change text mode.** Unneeded for byte
  parity; the placeholder plus per-code-point string streaming keeps the
  existing encoder as the single contract owner.
- **Change caps, limits, loader or public flags.** Outside scope and would
  trigger security/public-behavior reclassification.

## 5. Tests and verification plan

- New module `tests/test_runs_large_string_streaming.py` (9 tests):
  whole-document parity for large dict/list/nested metadata, key threshold
  boundaries (4095/4096), large object keys, >65536-char escape/control/
  non-ASCII/astral strings crossing chunk boundaries, bounded write lengths,
  placeholder absence, forced prefix-collision regeneration with patched
  `os.urandom`, stream flag off existing path, workspace `allow_nan=True`
  NaN beside a large string, nonfinite ValueError through the writer, closed
  and broken stdout on the streamed path, and one row with 4000 large strings
  whose streamed time is checked relative to the flag-off path rather than a
  fixed ceiling; plus existing
  `tests/test_runs_metadata_streamed.py`, `tests/test_cli.py` and
  `tests/test_matrix_cell_streamed.py` stay green.
- Additional tracked tests in the implementation PR: both CLI and workspace
  routes with large metadata fixtures and base/current raw-byte parity,
  workspace matrix controls unchanged, release-pin/large-token pins updated
  where they cover the writer's limits, counts refresh for new nodes, docs
  contract, public text checker, full suite with pinned bases, 3.12
  confirmation and controls rerun on final merged base, native CI Linux and
  Windows 3.10/3.14 and macOS 3.12.
- No claim extension: 3.12 observed figures only, no 3.13+ claim; no new
  public limits, flags, errors, schema, API, budget, P7 or 300 MiB / 2.5x
  claim.

## 6. Documentation changes

The docs-first PR adds this RFC and amends the large-scalar/list-replace
residual pointers in `docs/runs-metadata-output-rfc.md` and
`docs/runs-text-mode-output-rfc.md` to point here. The implementation PR
updates `docs/scale-measurement.md` to present tense with delivered 3.12
figures, workspace/matrix controls and the remaining matrix/text residuals,
without extending any claim.
