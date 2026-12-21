#requires -Version 7.0
<#
.SYNOPSIS
Runs the Celeste-RL bulk-authoring tutorial sequence on Windows PowerShell 7.

.DESCRIPTION
Executes the Windows walkthrough from docs/tutorial-celeste-rl.md against a
read-only Celeste-RL checkout and disposable copies under WorkDir. The script
refuses any WorkDir or Fixture overlapping the Celeste-RL checkout in either
containment direction after resolving existing symlink or junction targets,
verifies the five copied files against the source, runs init, author-batch, validate,
claim-review, assurance, the intended metric variation, rehash, before/after
claim review, optional claim-correct, restore, and the optional provenance-pin
binding outcomes. It never writes inside CelesteSource.

.PARAMETER CelesteSource
Read-only Celeste-RL checkout containing the five pinned public files and the
local evaluation-plan file at config/campaign-mixed-self-distillation-ppo-eval.json.

.PARAMETER WorkDir
New disposable directory created for the tutorial copies and reports.

.PARAMETER FlagmarkCheckout
FlagMark checkout containing scripts/make_celeste_fixture.py.

.PARAMETER Python
Python executable from the tutorial virtual environment.

.PARAMETER Flagmark
Installed flagmark.exe console script to launch.

.PARAMETER Fixture
Optional already-generated fixture directory. When omitted, the script runs
scripts/make_celeste_fixture.py against CelesteSource.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$CelesteSource,
    [Parameter(Mandatory = $true)][string]$WorkDir,
    [Parameter(Mandatory = $true)][string]$FlagmarkCheckout,
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$Flagmark,
    [string]$Fixture = ""
)

$ErrorActionPreference = "Stop"
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}

function Get-PowerShellFullPath {
    param([string]$Path)
    return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
}

function Resolve-ContainmentPath {
    param([string]$Path, [int]$Depth = 0)
    if ($Depth -gt 32) {
        throw "Too many link levels while resolving containment path: $Path"
    }
    $full = [System.IO.Path]::GetFullPath((Get-PowerShellFullPath $Path))
    $pathRoot = [System.IO.Path]::GetPathRoot($full)
    if ([string]::IsNullOrEmpty($pathRoot)) {
        throw "Cannot determine the root of containment path: $Path"
    }
    $remainder = $full.Substring($pathRoot.Length)
    $parts = @($remainder -split '[\\/]' | Where-Object { $_ -ne '' })
    $current = $pathRoot
    for ($index = 0; $index -lt $parts.Count; $index++) {
        $next = Join-Path $current $parts[$index]
        $exists = Test-Path -LiteralPath $next
        if (-not $exists) {
            $linkCandidate = Get-Item -LiteralPath $next -Force -ErrorAction SilentlyContinue
            if ($null -ne $linkCandidate -and (
                ([int]$linkCandidate.Attributes -band [int][System.IO.FileAttributes]::ReparsePoint) -ne 0
            )) {
                throw "Cannot resolve containment path link: $next"
            }
        }
        if ($exists) {
            try {
                if (Test-Path -LiteralPath $next -PathType Container) {
                    $info = [System.IO.DirectoryInfo]::new($next)
                } else {
                    $info = [System.IO.FileInfo]::new($next)
                }
                $target = $info.ResolveLinkTarget($true)
            } catch {
                throw "Cannot resolve containment path component ${next}: $($_.Exception.Message)"
            }
            if ($null -ne $target) {
                $combined = [System.IO.Path]::GetFullPath($target.FullName)
                for ($tail = $index + 1; $tail -lt $parts.Count; $tail++) {
                    $combined = Join-Path $combined $parts[$tail]
                }
                return Resolve-ContainmentPath $combined ($Depth + 1)
            }
            $current = [System.IO.Path]::GetFullPath($info.FullName)
        } else {
            $current = [System.IO.Path]::GetFullPath((Join-Path $current $parts[$index]))
        }
    }
    return [System.IO.Path]::GetFullPath($current)
}

function Test-PathInside {
    param([string]$Candidate, [string]$Root)
    $candidateFull = [System.IO.Path]::GetFullPath($Candidate)
    $rootFull = [System.IO.Path]::GetFullPath($Root)
    $separator = [System.IO.Path]::DirectorySeparatorChar
    $trimChars = [char[]]@($separator)
    $candidateTrimmed = $candidateFull.TrimEnd($trimChars)
    $rootTrimmed = $rootFull.TrimEnd($trimChars)
    if ($candidateTrimmed.Equals($rootTrimmed, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    $prefix = $rootTrimmed + [string]$separator
    return $candidateTrimmed.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
}

function Assert-Condition {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) {
        throw $Message
    }
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [int]$ExpectedExit = 0
    )
    $output = & $Executable @Arguments
    $actual = $LASTEXITCODE
    $text = ($output -join "`n")
    if ($actual -ne $ExpectedExit) {
        throw "$Label exited $actual, expected $ExpectedExit. Output: $text"
    }
    return [pscustomobject]@{
        ExitCode = $actual
        Output = $text
    }
}

function Write-Utf8File {
    param([string]$Path, [string]$Text)
    Set-Content -LiteralPath $Path -Value $Text -Encoding utf8
}

function Get-TreeDigest {
    param([string]$Root)
    $rootFull = (Resolve-Path -LiteralPath $Root).Path
    $entries = New-Object System.Collections.Generic.List[string]
    $separators = [char[]]@('\', '/')
    $directories = Get-ChildItem -LiteralPath $rootFull -Recurse -Force -Directory | Sort-Object FullName
    foreach ($directory in $directories) {
        $relative = $directory.FullName.Substring($rootFull.Length).TrimStart($separators)
        $entries.Add("$relative/")
    }
    $files = Get-ChildItem -LiteralPath $rootFull -Recurse -Force -File | Sort-Object FullName
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($rootFull.Length).TrimStart($separators)
        $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $file.FullName).Hash
        $entries.Add("$relative=$hash")
    }
    return ($entries -join "`n")
}

if ($PSVersionTable.PSVersion.Major -lt 7) {
    throw "This walkthrough requires PowerShell 7 (pwsh); Windows PowerShell 5.1 writes a UTF-8 BOM with Set-Content -Encoding utf8."
}

foreach ($requiredPath in @($CelesteSource, $FlagmarkCheckout, $Python, $Flagmark)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        throw "Required path not found: $requiredPath"
    }
}
if (-not (Test-Path -LiteralPath $CelesteSource -PathType Container)) {
    throw "CelesteSource is not a directory: $CelesteSource"
}
$celesteFull = Resolve-ContainmentPath $CelesteSource
$checkoutFull = (Resolve-Path -LiteralPath $FlagmarkCheckout).Path
$pythonFull = (Resolve-Path -LiteralPath $Python).Path
$flagmarkFull = (Resolve-Path -LiteralPath $Flagmark).Path
$workFull = Resolve-ContainmentPath $WorkDir

if ((Test-PathInside $workFull $celesteFull) -or (Test-PathInside $celesteFull $workFull)) {
    throw "WorkDir must be outside the Celeste-RL checkout; overlapping paths are refused: $workFull"
}
if (Test-Path -LiteralPath $workFull) {
    throw "WorkDir already exists: $workFull"
}

if ($Fixture -ne "") {
    $fixtureFull = Resolve-ContainmentPath $Fixture
} else {
    $fixtureFull = Resolve-ContainmentPath (Join-Path $workFull "flagmark-celeste")
}
if ((Test-PathInside $fixtureFull $celesteFull) -or (Test-PathInside $celesteFull $fixtureFull)) {
    throw "Fixture must be outside the Celeste-RL checkout; overlapping paths are refused: $fixtureFull"
}
if ($Fixture -ne "") {
    Assert-Condition (Test-Path -LiteralPath $fixtureFull -PathType Container) "Fixture directory not found: $fixtureFull"
}

$sourceTreeBefore = Get-TreeDigest $celesteFull
$sourcePlan = Join-Path $celesteFull "config\campaign-mixed-self-distillation-ppo-eval.json"
Assert-Condition (Test-Path -LiteralPath $sourcePlan -PathType Leaf) "The local evaluation plan file is missing: $sourcePlan"
$sourcePlanHashBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $sourcePlan).Hash

New-Item -ItemType Directory -Path $workFull | Out-Null

if ($Fixture -eq "") {
    $generator = Join-Path $checkoutFull "scripts\make_celeste_fixture.py"
    Assert-Condition (Test-Path -LiteralPath $generator -PathType Leaf) "Fixture generator not found: $generator"
    $generated = Invoke-Checked "make_celeste_fixture.py" $pythonFull @($generator, "--source", $celesteFull, "--out", $fixtureFull)
    Write-Utf8File (Join-Path $workFull "fixture-generator-output.txt") $generated.Output
}

$experiment = Join-Path $fixtureFull "experiment"
$batchFile = Join-Path $fixtureFull "batch.json"
Assert-Condition (Test-Path -LiteralPath $experiment -PathType Container) "Fixture experiment directory not found: $experiment"
Assert-Condition (Test-Path -LiteralPath $batchFile -PathType Leaf) "Fixture batch file not found: $batchFile"

$trackedPublicFiles = @(
    "docs/results/mixed-self-distillation-ppo.json",
    "docs/results/mixed-self-distillation-clone.json",
    "docs/results/ppo-anchor-tiebreak.json",
    "docs/technical-report.md",
    "docs/room1-retention-pilot.md"
)
foreach ($relative in $trackedPublicFiles) {
    $sourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $celesteFull $relative)).Hash
    $fixtureHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $experiment $relative)).Hash
    Assert-Condition ($sourceHash -eq $fixtureHash) "Fixture file differs from source: $relative"
}
$cleanManifestPath = Join-Path $experiment "runevidence.json"

$initResult = Invoke-Checked "init" $flagmarkFull @(
    "experiment", "init", $experiment,
    "--id", "celeste-rl-case-study",
    "--name", "Celeste-RL FlagMark case study"
)
$batchResult = Invoke-Checked "author-batch" $flagmarkFull @(
    "experiment", "author-batch", $experiment,
    "--file", $batchFile, "--json"
)
$batchDocument = $batchResult.Output | ConvertFrom-Json
Assert-Condition ($batchDocument.ok -eq $true) "author-batch did not report ok"
Assert-Condition ($batchDocument.changed.runs -eq 7) "author-batch changed runs is not 7"
Assert-Condition ($batchDocument.changed.results -eq 17) "author-batch changed results is not 17"
Assert-Condition ($batchDocument.changed.evidence -eq 3) "author-batch changed evidence is not 3"
Assert-Condition ($batchDocument.unchanged.artifacts -eq 5) "author-batch unchanged artifacts is not 5"

$validateClean = Invoke-Checked "validate clean" $flagmarkFull @(
    "experiment", "validate", $experiment, "--strict"
)
Assert-Condition ($validateClean.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "clean validation did not report OK"

$reviewCleanResult = Invoke-Checked "claim-review clean" $flagmarkFull @(
    "experiment", "claim-review", $experiment, "--json"
)
Write-Utf8File (Join-Path $workFull "review-clean.json") $reviewCleanResult.Output
$reviewClean = $reviewCleanResult.Output | ConvertFrom-Json
Assert-Condition ($reviewClean.claim_review.outstanding -eq 0) "clean claim-review has outstanding claims"
Assert-Condition ($reviewClean.claim_review.total_claims -eq 3) "clean claim-review total claims is not 3"
Assert-Condition ($reviewClean.source_values.passed -eq $true) "clean claim-review source values did not pass"
Assert-Condition ($reviewClean.scientific_validity -eq "not_evaluated") "clean claim-review scientific_validity changed"

$assuranceCleanResult = Invoke-Checked "assurance clean" $flagmarkFull @(
    "experiment", "assurance", $experiment, "--json"
)
Write-Utf8File (Join-Path $workFull "assurance-clean.json") $assuranceCleanResult.Output
$assuranceClean = $assuranceCleanResult.Output | ConvertFrom-Json
Assert-Condition ($assuranceClean.summary.artifacts_byte_verified -eq 5) "clean assurance artifacts_byte_verified is not 5"
Assert-Condition ($assuranceClean.summary.results_value_verified -eq 17) "clean assurance results_value_verified is not 17"
Assert-Condition ($assuranceClean.summary.provenance_pins_total -eq 9) "clean assurance provenance_pins_total is not 9"
Assert-Condition ($assuranceClean.summary.provenance_pins_verified_present_bytes -eq 1) "clean assurance verified pins is not 1"
Assert-Condition ($assuranceClean.summary.provenance_pins_declared_unverified -eq 8) "clean assurance declared unverified pins is not 8"
Assert-Condition ($assuranceClean.scientific_validity -eq "not_evaluated") "clean assurance scientific_validity changed"
$clonePin = @($assuranceClean.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "clone_analysis"
})[0]
Assert-Condition ($clonePin.status -eq "verified_present_bytes") "clone_analysis pin is not verified_present_bytes"

$variationRoot = Join-Path $workFull "flagmark-celeste-variation"
Copy-Item -LiteralPath $fixtureFull -Destination $variationRoot -Recurse
$variationExperiment = Join-Path $variationRoot "experiment"
$beforeManifest = Join-Path $variationRoot "before.json"
$variationManifest = Join-Path $variationExperiment "runevidence.json"
Copy-Item -LiteralPath $variationManifest -Destination $beforeManifest
$variationCloneJson = Join-Path $variationExperiment "docs\results\mixed-self-distillation-clone.json"
$cloneText = [System.IO.File]::ReadAllText($variationCloneJson)
$oldLiteral = '"median_sd_retained_share": 0.7772'
$newLiteral = '"median_sd_retained_share": 0.7773'
$valueMatches = [regex]::Matches($cloneText, [regex]::Escape($oldLiteral))
Assert-Condition ($valueMatches.Count -eq 1) "The copied clone JSON does not contain 0.7772 exactly once"
$updatedCloneText = $cloneText.Replace($oldLiteral, $newLiteral)
[System.IO.File]::WriteAllText(
    $variationCloneJson,
    $updatedCloneText,
    [System.Text.UTF8Encoding]::new($false)
)

$validateChanged = Invoke-Checked "validate after metric change" $flagmarkFull @(
    "experiment", "validate", $variationExperiment, "--strict"
) -ExpectedExit 1
foreach ($needle in @(
    "hash-mismatch",
    "result-value-mismatch [clone-retained-share-median]",
    "claim-at-risk [claim-mixed-copy-retention]"
)) {
    Assert-Condition ($validateChanged.Output.Contains($needle)) "Changed validation output is missing: $needle"
}

$rehashResult = Invoke-Checked "rehash" $flagmarkFull @(
    "experiment", "rehash", $variationExperiment,
    "id:docs-results-mixed-self-distillation-clone.json"
)
Assert-Condition ($rehashResult.Output.Contains("0.7772 -> 0.7773")) "rehash output did not report 0.7772 -> 0.7773"

$validateRehashed = Invoke-Checked "validate after rehash" $flagmarkFull @(
    "experiment", "validate", $variationExperiment, "--strict"
)
Assert-Condition ($validateRehashed.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "rehashed validation did not report OK"

$gateResult = Invoke-Checked "claim-review --before --gate" $flagmarkFull @(
    "experiment", "claim-review", $variationExperiment,
    "--before", $beforeManifest, "--gate", "--json"
) -ExpectedExit 1
Write-Utf8File (Join-Path $workFull "review-before-gate.json") $gateResult.Output
$gateDocument = $gateResult.Output | ConvertFrom-Json
Assert-Condition ($gateDocument.claim_review.outstanding -eq 1) "before/after gate outstanding claim count is not 1"
Assert-Condition ($gateDocument.scientific_validity -eq "not_evaluated") "before/after gate scientific_validity changed"
$reviewedClaim = @($gateDocument.claims | Where-Object { $_.review_required -eq $true })[0]
Assert-Condition ($reviewedClaim.id -eq "claim-mixed-copy-retention") "before/after gate reviewed claim ID changed"

$manifestSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $variationManifest).Hash.ToLowerInvariant()
$claimPlanText = @"
{
  "format": "runevidence-claim-text-correction-plan-v1",
  "claim_id": "claim-mixed-copy-retention",
  "expected_manifest_sha256": "$manifestSha",
  "claim": "The mixed self-distillation copy stage recorded per-lineage Room 1 retained shares of 0.8078, 0.7726, 0.7819 and 0.7232, with a median retained share of 0.7773."
}
"@
$claimPlanPath = Join-Path $variationRoot "claim-correct-plan.json"
Write-Utf8File $claimPlanPath $claimPlanText
$claimPreviewResult = Invoke-Checked "claim-correct preview" $flagmarkFull @(
    "experiment", "claim-correct", $variationExperiment,
    "--plan", $claimPlanPath, "--dry-run", "--json"
)
$claimPreview = $claimPreviewResult.Output | ConvertFrom-Json
Assert-Condition ($claimPreview.dry_run -eq $true) "claim-correct preview is not dry_run"
Assert-Condition ($claimPreview.written -eq $false) "claim-correct preview reported a write"
Assert-Condition ($claimPreview.changed -eq $true) "claim-correct preview did not report changed"
Assert-Condition ($claimPreview.backup_created -eq $false) "claim-correct preview created a backup"
Assert-Condition ($claimPreview.scientific_validity -eq "not_evaluated") "claim-correct preview scientific_validity changed"

$claimApplyResult = Invoke-Checked "claim-correct apply" $flagmarkFull @(
    "experiment", "claim-correct", $variationExperiment,
    "--plan", $claimPlanPath, "--apply", "--json"
)
$claimApply = $claimApplyResult.Output | ConvertFrom-Json
Assert-Condition ($claimApply.dry_run -eq $false) "claim-correct apply reported dry_run"
Assert-Condition ($claimApply.written -eq $true) "claim-correct apply reported no write"
Assert-Condition ($claimApply.changed -eq $true) "claim-correct apply did not report changed"
Assert-Condition ($claimApply.human_review -eq "human_supplied_claim_text") "claim-correct human_review changed"
Assert-Condition ($claimApply.evidence_verification -eq "not_performed") "claim-correct evidence_verification changed"
Assert-Condition ($claimApply.scientific_validity -eq "not_evaluated") "claim-correct apply scientific_validity changed"

$validateCorrected = Invoke-Checked "validate after claim-correct" $flagmarkFull @(
    "experiment", "validate", $variationExperiment, "--strict"
)
Assert-Condition ($validateCorrected.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "corrected validation did not report OK"

Copy-Item -LiteralPath (Join-Path $experiment "docs\results\mixed-self-distillation-clone.json") -Destination $variationCloneJson -Force
Copy-Item -LiteralPath $beforeManifest -Destination $variationManifest -Force
$validateRestored = Invoke-Checked "validate restored" $flagmarkFull @(
    "experiment", "validate", $variationExperiment, "--strict"
)
Assert-Condition ($validateRestored.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "restored validation did not report OK"
$reviewRestoredResult = Invoke-Checked "claim-review restored" $flagmarkFull @(
    "experiment", "claim-review", $variationExperiment, "--json"
)
Write-Utf8File (Join-Path $workFull "review-restored.json") $reviewRestoredResult.Output
$reviewRestored = $reviewRestoredResult.Output | ConvertFrom-Json
Assert-Condition ($reviewRestored.claim_review.outstanding -eq 0) "restored claim-review has outstanding claims"
Assert-Condition ($reviewRestored.integrity.passed -eq $true) "restored claim-review integrity did not pass"
Assert-Condition ($reviewRestored.source_values.passed -eq $true) "restored claim-review source values did not pass"
Assert-Condition ($reviewRestored.scientific_validity -eq "not_evaluated") "restored claim-review scientific_validity changed"
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $variationCloneJson).Hash -eq
    (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $experiment "docs\results\mixed-self-distillation-clone.json")).Hash
) "restored clone JSON differs from the clean fixture"
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $variationManifest).Hash -eq
    (Get-FileHash -Algorithm SHA256 -LiteralPath $cleanManifestPath).Hash
) "restored manifest differs from the clean fixture"

$cleanManifestHashBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $cleanManifestPath).Hash

$baseAssurancePath = Join-Path $workFull "assurance-base.json"
$baseAssuranceResult = Invoke-Checked "assurance base pin" $flagmarkFull @(
    "experiment", "assurance", $experiment, "--json"
)
Write-Utf8File $baseAssurancePath $baseAssuranceResult.Output
$baseAssurance = $baseAssuranceResult.Output | ConvertFrom-Json
Assert-Condition ($baseAssurance.summary.artifacts_byte_verified -eq 5) "base pin assurance artifacts_byte_verified is not 5"
Assert-Condition ($baseAssurance.summary.provenance_pins_total -eq 9) "base pin assurance provenance_pins_total is not 9"
Assert-Condition ($baseAssurance.summary.provenance_pins_verified_present_bytes -eq 1) "base pin assurance verified pins is not 1"
Assert-Condition ($baseAssurance.summary.provenance_pins_declared_unverified -eq 8) "base pin assurance unverified pins is not 8"
Assert-Condition ($baseAssurance.summary.provenance_pins_mismatch -eq 0) "base pin assurance mismatch is not 0"
Assert-Condition ($baseAssurance.scientific_validity -eq "not_evaluated") "base pin assurance scientific_validity changed"
$basePin = @($baseAssurance.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
Assert-Condition ($basePin.status -eq "declared_unverified") "base evaluation_plan pin is not declared_unverified"
Assert-Condition ($null -eq $basePin.artifact_id) "base evaluation_plan pin unexpectedly names an artifact"
Assert-Condition ($basePin.assurance_level -eq "declared_unverified_provenance_pin") "base pin assurance level changed"

$matchRoot = Join-Path $workFull "flagmark-celeste-pin"
Copy-Item -LiteralPath $fixtureFull -Destination $matchRoot -Recurse
$matchExperiment = Join-Path $matchRoot "experiment"
$matchUpstream = Join-Path $matchExperiment "upstream"
New-Item -ItemType Directory -Path $matchUpstream | Out-Null
$matchPlanCopy = Join-Path $matchUpstream "campaign-mixed-self-distillation-ppo-eval.json"
Copy-Item -LiteralPath $sourcePlan -Destination $matchPlanCopy
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $matchPlanCopy).Hash -eq $sourcePlanHashBefore
) "Copied plan file digest differs from the source plan"

$addPlanText = @'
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
$addPlanPath = Join-Path $matchRoot "add-plan-artifact.json"
Write-Utf8File $addPlanPath $addPlanText
$addPlanResult = Invoke-Checked "author-batch add plan" $flagmarkFull @(
    "experiment", "author-batch", $matchExperiment,
    "--file", $addPlanPath, "--json"
)
$addPlanDocument = $addPlanResult.Output | ConvertFrom-Json
Assert-Condition ($addPlanDocument.ok -eq $true) "plan artifact author-batch did not report ok"
Assert-Condition ($addPlanDocument.changed.artifacts -eq 1) "plan artifact author-batch changed artifacts is not 1"

$matchManifestPath = Join-Path $matchExperiment "runevidence.json"
$matchManifestSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $matchManifestPath).Hash.ToLowerInvariant()
$bindPlanText = @"
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "$matchManifestSha"
}
"@
$bindPlanPath = Join-Path $matchRoot "pin-bind-plan.json"
Write-Utf8File $bindPlanPath $bindPlanText
$bindPreviewResult = Invoke-Checked "pin-bind preview" $flagmarkFull @(
    "experiment", "pin-bind", $matchExperiment,
    "--plan", $bindPlanPath, "--dry-run", "--json"
)
$bindPreview = $bindPreviewResult.Output | ConvertFrom-Json
Assert-Condition ($bindPreview.ok -eq $true) "pin-bind preview did not report ok"
Assert-Condition ($bindPreview.dry_run -eq $true) "pin-bind preview is not dry_run"
Assert-Condition ($bindPreview.written -eq $false) "pin-bind preview reported a write"
Assert-Condition ($bindPreview.changed -eq $true) "pin-bind preview did not report changed"
Assert-Condition ($bindPreview.local_verification -eq "artifact_bytes_match_declared_pin_digest") "pin-bind preview local_verification changed"
Assert-Condition ($bindPreview.scientific_validity -eq "not_evaluated") "pin-bind preview scientific_validity changed"

$bindApplyResult = Invoke-Checked "pin-bind apply" $flagmarkFull @(
    "experiment", "pin-bind", $matchExperiment,
    "--plan", $bindPlanPath, "--apply", "--json"
)
$bindApply = $bindApplyResult.Output | ConvertFrom-Json
Assert-Condition ($bindApply.ok -eq $true) "pin-bind apply did not report ok"
Assert-Condition ($bindApply.dry_run -eq $false) "pin-bind apply reported dry_run"
Assert-Condition ($bindApply.written -eq $true) "pin-bind apply reported no write"
Assert-Condition ($bindApply.changed -eq $true) "pin-bind apply did not report changed"
Assert-Condition ($bindApply.backup_created -eq $true) "pin-bind apply did not create a backup"
Assert-Condition ($bindApply.scientific_validity -eq "not_evaluated") "pin-bind apply scientific_validity changed"

$validateMatch = Invoke-Checked "validate bound pin" $flagmarkFull @(
    "experiment", "validate", $matchExperiment, "--strict"
)
Assert-Condition ($validateMatch.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "bound pin validation did not report OK"

$matchAssuranceResult = Invoke-Checked "assurance bound pin" $flagmarkFull @(
    "experiment", "assurance", $matchExperiment, "--json"
)
Write-Utf8File (Join-Path $matchRoot "assurance.json") $matchAssuranceResult.Output
$matchAssurance = $matchAssuranceResult.Output | ConvertFrom-Json
Assert-Condition ($matchAssurance.summary.artifacts_byte_verified -eq 6) "matched pin assurance artifacts_byte_verified is not 6"
Assert-Condition ($matchAssurance.summary.provenance_pins_verified_present_bytes -eq 2) "matched pin assurance verified pins is not 2"
Assert-Condition ($matchAssurance.summary.provenance_pins_declared_unverified -eq 7) "matched pin assurance unverified pins is not 7"
Assert-Condition ($matchAssurance.summary.provenance_pins_mismatch -eq 0) "matched pin assurance mismatch is not 0"
Assert-Condition ($matchAssurance.scientific_validity -eq "not_evaluated") "matched pin assurance scientific_validity changed"
$matchedPin = @($matchAssurance.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
Assert-Condition ($matchedPin.status -eq "verified_present_bytes") "matched pin status is not verified_present_bytes"
Assert-Condition ($matchedPin.artifact_id -eq "ppo-evaluation-plan") "matched pin artifact_id changed"
Assert-Condition ($matchedPin.assurance_level -eq "recorded_and_byte_verified_present_artifact") "matched pin assurance level changed"

$mismatchRoot = Join-Path $workFull "flagmark-celeste-pin-mismatch"
Copy-Item -LiteralPath $fixtureFull -Destination $mismatchRoot -Recurse
$mismatchExperiment = Join-Path $mismatchRoot "experiment"
$mismatchUpstream = Join-Path $mismatchExperiment "upstream"
New-Item -ItemType Directory -Path $mismatchUpstream | Out-Null
$mismatchPlanCopy = Join-Path $mismatchUpstream "campaign-mixed-self-distillation-ppo-eval.json"
Copy-Item -LiteralPath $sourcePlan -Destination $mismatchPlanCopy
[System.IO.File]::AppendAllText(
    $mismatchPlanCopy,
    "`n",
    [System.Text.UTF8Encoding]::new($false)
)
$mismatchPlanHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $mismatchPlanCopy).Hash
Assert-Condition ($mismatchPlanHash -ne $sourcePlanHashBefore) "Mismatched plan copy still matches the source plan"

$mismatchAddResult = Invoke-Checked "author-batch mismatch plan" $flagmarkFull @(
    "experiment", "author-batch", $mismatchExperiment,
    "--file", $addPlanPath, "--json"
)
$mismatchAddDocument = $mismatchAddResult.Output | ConvertFrom-Json
Assert-Condition ($mismatchAddDocument.ok -eq $true) "mismatch artifact author-batch did not report ok"

$mismatchManifestPath = Join-Path $mismatchExperiment "runevidence.json"
$mismatchManifestHashBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $mismatchManifestPath).Hash
$mismatchManifestSha = $mismatchManifestHashBefore.ToLowerInvariant()
$mismatchBindPlanText = @"
{
  "format": "runevidence-provenance-pin-binding-plan-v1",
  "run_id": "ppo-control-summary",
  "pin_name": "evaluation_plan",
  "artifact_id": "ppo-evaluation-plan",
  "expected_manifest_sha256": "$mismatchManifestSha"
}
"@
$mismatchBindPlanPath = Join-Path $mismatchRoot "pin-bind-plan.json"
Write-Utf8File $mismatchBindPlanPath $mismatchBindPlanText
$mismatchBindResult = Invoke-Checked "pin-bind mismatch" $flagmarkFull @(
    "experiment", "pin-bind", $mismatchExperiment,
    "--plan", $mismatchBindPlanPath, "--apply", "--json"
) -ExpectedExit 2
$mismatchBindDocument = $mismatchBindResult.Output | ConvertFrom-Json
Assert-Condition ($mismatchBindDocument.ok -eq $false) "mismatch pin-bind unexpectedly reported ok"
Assert-Condition ($mismatchBindDocument.code -eq "PIN_DIGEST_MISMATCH") "mismatch pin-bind refusal code changed"
Assert-Condition ($mismatchBindDocument.exit_code -eq 2) "mismatch pin-bind documented exit is not 2"
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $mismatchManifestPath).Hash -eq $mismatchManifestHashBefore
) "mismatch pin-bind changed the manifest"

$validateMismatch = Invoke-Checked "validate mismatch copy" $flagmarkFull @(
    "experiment", "validate", $mismatchExperiment, "--strict"
)
Assert-Condition ($validateMismatch.Output.Contains("OK: 0 errors, 0 warnings (exit 0)")) "mismatch copy validation did not report OK"

$mismatchAssuranceResult = Invoke-Checked "assurance mismatch copy" $flagmarkFull @(
    "experiment", "assurance", $mismatchExperiment, "--json"
)
Write-Utf8File (Join-Path $mismatchRoot "assurance.json") $mismatchAssuranceResult.Output
$mismatchAssurance = $mismatchAssuranceResult.Output | ConvertFrom-Json
Assert-Condition ($mismatchAssurance.summary.artifacts_byte_verified -eq 6) "mismatch assurance artifacts_byte_verified is not 6"
Assert-Condition ($mismatchAssurance.summary.provenance_pins_verified_present_bytes -eq 1) "mismatch assurance verified pins is not 1"
Assert-Condition ($mismatchAssurance.summary.provenance_pins_declared_unverified -eq 8) "mismatch assurance unverified pins is not 8"
Assert-Condition ($mismatchAssurance.summary.provenance_pins_mismatch -eq 0) "mismatch assurance mismatch is not 0"
Assert-Condition ($mismatchAssurance.scientific_validity -eq "not_evaluated") "mismatch assurance scientific_validity changed"
$mismatchPin = @($mismatchAssurance.provenance_pins | Where-Object {
    $_.run_id -eq "ppo-control-summary" -and $_.name -eq "evaluation_plan"
})[0]
Assert-Condition ($mismatchPin.status -eq "declared_unverified") "mismatch copy pin status changed"
Assert-Condition ($null -eq $mismatchPin.artifact_id) "mismatch copy pin unexpectedly names an artifact"

$refusedBatchText = @"
{
  "format": "runevidence-author-batch-v1",
  "artifacts": [
    {
      "id": "ppo-evaluation-plan-copy",
      "path": "upstream/campaign-mixed-self-distillation-ppo-eval.json",
      "sha256": "$($basePin.declared_sha256)"
    }
  ]
}
"@
$refusedBatchPath = Join-Path $matchRoot "refused-batch.json"
Write-Utf8File $refusedBatchPath $refusedBatchText
$matchManifestHashBeforeRefusal = (Get-FileHash -Algorithm SHA256 -LiteralPath $matchManifestPath).Hash
$refusedBatchResult = Invoke-Checked "author-batch caller digest refusal" $flagmarkFull @(
    "experiment", "author-batch", $matchExperiment,
    "--file", $refusedBatchPath, "--json"
) -ExpectedExit 2
$refusedBatchDocument = $refusedBatchResult.Output | ConvertFrom-Json
Assert-Condition ($refusedBatchDocument.ok -eq $false) "caller digest batch unexpectedly reported ok"
Assert-Condition ($refusedBatchDocument.exit_code -eq 2) "caller digest batch documented exit is not 2"
Assert-Condition ($refusedBatchDocument.error.Contains("sha256")) "caller digest batch refusal does not mention sha256"
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $matchManifestPath).Hash -eq $matchManifestHashBeforeRefusal
) "caller digest refusal changed the manifest"

Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $sourcePlan).Hash -eq $sourcePlanHashBefore
) "Source evaluation plan changed during the tutorial"
Assert-Condition (
    (Get-FileHash -Algorithm SHA256 -LiteralPath $cleanManifestPath).Hash -eq $cleanManifestHashBefore
) "Clean fixture manifest changed during the tutorial"
$sourceTreeAfter = Get-TreeDigest $celesteFull
Assert-Condition ($sourceTreeAfter -eq $sourceTreeBefore) "The Celeste-RL source tree changed; writes into it are refused"

Write-Output "OK: Celeste-RL Windows tutorial sequence completed with expected exits and unchanged source tree"
