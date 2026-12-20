# Tutorial: bulk authoring a real research summary (Celeste-RL)

This tutorial builds a FlagMark experiment from five public Celeste-RL aggregate and report
files, authors 7 runs, 17 results and 3 claims with one `author-batch` command, and then walks
through an intended metric change, stale claim prose and an honest provenance assurance report.

> **FlagMark 0.2.0a2.** `author-batch`, `claim-review` and `assurance` are included in the
> published `flagmark==0.2.0a2` package. Install into a fresh environment and check the version:
>
> ```bash
> python -m venv /tmp/flagmark-tutorial-venv
> /tmp/flagmark-tutorial-venv/bin/pip install "flagmark==0.2.0a2"
> export PATH="/tmp/flagmark-tutorial-venv/bin:$PATH"
> flagmark --version    # prints flagmark 0.2.0a2
> ```

The tutorial was run on Linux with Python 3.12 from a clean wheel install. Windows
PowerShell paths and commands are not tested in this programme; translate `/tmp/...` paths and
use `python -m venv`, `.\venv\Scripts\Activate.ps1` and `flagmark` the same way.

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

From the FlagMark checkout, run the fixture generator:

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

Some human-readable write, check and footer messages still print legacy `runevidence` command
names next to a `flagmark` invocation (for example `Next: runevidence validate` or a
`runevidence rehash` hint). Behavior and exit codes are unchanged; use the
`flagmark experiment ...` form shown in this tutorial.

After this intended change, `flagmark experiment assurance` also shows the PPO summary's
`clone_analysis` pin as `declared_mismatch` (the recorded clone digest changed while the
declared pin stayed at the old digest), and `declared unverified provenance pins` becomes `9`.
That is the honest distinction between declared provenance and verified present bytes.

## 5. What the green result does and does not mean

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
