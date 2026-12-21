# Tutorial: bulk authoring a real research summary (Celeste-RL)

This tutorial builds a FlagMark experiment from five public Celeste-RL aggregate and report
files, authors 7 runs, 17 results and 3 claims with one `author-batch` command, and then walks
through an intended metric change, stale claim prose and an honest provenance assurance report.
An optional section at the end resolves one declared provenance pin in an isolated copy and
shows the verified-match, mismatch and source-absent outcomes.

> **FlagMark 0.2.0a2.** `author-batch`, `claim-review` and `assurance` are included in the
> published `flagmark==0.2.0a2` package. Install into a fresh environment and check the version:
>
> ```bash
> python -m venv /tmp/flagmark-tutorial-venv
> /tmp/flagmark-tutorial-venv/bin/pip install "flagmark==0.2.0a2"
> export PATH="/tmp/flagmark-tutorial-venv/bin:$PATH"
> flagmark --version    # prints flagmark 0.2.0a2
> ```

The fixture generator `scripts/make_celeste_fixture.py` used in section 2 lives in the FlagMark
repository checkout and is not shipped in the published wheel. A pip-only reader needs a FlagMark
repository checkout for that generator step.

The bash walkthrough was run on Linux with Python 3.12 from a clean wheel install. Section 7
gives the complete PowerShell 7 walkthrough for Windows, including its unsupported and
untested cases. `tests/test_celeste_windows.py` runs the PowerShell init, batch, claim-review,
variation, restore and pin-binding sequence on the Windows CI matrix with a synthetic five-file
Celeste-shaped fixture and the current candidate package installed by CI; the public Celeste-RL
GitHub clone and the published `0.2.0a2` PyPI install line are not executed in CI.

## 1. Get the pinned public Celeste-RL checkout

Celeste-RL is read-only input here. Clone its public repository at the pinned commit:

```bash
git clone https://github.com/shihaab453/celeste-rl.git /tmp/celeste-rl
git -C /tmp/celeste-rl checkout 750a166dff1cc4fd796c3e328dd26dd77d2e76eb
```

The public checkout has aggregate JSON and reports only. It does not contain raw training logs,
evaluations or checkpoints, and this tutorial never trains, loads models, deserialises
checkpoints or runs the game. It copies no game assets and no private files.

## 2. Generate the public fixture

`scripts/make_celeste_fixture.py` lives in the FlagMark repository checkout and is not shipped
in the published wheel, so a pip-only reader needs a checkout for this generator step. From the
FlagMark checkout, run the fixture generator:

```bash
python scripts/make_celeste_fixture.py --source /tmp/celeste-rl --out /tmp/flagmark-celeste
```

The generator checks the git commit and SHA-256 digest of the five selected public files,
copies them under `/tmp/flagmark-celeste/experiment/docs/` and writes one
`/tmp/flagmark-celeste/batch.json`. It refuses an existing output path (including a symlink), an
output path inside the Celeste-RL checkout, a different commit, or any changed source file. It
never writes to the Celeste-RL checkout.

The five files are:

- `docs/results/mixed-self-distillation-ppo.json`
- `docs/results/mixed-self-distillation-clone.json`
- `docs/results/ppo-anchor-tiebreak.json`
- `docs/technical-report.md`
- `docs/room1-retention-pilot.md`

The batch contains 7 runs (4 lineage runs and 3 `analysis-summary` runs), 17 results, 3 claims
and 9 declared provenance pins. Only one pin (`clone_analysis` in the PPO summary) names a
copied artifact; the other eight name upstream analyzer, plan, declaration or pilot sources that
are not present in the fixture.

## 3. Initialize and author in one batch

```bash
flagmark experiment init /tmp/flagmark-celeste/experiment \
  --id celeste-rl-case-study --name "Celeste-RL FlagMark case study"
flagmark experiment author-batch /tmp/flagmark-celeste/experiment \
  --file /tmp/flagmark-celeste/batch.json --json
```

`init` records the five copied files already present in the folder. `author-batch` verifies
those artifacts are unchanged, then atomically adds all 7 runs, 17 results and 3 claims. The
output (with the backup path abbreviated here) is:

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": true,
  "dry_run": false,
  "written": true,
  "changed": {
    "runs": 7,
    "artifacts": 0,
    "results": 17,
    "evidence": 3,
    "relationships": 0
  },
  "unchanged": {
    "runs": 0,
    "artifacts": 5,
    "results": 0,
    "evidence": 0,
    "relationships": 0
  },
  "backup": "/tmp/flagmark-celeste/experiment/runevidence.json.bak",
  "exit_code": 0
}
```

Validate the result:

```bash
flagmark experiment validate /tmp/flagmark-celeste/experiment --strict
```

```text
Checking /tmp/flagmark-celeste/experiment/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
```

Check current claim review and evidence assurance:

```bash
flagmark experiment claim-review /tmp/flagmark-celeste/experiment
flagmark experiment assurance /tmp/flagmark-celeste/experiment
```

`claim-review` reports `Claim review outstanding: 0 of 3`, `Artifact integrity: passed`,
`Source values: checked and passed` and `Scientific validity: not evaluated`. `assurance`
reports:

```text
Assurance categories:
  recorded and byte-verified present artifacts: 5
  recorded metric values with verified locator: 17
  declared unverified provenance pins: 8
  unsupported or unknown upstream evidence: 0
Scientific validity: not evaluated
```

The assurance report shows all 3 analysis summaries with their source artifacts, contributing
runs and result locators. The one verified pin (`clone_analysis`) matches the copied clone JSON
bytes; the other eight remain `declared_unverified` because their source files are not in the
fixture. They are never shown as a complete verified chain.

## 4. Change a metric and review the claim prose

Make a separate copy so the clean fixture stays intact, then change the clone median from
`0.7772` to `0.7773` in the copied JSON only:

```bash
cp -a /tmp/flagmark-celeste /tmp/flagmark-celeste-variation
cp /tmp/flagmark-celeste-variation/experiment/runevidence.json \
  /tmp/flagmark-celeste-variation/before.json
python - <<'PY'
from pathlib import Path
p = Path("/tmp/flagmark-celeste-variation/experiment/docs/results/mixed-self-distillation-clone.json")
p.write_text(p.read_text().replace('"median_sd_retained_share": 0.7772',
                                   '"median_sd_retained_share": 0.7773', 1))
PY
flagmark experiment validate /tmp/flagmark-celeste-variation/experiment --strict
```

Validation exits `1` with `hash-mismatch`, `result-value-mismatch [clone-retained-share-median]`
and `claim-at-risk [claim-mixed-copy-retention]`.

Accept the intended byte change with `rehash`:

```bash
flagmark experiment rehash /tmp/flagmark-celeste-variation/experiment \
  id:docs-results-mixed-self-distillation-clone.json
```

`rehash` updates the recorded digest and result value (`0.7772 -> 0.7773`) and says which claim
to re-read. Validation is green again, but the claim sentence still says `0.7772`. Review it
against the earlier manifest copy:

```bash
flagmark experiment claim-review /tmp/flagmark-celeste-variation/experiment \
  --before /tmp/flagmark-celeste-variation/before.json
```

The text report names the exact claim, its source, the old and new values, the changed artifact
digests and whether the old or new literal appears in the claim text:

```text
Claim review outstanding: 1 of 3
Scientific validity: not evaluated
Mode: authoritative before/after recorded-diff

Claim "claim-mixed-copy-retention": needs human text review [["dependency_changed"]]
  source: "docs/results/mixed-self-distillation-clone.json; docs/technical-report.md; docs/room1-retention-pilot.md"
  claim text: "The mixed self-distillation copy stage recorded per-lineage Room 1 retained shares of 0.8078, 0.7726, 0.7819 and 0.7232, with a median retained share of 0.7772."
  result "clone-retained-share-median" "median_sd_retained_share": 0.7772 -> 0.7773 (artifact "docs/results/mixed-self-distillation-clone.json", locator "/decision/median_sd_retained_share")
  artifact "docs-results-mixed-self-distillation-clone.json": "docs/results/mixed-self-distillation-clone.json" sha256 "5ed82271f9f115f55bc39efd20303a684044f751ab14f6a6a5a768af0c6d122c" -> "c3ba53e82f54f7923dfbfdc6a0ddbb9761eeebb4bc3036eec19afaa578668068"
  heuristic literal check: result "clone-retained-share-median" old_value=0.7772 literal_in_claim_text=True, new_value=0.7773 literal_in_claim_text=False
```

`claim-review` never rewrites prose. A human decides whether and how to update the claim text
and whether the recorded value is justified. The existing manual route remains valid: update the
claim by hand with `flagmark experiment evidence edit` (or restore the original metric), then
rerun `validate --strict`. The `--before` report is a diff against that saved snapshot: it
continues to list a claim whose recorded values and prose changed relative to the old snapshot,
even after the prose is updated. To check the current manifest, run
`flagmark experiment claim-review PATH` without `--before`; `--gate` there exits `1` only while a
current-context review candidate or integrity failure remains. In a change-review job, compare
the new manifest against the old snapshot with `--before ... --gate` while the change awaits
human review, then refresh the saved baseline once the prose edit is accepted.

Optionally, the same human-supplied wording change can be bound to the exact reviewed manifest
bytes with `claim-correct`. The numeric change below is only an illustrative human-supplied
wording edit for an already rehashed recorded value (`0.7772` to `0.7773`); it is not a scientific
correction, a finding that the old value was scientifically wrong, or an assessment that the new
value is justified. `claim-correct` never generates prose, substitutes numbers, changes recorded
results or clears review candidates, and its output reports
`human_review: "human_supplied_claim_text"`, `evidence_verification: "not_performed"` and
`scientific_validity: "not_evaluated"`. `claim-correct` is newer than the published `0.2.0a2`
alpha; run this optional section from a source checkout that includes it or a later release.

Compute the exact current manifest digest and write the four-key plan:

```bash
MANIFEST_SHA=$(sha256sum /tmp/flagmark-celeste-variation/experiment/runevidence.json | awk '{print $1}')
cat > /tmp/flagmark-celeste-variation/claim-correct-plan.json <<EOF
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-mixed-copy-retention",
  "expected_manifest_sha256": "$MANIFEST_SHA",
  "claim": "The mixed self-distillation copy stage recorded per-lineage Room 1 retained shares of 0.8078, 0.7726, 0.7819 and 0.7232, with a median retained share of 0.7773."
}
EOF
flagmark experiment claim-correct /tmp/flagmark-celeste-variation/experiment \
  --plan /tmp/flagmark-celeste-variation/claim-correct-plan.json --dry-run --json
```

Preview takes no lock, writes nothing and creates no backup. `--json` emits one
`runevidence-claim-correct-v1` document with `dry_run: true`, `written: false`, `changed: true`,
`backup: null`, `backup_created: false`, the current and prospective manifest digests, and
`human_review: "human_supplied_claim_text"`, `evidence_verification: "not_performed"`,
`scientific_validity: "not_evaluated"`. To apply the exact same reviewed plan, run with
`--apply` instead of `--dry-run`:

```bash
flagmark experiment claim-correct /tmp/flagmark-celeste-variation/experiment \
  --plan /tmp/flagmark-celeste-variation/claim-correct-plan.json --apply --json
```

`--apply` takes the folder admission lock where supported, verifies the current manifest bytes
still match the plan digest, validates the edit with the existing evidence-edit rules, creates or
reuses the next backup generation (here `runevidence.json.bak.2`, with `backup_created: true`),
and atomically replaces the manifest. The manifest now contains the supplied claim text while all
other claim fields, results, artifacts, relationships and source files remain unchanged. A plan
whose expected digest does not match current bytes refuses `STALE_MANIFEST` with exit `2`, no
write and no backup, including after any intervening edit or after reusing an already-applied
plan without refreshing the digest. `validate --strict` is green again, while
`claim-review --before /tmp/flagmark-celeste-variation/before.json --gate` still lists the changed
claim until the saved baseline is refreshed. To verify the updated current text, run
`claim-review` without `--before`; it reports the new claim prose and `Scientific validity: not
evaluated`, not a scientific verdict.

In the current source tree (proposed `0.2.0a3`, unpublished), human-readable plan, check and
footer messages from `flagmark experiment ...` use FlagMark command spellings where a command
prints a command hint (for example `Next: flagmark experiment validate` and
`flagmark experiment rehash` hints). In the published `0.2.0a2` package, experiment commands
that print legacy command hints still use the `runevidence` spellings under both entry points,
so the capture in section 5.2 shows `Next: runevidence validate ...`; `author-batch` already
printed `Next: flagmark experiment validate` under both entry points, and workspace commands
have no `Next:` hint lines. Legacy `runevidence` output keeps its historical spellings, and JSON
`hint` and `note` fields stay byte-identical to legacy JSON. Behavior and exit codes are
unchanged.

After this intended change, `flagmark experiment assurance` also shows the PPO summary's
`clone_analysis` pin as `declared_mismatch` (the recorded clone digest changed while the
declared pin stayed at the old digest), and `declared unverified provenance pins` becomes `9`.
That is the honest distinction between declared provenance and verified present bytes.

## 5. Optional: resolve one declared provenance pin

The main flow leaves eight provenance pins as declarations only. This optional section shows
how to upgrade one declared pin (the PPO evaluation plan) to a present, digest-matched
artifact, and what a mismatch looks like. It works only on disposable copies under `/tmp`,
never downloads a private or remote file, never changes `/tmp/celeste-rl` or the clean fixture,
and never loads checkpoints or executes the plan. The commands use the existing `author-batch`,
`run --edit`, `assurance --json` and `validate --strict` facilities in `flagmark==0.2.0a2`.

Keep four ideas separate:

- **Declaration**: the pin records the expected upstream SHA-256 in run metadata. By itself it
  proves nothing about local bytes.
- **Presence**: copying a file into the experiment folder makes bytes present, but until
  `author-batch` records it as an artifact, FlagMark has no recorded digest for it and the pin
  stays declared-only.
- **Matched digest**: a present, byte-verified artifact whose recorded SHA-256 equals the
  declared pin. Only then does assurance report `verified_present_bytes`. A different digest
  is reported as `declared_mismatch`, not as verified.
- **Scientific validity**: always `not_evaluated`. Matching bytes do not prove that the plan
  was executed, that commit history is intact, or that a research claim is true.

The optional section uses POSIX `cp`, `mkdir`, `sha256sum` and here-docs. Section 7.5 gives
the Windows PowerShell 7 equivalent for the current candidate using `Copy-Item`,
`New-Item -ItemType Directory`, `Get-FileHash -Algorithm SHA256`, `pin-bind` and direct JSON
writes. The published `0.2.0a2` manual `run --edit` helper below is not separately executed on
Windows.

The published `0.2.0a2` alpha uses the manual helper and `run --edit` shown below because it
predates the explicit command. The current source tree also includes
`flagmark experiment pin-bind PATH --plan PLAN.json [--apply] [--dry-run] [--json]`, which
keeps the artifact-add stage but replaces the manual metadata edit with a reviewed five-key
plan bound to the exact manifest digest, a pre-backup artifact-byte check and an atomic
metadata update. On the same identifiers and manifest digest, the tutorial's artifact-add
batch file is 10 lines and 211 bytes, the manual helper is 20 lines and 707 bytes, its
whole-metadata edit payload is 38 lines and 1,386 bytes, and the pretty-printed binding plan
is 7 lines and 267 bytes. The plan never rewrites the declared digest or fetches a file and
reports `scientific_validity: "not_evaluated"`; see
[Local provenance-pin binding](claim-review-and-assurance.md#local-provenance-pin-binding).
The steps below remain a complete manual route for both the published alpha and this tree.

Record the source-file and clean-fixture digests so you can verify they stay unchanged:

```bash
sha256sum /tmp/celeste-rl/config/campaign-mixed-self-distillation-ppo-eval.json \
  /tmp/flagmark-celeste/experiment/runevidence.json \
  > /tmp/flagmark-pin-source-before.sha256
```

Save a small report summarizer under `/tmp` so each outcome prints the same fields:

```bash
cat > /tmp/flagmark-pin-summary.py <<'PY'
import json
import sys

report = json.load(open(sys.argv[1], encoding="utf-8"))
summary = report["summary"]
for key in (
    "artifacts_byte_verified",
    "provenance_pins_total",
    "provenance_pins_verified_present_bytes",
    "provenance_pins_declared_unverified",
    "provenance_pins_mismatch",
):
    print(f"{key}: {summary[key]}")
pin = next(
    item for item in report["provenance_pins"]
    if item["run_id"] == "ppo-control-summary" and item["name"] == "evaluation_plan"
)
for key in (
    "status", "artifact_id", "declared_sha256",
    "recorded_artifact_sha256", "assurance_level", "reason", "mismatch",
):
    print(f"pin {key}: {pin.get(key)}")
print("scientific_validity:", report["scientific_validity"])
PY
```

### 5.1 Source absent: declaration only

Check the clean fixture before any local plan file is added:

```bash
flagmark experiment validate /tmp/flagmark-celeste/experiment --strict
echo "validate exit: $?"
flagmark experiment assurance /tmp/flagmark-celeste/experiment --json \
  > /tmp/flagmark-celeste-assurance-base.json
echo "assurance exit: $?"
python /tmp/flagmark-pin-summary.py /tmp/flagmark-celeste-assurance-base.json
```

```text
Checking /tmp/flagmark-celeste/experiment/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
validate exit: 0
assurance exit: 0
artifacts_byte_verified: 5
provenance_pins_total: 9
provenance_pins_verified_present_bytes: 1
provenance_pins_declared_unverified: 8
provenance_pins_mismatch: 0
pin status: declared_unverified
pin artifact_id: None
pin declared_sha256: 0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408
pin recorded_artifact_sha256: None
pin assurance_level: declared_unverified_provenance_pin
pin reason: no present artifact_id names the pinned source
pin mismatch: None
scientific_validity: not_evaluated
```

The pin records a declared digest, but no artifact is bound to it and no local bytes are
recorded. `validate --strict` exits 0 because the manifest and the five copied artifacts are
consistent; it does not turn a declaration into verified provenance.

### 5.2 Supply a matching local plan copy

Copy the clean fixture and the public plan file from the pinned Celeste-RL checkout:

```bash
cp -a /tmp/flagmark-celeste /tmp/flagmark-celeste-pin
mkdir -p /tmp/flagmark-celeste-pin/experiment/upstream
cp /tmp/celeste-rl/config/campaign-mixed-self-distillation-ppo-eval.json \
  /tmp/flagmark-celeste-pin/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
sha256sum /tmp/flagmark-celeste-pin/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
```

```text
0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408  /tmp/flagmark-celeste-pin/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
```

Its digest matches the declared `evaluation_plan` pin on run `ppo-control-summary`. The file is
present now, but the pin is still `declared_unverified`: presence alone is not a recorded
artifact. Add it with a one-artifact batch; FlagMark reads the bytes itself and records the
digest and size:

```bash
cat > /tmp/flagmark-celeste-pin/add-plan-artifact.json <<'EOF'
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [
    {
      "id": "ppo-evaluation-plan",
      "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
      "kind": "config"
    }
  ]
}
EOF
flagmark experiment author-batch /tmp/flagmark-celeste-pin/experiment \
  --file /tmp/flagmark-celeste-pin/add-plan-artifact.json --json
echo "batch exit: $?"
```

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": true,
  "dry_run": false,
  "written": true,
  "changed": {
    "runs": 0,
    "artifacts": 1,
    "results": 0,
    "evidence": 0,
    "relationships": 0
  },
  "unchanged": {
    "runs": 0,
    "artifacts": 0,
    "results": 0,
    "evidence": 0,
    "relationships": 0
  },
  "backup": "/tmp/flagmark-celeste-pin/experiment/runevidence.json.bak.2",
  "exit_code": 0
}
```

```text
batch exit: 0
```

Now tie the recorded artifact to the declared pin. `run --edit` replaces the whole top-level
`metadata` field, so prepare its input from the recorded metadata and change only the pin's
`artifact_id`; the declared digest, note and every unrelated metadata key stay intact:

```bash
cat > /tmp/flagmark-bind-pin.py <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
experiment = root / "experiment"
manifest = json.loads((experiment / "runevidence.json").read_text(encoding="utf-8"))
run = next(item for item in manifest["runs"] if item["id"] == "ppo-control-summary")
metadata = run["metadata"]
pin = next(
    item for item in metadata["provenance_pins"]
    if item["name"] == "evaluation_plan"
)
assert pin["sha256"] == "0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408"
pin["artifact_id"] = "ppo-evaluation-plan"
(root / "bind-pin.json").write_text(
    json.dumps({"id": "ppo-control-summary", "metadata": metadata}, indent=2) + "\n",
    encoding="utf-8",
    newline="\n",
)
PY
python /tmp/flagmark-bind-pin.py /tmp/flagmark-celeste-pin
flagmark experiment run /tmp/flagmark-celeste-pin/experiment --edit \
  --file /tmp/flagmark-celeste-pin/bind-pin.json
echo "run exit: $?"
flagmark experiment validate /tmp/flagmark-celeste-pin/experiment --strict
echo "validate exit: $?"
flagmark experiment assurance /tmp/flagmark-celeste-pin/experiment --json \
  > /tmp/flagmark-celeste-pin/assurance.json
echo "assurance exit: $?"
python /tmp/flagmark-pin-summary.py /tmp/flagmark-celeste-pin/assurance.json
```

```text
Wrote /tmp/flagmark-celeste-pin/experiment/runevidence.json
Next: runevidence validate /tmp/flagmark-celeste-pin/experiment
run exit: 0
Checking /tmp/flagmark-celeste-pin/experiment/runevidence.json
OK: 0 errors, 0 warnings (exit 0)
validate exit: 0
assurance exit: 0
artifacts_byte_verified: 6
provenance_pins_total: 9
provenance_pins_verified_present_bytes: 2
provenance_pins_declared_unverified: 7
provenance_pins_mismatch: 0
pin status: verified_present_bytes
pin artifact_id: ppo-evaluation-plan
pin declared_sha256: 0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408
pin recorded_artifact_sha256: 0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408
pin assurance_level: recorded_and_byte_verified_present_artifact
pin reason: None
pin mismatch: None
scientific_validity: not_evaluated
```

The capture above is from the published `0.2.0a2` flow, so its `Next:` line shows the legacy
`runevidence validate` spelling; in the current source tree (proposed `0.2.0a3`) the same line
under `flagmark experiment ...` reads `Next: flagmark experiment validate`.

The pin is now `verified_present_bytes` because the present artifact's bytes were checked and
its recorded digest equals the declared pin. That upgrade is limited to hash agreement: it does
not prove that the plan was used, that the commit ancestry is public, or that the claim is
scientifically valid.

### 5.3 Supply a mismatching local copy

Use a second disposable copy and change one byte of the local plan copy only:

```bash
cp -a /tmp/flagmark-celeste /tmp/flagmark-celeste-pin-mismatch
mkdir -p /tmp/flagmark-celeste-pin-mismatch/experiment/upstream
cp /tmp/celeste-rl/config/campaign-mixed-self-distillation-ppo-eval.json \
  /tmp/flagmark-celeste-pin-mismatch/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
printf '\n' >> /tmp/flagmark-celeste-pin-mismatch/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
sha256sum /tmp/flagmark-celeste-pin-mismatch/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
```

```text
dfb1c4f9678193403339374ac4d1bc4ae4756b7ffef27167ede66a6a9584e2d4  /tmp/flagmark-celeste-pin-mismatch/experiment/upstream/campaign-mixed-self-distillation-ppo-eval.json
```

This digest differs from the declared pin, and `/tmp/celeste-rl` is untouched. Reuse the batch
file to record the local copy, bind the pin with the same helper, and inspect the result:

```bash
flagmark experiment author-batch /tmp/flagmark-celeste-pin-mismatch/experiment \
  --file /tmp/flagmark-celeste-pin/add-plan-artifact.json --json
echo "batch exit: $?"
python /tmp/flagmark-bind-pin.py /tmp/flagmark-celeste-pin-mismatch
flagmark experiment run /tmp/flagmark-celeste-pin-mismatch/experiment --edit \
  --file /tmp/flagmark-celeste-pin-mismatch/bind-pin.json
echo "run exit: $?"
flagmark experiment validate /tmp/flagmark-celeste-pin-mismatch/experiment --strict
echo "validate exit: $?"
flagmark experiment assurance /tmp/flagmark-celeste-pin-mismatch/experiment --json \
  > /tmp/flagmark-celeste-pin-mismatch/assurance.json
echo "assurance exit: $?"
python /tmp/flagmark-pin-summary.py /tmp/flagmark-celeste-pin-mismatch/assurance.json
```

The batch reports `"ok": true` with one changed artifact, `run --edit` exits 0, and
`validate --strict` still exits 0 because the manifest and the recorded artifact bytes are
consistent. The assurance report shows the mismatch instead of a verified pin:

```text
batch exit: 0
run exit: 0
validate exit: 0
assurance exit: 0
artifacts_byte_verified: 6
provenance_pins_total: 9
provenance_pins_verified_present_bytes: 1
provenance_pins_declared_unverified: 8
provenance_pins_mismatch: 1
pin status: declared_mismatch
pin artifact_id: ppo-evaluation-plan
pin declared_sha256: 0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408
pin recorded_artifact_sha256: dfb1c4f9678193403339374ac4d1bc4ae4756b7ffef27167ede66a6a9584e2d4
pin assurance_level: declared_unverified_provenance_pin
pin reason: declared sha256 differs from the verified artifact sha256
pin mismatch: True
scientific_validity: not_evaluated
```

The mismatched pin remains unverified under `declared_unverified_provenance_pin`, with
`provenance_pins_mismatch: 1` and no false verified claim. Do not rewrite the declared pin's
`sha256` to match the mismatched local bytes; restore the matching copy or treat the difference
as a separate reviewed change. `validate --strict` is not a provenance-pin policy check.

FlagMark also refuses a caller-supplied digest in batch artifact input, so a reader cannot
declare a fake match by hand. This attempt exits 2 and writes nothing:

```bash
cat > /tmp/flagmark-celeste-pin/refused-batch.json <<'EOF'
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [
    {
      "id": "ppo-evaluation-plan-copy",
      "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
      "sha256": "0e1bff42d4fa6ccb7bbe0a8356d632f436ee1f28e2267d95767b0d973cbb7408"
    }
  ]
}
EOF
flagmark experiment author-batch /tmp/flagmark-celeste-pin/experiment \
  --file /tmp/flagmark-celeste-pin/refused-batch.json --json
echo "batch exit: $?"
```

```json
{
  "format": "runevidence-author-batch-v1",
  "ok": false,
  "error": "artifacts[0] has unknown key(s): 'sha256'",
  "exit_code": 2
}
```

```text
batch exit: 2
```

Finally confirm the source files and clean fixture stayed unchanged:

```bash
sha256sum -c /tmp/flagmark-pin-source-before.sha256
```

```text
/tmp/celeste-rl/config/campaign-mixed-self-distillation-ppo-eval.json: OK
/tmp/flagmark-celeste/experiment/runevidence.json: OK
```

| Outcome | Local bytes and artifact | `assurance --json` pin status | Verified pins | Scientific validity |
| --- | --- | --- | --- | --- |
| Source absent | No local plan file; no `artifact_id` | `declared_unverified` | 1 of 9 | `not_evaluated` |
| Present but unbound | Artifact recorded, pin has no `artifact_id` | `declared_unverified` | 1 of 9 | `not_evaluated` |
| Mismatch | Artifact recorded, digest differs from declaration | `declared_mismatch` | 1 of 9 | `not_evaluated` |
| Verified match | Artifact recorded, digest equals declaration | `verified_present_bytes` | 2 of 9 | `not_evaluated` |

## 6. What the green result does and does not mean

- FlagMark checked the copied files' bytes, the recorded values at their JSON pointers and the
  links from the three claims to their recorded results.
- It did not verify raw Celeste-RL training runs, evaluations or checkpoints, because they are
  not present. It did not check Celeste-RL's git commit ancestry.
- Declared provenance pins without present byte-verified artifacts stay declared-only.
- A clean `validate` or `claim-review` result means the recorded evidence is consistent with the
  manifest; it is not a scientific validity verdict.

Related documentation: [Authoring JSON files](authoring-files.md),
[Claim review and provenance assurance](claim-review-and-assurance.md) and
[CLI reference](cli-reference.md).

## 7. Windows PowerShell walkthrough

This is the PowerShell 7 (`pwsh`) walkthrough for sections 1 to 5. It uses disposable copies
under `$env:TEMP`, copies only the five pinned public Celeste-RL files, and never writes inside
the Celeste-RL checkout. The shared script `scripts/tutorial_celeste_windows.ps1` implements
the same commands and is executed by `tests/test_celeste_windows.py` on the Windows CI matrix.
That test pre-generates a synthetic five-file Celeste-shaped fixture in Python with
`write_fixture(..., expected_commit=None, expected_hashes=...)`, passes it to the shared script
with `-Fixture`, and uses the current candidate package installed by CI. The script's generator
branch is therefore not run in CI, and CI does not clone the public Celeste-RL repository or
run the published `0.2.0a2` PyPI install; both reader install choices are shown below and that
limit is stated explicitly.

Use PowerShell 7 (`pwsh`) so `Set-Content -Encoding utf8` writes UTF-8 without a byte order
mark. Windows PowerShell 5.1 writes a BOM for that encoding, and FlagMark JSON readers do not
accept a BOM in batch or plan JSON files, so the plan-writing steps below are not supported on
Windows PowerShell 5.1.

### 7.1 Install FlagMark in a fresh virtual environment

Run the walkthrough from the FlagMark checkout root. The generator script path is resolved from
that root.

```powershell
$ErrorActionPreference = "Stop"
$TutorialRoot = Join-Path $env:TEMP "flagmark-celeste-windows"
if (Test-Path -LiteralPath $TutorialRoot) {
    throw "Choose a new tutorial folder; $TutorialRoot already exists."
}
New-Item -ItemType Directory -Path $TutorialRoot | Out-Null
$Venv = Join-Path $TutorialRoot "venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"
$Flagmark = Join-Path $Venv "Scripts\flagmark.exe"
$Celeste = Join-Path $TutorialRoot "celeste-rl"
$Fixture = Join-Path $TutorialRoot "flagmark-celeste"
$Experiment = Join-Path $Fixture "experiment"
python -m venv $Venv
# Published alpha:
& $VenvPython -m pip install "flagmark==0.2.0a2"
# Or install the current checkout instead of the published alpha:
# & $VenvPython -m pip install .
& $Flagmark --version
```

`flagmark --version` prints `flagmark 0.2.0a2` for the published alpha and the current
checkout version when installed from source.

### 7.2 Get the pinned Celeste-RL checkout and generate the fixture

Celeste-RL is read-only input. Never pass a path under `$Celeste` as `--out`.

```powershell
git clone https://github.com/shihaab453/celeste-rl.git $Celeste
git -C $Celeste checkout 750a166dff1cc4fd796c3e328dd26dd77d2e76eb
$Generator = Join-Path (Get-Location).Path "scripts\make_celeste_fixture.py"
& $VenvPython $Generator --source $Celeste --out $Fixture
if ($LASTEXITCODE -ne 0) { throw "Fixture generation failed" }
```

The generator refuses an existing `$Fixture`, an output path inside `$Celeste`, a different
commit, or any changed source file. It writes `batch.json` and copies the five public files
under `$Experiment\docs\`. In CI the synthetic fixture is pre-generated in Python and passed
with `-Fixture`; the generator command itself is covered separately by
`tests/test_celeste_fixture.py`.

### 7.3 Initialize, author in one batch, validate, review and check assurance

```powershell
& $Flagmark experiment init $Experiment --id celeste-rl-case-study --name "Celeste-RL FlagMark case study"
if ($LASTEXITCODE -ne 0) { throw "init failed" }
& $Flagmark experiment author-batch $Experiment --file (Join-Path $Fixture "batch.json") --json
if ($LASTEXITCODE -ne 0) { throw "author-batch failed" }
& $Flagmark experiment validate $Experiment --strict
if ($LASTEXITCODE -ne 0) { throw "clean validation failed" }
& $Flagmark experiment claim-review $Experiment
if ($LASTEXITCODE -ne 0) { throw "clean claim-review failed" }
& $Flagmark experiment assurance $Experiment
if ($LASTEXITCODE -ne 0) { throw "clean assurance failed" }
```

Every command exits `0`. `author-batch` reports 7 changed runs, 17 changed results, 3 changed
evidence entries and 5 unchanged artifacts. `validate --strict` prints
`OK: 0 errors, 0 warnings (exit 0)`, `claim-review` reports `Claim review outstanding: 0 of 3`
and `Scientific validity: not evaluated`, and `assurance` reports 5 byte-verified artifacts,
17 verified result values, 8 declared unverified provenance pins and
`Scientific validity: not evaluated`. The `clone_analysis` pin is `verified_present_bytes`;
the other eight remain declarations only.

### 7.4 Change a metric, review the claim prose and restore

Make a disposable copy so the clean fixture stays intact:

```powershell
$Variation = Join-Path $TutorialRoot "flagmark-celeste-variation"
Copy-Item -LiteralPath $Fixture -Destination $Variation -Recurse
$VariationExperiment = Join-Path $Variation "experiment"
$Before = Join-Path $Variation "before.json"
$VariationManifest = Join-Path $VariationExperiment "runevidence.json"
Copy-Item -LiteralPath $VariationManifest -Destination $Before
$CloneJson = Join-Path $VariationExperiment "docs\results\mixed-self-distillation-clone.json"
$CloneText = [System.IO.File]::ReadAllText($CloneJson)
$OldLiteral = '"median_sd_retained_share": 0.7772'
$NewLiteral = '"median_sd_retained_share": 0.7773'
if (([regex]::Matches($CloneText, [regex]::Escape($OldLiteral))).Count -ne 1) {
    throw "The copied clone JSON does not contain the expected 0.7772 value once."
}
$CloneText = $CloneText.Replace($OldLiteral, $NewLiteral)
[System.IO.File]::WriteAllText($CloneJson, $CloneText, [System.Text.UTF8Encoding]::new($false))
& $Flagmark experiment validate $VariationExperiment --strict
if ($LASTEXITCODE -ne 1) { throw "validate should exit 1 after the metric change" }
& $Flagmark experiment rehash $VariationExperiment id:docs-results-mixed-self-distillation-clone.json
if ($LASTEXITCODE -ne 0) { throw "rehash failed" }
& $Flagmark experiment validate $VariationExperiment --strict
if ($LASTEXITCODE -ne 0) { throw "validate should exit 0 after rehash" }
& $Flagmark experiment claim-review $VariationExperiment --before $Before --gate
if ($LASTEXITCODE -ne 1) { throw "claim-review --before --gate should exit 1 while the claim awaits review" }
```

The first `validate --strict` exits `1` with `hash-mismatch`,
`result-value-mismatch [clone-retained-share-median]` and
`claim-at-risk [claim-mixed-copy-retention]`. `rehash` reports `0.7772 -> 0.7773` and names
`claim-mixed-copy-retention`. Validation then exits `0`, and `claim-review --before --gate`
exits `1` with `Claim review outstanding: 1 of 3` and
`Scientific validity: not evaluated`.

Optionally, bind the same human-supplied claim wording change to the reviewed manifest bytes
with the current candidate `claim-correct` command, which is newer than the published
`0.2.0a2` alpha. This is illustrative human-supplied wording, not a scientific correction or
verdict, and the command reports `human_review: "human_supplied_claim_text"`,
`evidence_verification: "not_performed"` and `scientific_validity: "not_evaluated"`:

```powershell
$ManifestSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $VariationManifest).Hash.ToLowerInvariant()
$ClaimPlan = @"
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-mixed-copy-retention",
  "expected_manifest_sha256": "$ManifestSha",
  "claim": "The mixed self-distillation copy stage recorded per-lineage Room 1 retained shares of 0.8078, 0.7726, 0.7819 and 0.7232, with a median retained share of 0.7773."
}
"@
$ClaimPlanPath = Join-Path $Variation "claim-correct-plan.json"
Set-Content -LiteralPath $ClaimPlanPath -Value $ClaimPlan -Encoding utf8
& $Flagmark experiment claim-correct $VariationExperiment --plan $ClaimPlanPath --dry-run --json
if ($LASTEXITCODE -ne 0) { throw "claim-correct preview failed" }
& $Flagmark experiment claim-correct $VariationExperiment --plan $ClaimPlanPath --apply --json
if ($LASTEXITCODE -ne 0) { throw "claim-correct apply failed" }
& $Flagmark experiment validate $VariationExperiment --strict
if ($LASTEXITCODE -ne 0) { throw "validate after claim-correct failed" }
```

Preview writes nothing and creates no backup; `--apply` checks the manifest digest, saves a
backup generation and replaces exactly that claim text. Restore both the original clone JSON
and the saved pre-change manifest, then confirm the clean state again:

```powershell
Copy-Item -LiteralPath (Join-Path $Experiment "docs\results\mixed-self-distillation-clone.json") -Destination $CloneJson -Force
Copy-Item -LiteralPath $Before -Destination $VariationManifest -Force
& $Flagmark experiment validate $VariationExperiment --strict
if ($LASTEXITCODE -ne 0) { throw "validate restored fixture failed" }
& $Flagmark experiment claim-review $VariationExperiment
if ($LASTEXITCODE -ne 0) { throw "claim-review restored fixture failed" }
```

The restored copy matches the clean fixture: validation exits `0`, `claim-review` reports
`Claim review outstanding: 0 of 3` and `Scientific validity: not evaluated`.

### 7.5 Optional provenance pin resolution on Windows

This Windows section uses the current candidate `pin-bind` command, which is newer than the
published `0.2.0a2` alpha. The manual `run --edit` route in section 5 remains available for the
published alpha. Every copy stays under `$TutorialRoot`; the plan file is only read from
`$Celeste`, never written there.

Record the source plan and clean fixture digests, then inspect the source-absent baseline:

```powershell
$PlanSource = Join-Path $Celeste "config\campaign-mixed-self-distillation-ppo-eval.json"
$SourcePlanHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $PlanSource).Hash
$CleanManifestHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Experiment "runevidence.json")).Hash
$AssuranceBase = & $Flagmark experiment assurance $Experiment --json
if ($LASTEXITCODE -ne 0) { throw "assurance base failed" }
$AssuranceBasePath = Join-Path $TutorialRoot "assurance-base.json"
Set-Content -LiteralPath $AssuranceBasePath -Value $AssuranceBase -Encoding utf8
$BaseReport = (Get-Content -Raw -LiteralPath $AssuranceBasePath) | ConvertFrom-Json
$BaseReport.summary
$BasePin = @($BaseReport.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
$BasePin | Select-Object status, artifact_id, assurance_level
$BaseReport.scientific_validity
```

The baseline reports 5 byte-verified artifacts, 9 provenance pins total, 1
`verified_present_bytes` pin, 8 `declared_unverified` pins and 0 mismatches. The
`evaluation_plan` pin on `ppo-control-summary` is `declared_unverified` with no `artifact_id`
and `scientific_validity` is `not_evaluated`.

Copy the clean fixture and the public local plan file into an isolated copy, record the plan
as an artifact, then preview and apply the pin binding:

```powershell
$PinRoot = Join-Path $TutorialRoot "flagmark-celeste-pin"
Copy-Item -LiteralPath $Fixture -Destination $PinRoot -Recurse
$PinExperiment = Join-Path $PinRoot "experiment"
$PinUpstream = Join-Path $PinExperiment "upstream"
New-Item -ItemType Directory -Path $PinUpstream | Out-Null
$PinPlanCopy = Join-Path $PinUpstream "campaign-mixed-self-distillation-ppo-eval.json"
Copy-Item -LiteralPath $PlanSource -Destination $PinPlanCopy
(Get-FileHash -Algorithm SHA256 -LiteralPath $PinPlanCopy).Hash
$AddPlan = @'
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [
    {
      "id": "ppo-evaluation-plan",
      "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
      "kind": "config"
    }
  ]
}
'@
$AddPlanPath = Join-Path $PinRoot "add-plan-artifact.json"
Set-Content -LiteralPath $AddPlanPath -Value $AddPlan -Encoding utf8
& $Flagmark experiment author-batch $PinExperiment --file $AddPlanPath --json
if ($LASTEXITCODE -ne 0) { throw "author-batch add plan failed" }
$PinManifest = Join-Path $PinExperiment "runevidence.json"
$PinManifestSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $PinManifest).Hash.ToLowerInvariant()
$PinPlan = @"
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "$PinManifestSha"
}
"@
$PinPlanPath = Join-Path $PinRoot "pin-bind-plan.json"
Set-Content -LiteralPath $PinPlanPath -Value $PinPlan -Encoding utf8
& $Flagmark experiment pin-bind $PinExperiment --plan $PinPlanPath --dry-run --json
if ($LASTEXITCODE -ne 0) { throw "pin-bind preview failed" }
& $Flagmark experiment pin-bind $PinExperiment --plan $PinPlanPath --apply --json
if ($LASTEXITCODE -ne 0) { throw "pin-bind apply failed" }
& $Flagmark experiment validate $PinExperiment --strict
if ($LASTEXITCODE -ne 0) { throw "validate bound pin failed" }
$PinAssurance = & $Flagmark experiment assurance $PinExperiment --json
if ($LASTEXITCODE -ne 0) { throw "assurance bound pin failed" }
$PinAssurancePath = Join-Path $PinRoot "assurance.json"
Set-Content -LiteralPath $PinAssurancePath -Value $PinAssurance -Encoding utf8
$PinReport = (Get-Content -Raw -LiteralPath $PinAssurancePath) | ConvertFrom-Json
$PinReport.summary
$MatchedPin = @($PinReport.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
$MatchedPin | Select-Object status, artifact_id, assurance_level
$PinReport.scientific_validity
```

For a matching copy the digest printed by `Get-FileHash` equals the declared pin digest. The
batch reports one changed artifact, `pin-bind --dry-run` writes nothing, `pin-bind --apply`
exits `0`, and `validate --strict` exits `0`. Assurance then reports 6 byte-verified artifacts,
2 `verified_present_bytes` pins, 7 `declared_unverified` pins, 0 mismatches, pin status
`verified_present_bytes`, artifact `ppo-evaluation-plan` and
`scientific_validity: not_evaluated`.

For a mismatching copy, change one byte of the local plan copy only, record it, and let
`pin-bind` refuse before writing:

```powershell
$MismatchRoot = Join-Path $TutorialRoot "flagmark-celeste-pin-mismatch"
Copy-Item -LiteralPath $Fixture -Destination $MismatchRoot -Recurse
$MismatchExperiment = Join-Path $MismatchRoot "experiment"
$MismatchUpstream = Join-Path $MismatchExperiment "upstream"
New-Item -ItemType Directory -Path $MismatchUpstream | Out-Null
$MismatchPlanCopy = Join-Path $MismatchUpstream "campaign-mixed-self-distillation-ppo-eval.json"
Copy-Item -LiteralPath $PlanSource -Destination $MismatchPlanCopy
[System.IO.File]::AppendAllText($MismatchPlanCopy, "`n", [System.Text.UTF8Encoding]::new($false))
(Get-FileHash -Algorithm SHA256 -LiteralPath $MismatchPlanCopy).Hash
& $Flagmark experiment author-batch $MismatchExperiment --file $AddPlanPath --json
if ($LASTEXITCODE -ne 0) { throw "author-batch mismatch plan failed" }
$MismatchManifest = Join-Path $MismatchExperiment "runevidence.json"
$MismatchManifestBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $MismatchManifest).Hash
$MismatchManifestSha = $MismatchManifestBefore.ToLowerInvariant()
$MismatchPlan = @"
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "$MismatchManifestSha"
}
"@
$MismatchPlanPath = Join-Path $MismatchRoot "pin-bind-plan.json"
Set-Content -LiteralPath $MismatchPlanPath -Value $MismatchPlan -Encoding utf8
& $Flagmark experiment pin-bind $MismatchExperiment --plan $MismatchPlanPath --apply --json
if ($LASTEXITCODE -ne 2) { throw "pin-bind should refuse with PIN_DIGEST_MISMATCH and exit 2" }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $MismatchManifest).Hash -ne $MismatchManifestBefore) {
    throw "Mismatch refusal changed the manifest"
}
& $Flagmark experiment validate $MismatchExperiment --strict
if ($LASTEXITCODE -ne 0) { throw "validate mismatch copy failed" }
$MismatchAssurance = & $Flagmark experiment assurance $MismatchExperiment --json
if ($LASTEXITCODE -ne 0) { throw "assurance mismatch copy failed" }
$MismatchAssurancePath = Join-Path $MismatchRoot "assurance.json"
Set-Content -LiteralPath $MismatchAssurancePath -Value $MismatchAssurance -Encoding utf8
$MismatchReport = (Get-Content -Raw -LiteralPath $MismatchAssurancePath) | ConvertFrom-Json
$MismatchReport.summary
$MismatchPin = @($MismatchReport.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
$MismatchPin | Select-Object status, artifact_id, assurance_level
$MismatchReport.scientific_validity
```

The digest printed for the mismatched copy differs from the declared pin, and `$Celeste` is
unchanged. `pin-bind --apply` refuses with `PIN_DIGEST_MISMATCH` and exit `2`, leaving the
manifest bytes unchanged. Validation still exits `0`; assurance reports 6 byte-verified
artifacts, 1 verified pin, 8 declared unverified pins and 0 mismatches, with this copy's
`evaluation_plan` pin still `declared_unverified`. That is the honest difference from the
manual `run --edit` route in section 5.3, which records the mismatched artifact and displays
`declared_mismatch`: `pin-bind` refuses before binding instead of recording the mismatch.

A caller-supplied digest in batch artifact input is also refused with exit `2` and no write:

```powershell
$RefusedBatch = @"
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [
    {
      "id": "ppo-evaluation-plan-copy",
      "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
      "sha256": "$($BasePin.declared_sha256)"
    }
  ]
}
"@
$RefusedBatchPath = Join-Path $PinRoot "refused-batch.json"
Set-Content -LiteralPath $RefusedBatchPath -Value $RefusedBatch -Encoding utf8
$MatchManifestBeforeRefusal = (Get-FileHash -Algorithm SHA256 -LiteralPath $PinManifest).Hash
& $Flagmark experiment author-batch $PinExperiment --file $RefusedBatchPath --json
if ($LASTEXITCODE -ne 2) { throw "author-batch should refuse a caller-supplied sha256 with exit 2" }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $PinManifest).Hash -ne $MatchManifestBeforeRefusal) {
    throw "Caller digest refusal changed the manifest"
}
```

`author-batch` reports `artifacts[0] has unknown key(s): 'sha256'` and exit `2`. Finally confirm
the source plan file and the clean fixture manifest stayed unchanged:

```powershell
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $PlanSource).Hash -ne $SourcePlanHash) {
    throw "The Celeste-RL evaluation plan changed"
}
if ((Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Experiment "runevidence.json")).Hash -ne $CleanManifestHash) {
    throw "The clean fixture manifest changed"
}
```

Both checks pass. The shared script requires `WorkDir` and `Fixture` to be outside the
Celeste-RL checkout in either containment direction, resolves existing symlink and junction
targets before those checks, rejects overlaps before creating files, and compares a recursive
source-tree digest before and after the run.

### 7.6 What the Windows test verifies and what remains unsupported

`tests/test_celeste_windows.py` runs the shared PowerShell sequence on `windows-latest` with a
synthetic five-file Celeste-shaped fixture and the current candidate package installed by CI.
It checks exact exit codes, the documented claim-review and assurance fields,
`scientific_validity: not_evaluated`, fixture and source SHA-256 values before and after, and
that the Celeste-shaped source tree and clean fixture are unchanged. It runs on native Windows
only and skips with an explicit reason elsewhere.

These cases are not claimed as passed on Windows:

- The public Celeste-RL GitHub clone and the published `0.2.0a2` PyPI install are not executed
  by CI; CI generates the synthetic fixture locally in Python and launches the current
  candidate package that the test job installed.
- Windows PowerShell 5.1 is not supported for the JSON plan-writing steps because
  `Set-Content -Encoding utf8` writes a UTF-8 BOM there. Use PowerShell 7 (`pwsh`).
- Directory artifacts remain Linux and ext4 only and are not checked or authored on Windows;
  this tutorial uses ordinary file artifacts only.
- The Keras, Lightning, Sacred and W&B adapters are refused on Windows because they require
  POSIX directory-descriptor reads. This tutorial uses the generic adapter only and claims no
  adapter parity.
- Windows has no POSIX directory `flock`; built-in writers keep the unlocked writer behavior
  with stale-byte checks and do not claim concurrent-writer serialization parity.
- The optional `claim-correct` and `pin-bind` PowerShell steps target the current candidate
  package and are not available in the published `0.2.0a2` alpha. The published-alpha manual
  `run --edit` route in section 5.2 and 5.3 has no separately executed Windows helper.
