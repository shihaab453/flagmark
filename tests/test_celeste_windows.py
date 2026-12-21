"""Windows PowerShell walkthrough for the Celeste-RL bulk tutorial.

The Windows-only nodes run the shared script on native Windows with a synthetic
five-file Celeste-shaped fixture and the current candidate package installed by
CI. The POSIX nodes check the documented commands, safe PowerShell quoting and
the honesty limits of the walkthrough without executing PowerShell.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "tutorial-celeste-rl.md"
SCRIPT = ROOT / "scripts" / "tutorial_celeste_windows.ps1"
SECTION_HEADING = "## 7. Windows PowerShell walkthrough"

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason=(
        "native Windows PowerShell tutorial sequence: Linux and macOS cannot "
        "execute PowerShell or the Windows path behaviour"
    ),
)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture_modules():
    generator = _load_module(
        "celeste_fixture_generator_windows_test",
        ROOT / "scripts" / "make_celeste_fixture.py",
    )
    fixtures = _load_module(
        "celeste_fixture_helpers_windows_test",
        ROOT / "tests" / "test_celeste_fixture.py",
    )
    return generator, fixtures


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot_tree(root: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            snapshot[relative] = "link:" + os.readlink(path)
        elif path.is_dir():
            snapshot[relative] = "dir"
        else:
            snapshot[relative] = "file:" + _sha256(path.read_bytes())
    return snapshot


def _powershell_blocks(section: str) -> list[str]:
    return re.findall(r"```powershell\n(.*?)```", section, flags=re.S)


def _powershell_lint_problems(text: str) -> list[str]:
    """Report unterminated PowerShell strings and here-strings."""
    problems: list[str] = []
    lines = text.splitlines()
    here_terminator: str | None = None
    for number, line in enumerate(lines, start=1):
        if here_terminator is not None:
            if line == here_terminator:
                here_terminator = None
            continue
        stripped = line.rstrip()
        scan = line
        if stripped.endswith('@"') or stripped.endswith("@'"):
            here_terminator = stripped[-1] + "@"
            scan = stripped[:-2]
        quote: str | None = None
        index = 0
        while index < len(scan):
            character = scan[index]
            if quote is None:
                if character == "#":
                    break
                if character in ("'", '"'):
                    quote = character
                index += 1
                continue
            if quote == "'":
                if character == "'":
                    if index + 1 < len(scan) and scan[index + 1] == "'":
                        index += 2
                        continue
                    quote = None
                index += 1
                continue
            if character == "`":
                index += 2
                continue
            if character == '"':
                if index + 1 < len(scan) and scan[index + 1] == '"':
                    index += 2
                    continue
                quote = None
            index += 1
        if quote is not None:
            problems.append(f"line {number}: unterminated {quote} string")
    if here_terminator is not None:
        problems.append(f"unclosed here-string expecting {here_terminator}")
    return problems


def _synthetic_source(tmp_path: Path):
    generator, fixtures = _fixture_modules()
    documents = fixtures.synthetic_documents()
    plan_bytes = b'{"campaign": "ppo", "plan": "synthetic local evaluation plan"}\n'
    plan_sha = _sha256(plan_bytes)
    ppo_path = "docs/results/mixed-self-distillation-ppo.json"
    ppo = json.loads(documents[ppo_path].decode("utf-8"))
    ppo["evaluation_plan_sha256"] = plan_sha
    documents[ppo_path] = (json.dumps(ppo, indent=2) + "\n").encode("utf-8")
    source = tmp_path / "celeste-rl"
    source.mkdir()
    fixtures.write_source(source, documents)
    plan_source = source / "config" / "campaign-mixed-self-distillation-ppo-eval.json"
    plan_source.parent.mkdir(parents=True)
    plan_source.write_bytes(plan_bytes)
    hashes = {relative: _sha256(data) for relative, data in documents.items()}
    return generator, documents, hashes, plan_bytes


def _find_powershell() -> str:
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        message = (
            "PowerShell 7 (pwsh) is required; Windows PowerShell 5.1 is not "
            "supported by the tutorial JSON plan commands"
        )
        if sys.platform == "win32":
            pytest.fail(message)
        pytest.skip(message)
    return pwsh


def _installed_flagmark() -> tuple[str, Path]:
    try:
        version = importlib.metadata.version("flagmark")
    except importlib.metadata.PackageNotFoundError:
        message = "flagmark is not installed in the test interpreter"
        if sys.platform == "win32":
            pytest.fail(message)
        pytest.skip(message)
    scripts = Path(sysconfig.get_path("scripts"))
    executable = scripts / "flagmark.exe"
    if not executable.exists():
        message = "the installed flagmark.exe console entry point is absent"
        if sys.platform == "win32":
            pytest.fail(message)
        pytest.skip(message)
    return version, executable


def _make_current_candidate_venv(tmp_path: Path, version: str) -> Path:
    venv = tmp_path / "tutorial-venv"
    completed = subprocess.run(
        [sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    python = venv / "Scripts" / "python.exe"
    assert python.exists(), "the temporary Windows virtual environment has no python.exe"
    probe = subprocess.run(
        [
            str(python),
            "-c",
            (
                "import importlib.metadata, runevidence; "
                "print(importlib.metadata.version('flagmark')); "
                "print(runevidence.__file__)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    reported = probe.stdout.strip().splitlines()[0]
    assert reported == version
    return python


def _run_script(pwsh: str, arguments: list[str], timeout: int = 900):
    return subprocess.run(
        [
            pwsh,
            "-NoLogo",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPT),
            *arguments,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def test_windows_walkthrough_documents_required_commands_and_limits() -> None:
    text = TUTORIAL.read_text(encoding="utf-8")
    assert "Windows PowerShell paths and commands are not tested in this programme" not in text
    assert "Windows paths are not tested in this programme" not in text
    assert SECTION_HEADING in text
    section = text.split(SECTION_HEADING, 1)[1]
    normalized_section = " ".join(section.split())
    blocks = _powershell_blocks(section)
    assert len(blocks) >= 6, "expected a multi-step PowerShell walkthrough"
    combined = "\n".join(blocks)

    for needle in (
        "$env:TEMP",
        "Join-Path",
        "Copy-Item -LiteralPath",
        "Get-FileHash -Algorithm SHA256",
        "Set-Content",
        "-Encoding utf8",
        "python -m venv",
        "Scripts\\python.exe",
        "Scripts\\flagmark.exe",
        "& $VenvPython $Generator",
        "& $Flagmark --version",
        "& $Flagmark experiment init",
        "--id celeste-rl-case-study",
        "& $Flagmark experiment author-batch",
        "--file",
        "& $Flagmark experiment validate",
        "--strict",
        "& $Flagmark experiment claim-review",
        "& $Flagmark experiment assurance",
        "& $Flagmark experiment rehash",
        "id:docs-results-mixed-self-distillation-clone.json",
        "--before $Before --gate",
        "& $Flagmark experiment claim-correct",
        "& $Flagmark experiment pin-bind",
        "--dry-run --json",
        "--apply --json",
        "PIN_DIGEST_MISMATCH",
        "Copy-Item -LiteralPath $Before -Destination $VariationManifest -Force",
        "Get-Content -Raw -LiteralPath",
        "ConvertFrom-Json",
    ):
        assert needle in combined, f"PowerShell walkthrough is missing {needle!r}"
    for needle in (
        "/tmp/",
        "declared_unverified",
        "verified_present_bytes",
        "not_evaluated",
        "outside the Celeste-RL checkout",
        "does not clone the public Celeste-RL",
        "synthetic five-file Celeste-shaped fixture",
        "current candidate",
        "Windows PowerShell 5.1",
        "Directory artifacts remain Linux and ext4 only",
        "Keras, Lightning, Sacred and W&B adapters are refused",
        "POSIX directory `flock`",
        "scientific_validity: not_evaluated",
        "published `0.2.0a2`",
    ):
        if needle == "/tmp/":
            assert needle not in section
        else:
            assert needle in normalized_section, f"Windows walkthrough section is missing {needle!r}"
    assert "not executed by CI" in normalized_section


def test_windows_walkthrough_script_and_blocks_have_safe_quoting_and_commands() -> None:
    text = TUTORIAL.read_text(encoding="utf-8")
    section = text.split(SECTION_HEADING, 1)[1]
    blocks = _powershell_blocks(section)
    docs_powershell = "\n".join(blocks)
    script = SCRIPT.read_text(encoding="utf-8")

    for label, source in (("docs", docs_powershell), ("script", script)):
        assert _powershell_lint_problems(source) == [], f"{label} has unbalanced PowerShell quoting"
        assert not re.search(r"(?i)\bInvoke-Expression\b|\biex\b", source), label
        assert "Start-Process" not in source, label
        assert "cmd /c" not in source.lower(), label
        assert "cmd.exe" not in source.lower(), label
        assert not re.search(r"(?i)Set-Content(?![^\n]*-Encoding\s+utf8)", source), (
            f"{label} uses Set-Content without UTF-8 encoding"
        )
        assert not re.search(r"(?i)Out-File(?![^\n]*-Encoding\s+utf8)", source), (
            f"{label} uses Out-File without UTF-8 encoding"
        )
        assert not re.search(r"(?m)(?<![#>\w-])>\s*[\w$./\\]", source), (
            f"{label} uses output redirection"
        )
        assert not re.search(r"(?m)^\s*\$Flagmark\s+(?!=)", source), (
            f"{label} invokes $Flagmark without the call operator"
        )
        write_guard = re.compile(
            r"(?i)(?:Set-Content|Copy-Item|New-Item)[^\n]*"
            r"\$(?:Celeste(?:Source)?|celesteFull)\b"
        )
        assert not write_guard.search(source), (
            f"{label} may write into the Celeste-RL checkout"
        )
        for unsafe_line in (
            'Set-Content -LiteralPath (Join-Path $celesteFull "x") -Value "x" -Encoding utf8',
            'Copy-Item -LiteralPath "x" -Destination (Join-Path $CelesteSource "x")',
            'New-Item -ItemType File -Path (Join-Path $Celeste "x") | Out-Null',
        ):
            assert write_guard.search(unsafe_line), (
                f"write guard did not detect {unsafe_line!r}"
            )

    for needle in (
        "make_celeste_fixture.py",
        "& $Executable @Arguments",
        "$flagmarkFull",
        "$pythonFull",
        "experiment",
        '"init"',
        '"author-batch"',
        '"validate"',
        '"claim-review"',
        '"assurance"',
        '"rehash"',
        '"--before"',
        '"--gate"',
        '"claim-correct"',
        '"pin-bind"',
        '"--dry-run"',
        '"--apply"',
        "PIN_DIGEST_MISMATCH",
        "artifacts_byte_verified",
        "provenance_pins_verified_present_bytes",
        "declared_unverified",
        "verified_present_bytes",
        "not_evaluated",
        "outside the Celeste-RL checkout",
        "Get-TreeDigest",
        "Resolve-ContainmentPath",
        "ResolveLinkTarget",
        "Test-PathInside $fixtureFull $celesteFull",
        "Test-PathInside $celesteFull $fixtureFull",
    ):
        assert needle in script, f"shared Windows script is missing {needle!r}"
    assert "Get-FileHash -Algorithm SHA256" in script
    assert "Copy-Item -LiteralPath" in script
    assert "[System.IO.File]::WriteAllText" in script or "Set-Content" in script
    assert "PSVersionTable.PSVersion.Major -lt 7" in script
    test_source = Path(__file__).read_text(encoding="utf-8")
    assert test_source.count("pytest.fail(") >= 2
    assert 'sys.platform == "win32"' in test_source


@WINDOWS_ONLY
def test_windows_powershell_tutorial_sequence(tmp_path: Path) -> None:
    pwsh = _find_powershell()
    version, flagmark_exe = _installed_flagmark()
    generator, documents, hashes, plan_bytes = _synthetic_source(tmp_path)
    source = tmp_path / "celeste-rl"
    fixture_out = tmp_path / "synthetic-fixture"
    generator.write_fixture(
        source,
        fixture_out,
        expected_commit=None,
        expected_hashes=hashes,
    )
    python = _make_current_candidate_venv(tmp_path, version)
    work = tmp_path / "windows-tutorial-work"
    source_before = _snapshot_tree(source)
    clean_manifest_path = fixture_out / "experiment" / "runevidence.json"
    assert not clean_manifest_path.exists()

    result = _run_script(
        pwsh,
        [
            "-CelesteSource",
            str(source),
            "-WorkDir",
            str(work),
            "-Fixture",
            str(fixture_out),
            "-FlagmarkCheckout",
            str(ROOT),
            "-Python",
            str(python),
            "-Flagmark",
            str(flagmark_exe),
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK: Celeste-RL Windows tutorial sequence completed" in result.stdout

    assert _snapshot_tree(source) == source_before
    for relative, digest in hashes.items():
        assert _sha256((source / relative).read_bytes()) == digest
    assert (
        source / "config" / "campaign-mixed-self-distillation-ppo-eval.json"
    ).read_bytes() == plan_bytes

    clean_experiment = fixture_out / "experiment"
    clean_manifest_bytes = clean_manifest_path.read_bytes()
    for relative, data in documents.items():
        assert (clean_experiment / relative).read_bytes() == data
    manifest = json.loads(clean_manifest_bytes.decode("utf-8"))
    assert len(manifest["runs"]) == 7
    assert len(manifest["results"]) == 17
    assert len(manifest["evidence"]) == 3

    variation = work / "flagmark-celeste-variation"
    assert (variation / "experiment" / "runevidence.json").read_bytes() == clean_manifest_bytes
    assert (
        variation / "experiment" / "docs" / "results" / "mixed-self-distillation-clone.json"
    ).read_bytes() == documents["docs/results/mixed-self-distillation-clone.json"]

    clean_review = json.loads((work / "review-clean.json").read_text(encoding="utf-8"))
    assert clean_review["claim_review"]["outstanding"] == 0
    assert clean_review["claim_review"]["total_claims"] == 3
    assert clean_review["source_values"]["passed"] is True
    assert clean_review["scientific_validity"] == "not_evaluated"

    gate_review = json.loads((work / "review-before-gate.json").read_text(encoding="utf-8"))
    assert gate_review["claim_review"]["outstanding"] == 1
    reviewed = [item for item in gate_review["claims"] if item["review_required"]]
    assert [item["id"] for item in reviewed] == ["claim-mixed-copy-retention"]
    assert gate_review["scientific_validity"] == "not_evaluated"

    restored_review = json.loads((work / "review-restored.json").read_text(encoding="utf-8"))
    assert restored_review["claim_review"]["outstanding"] == 0
    assert restored_review["integrity"]["passed"] is True
    assert restored_review["source_values"]["passed"] is True
    assert restored_review["scientific_validity"] == "not_evaluated"

    clean_assurance = json.loads((work / "assurance-clean.json").read_text(encoding="utf-8"))
    assert clean_assurance["summary"]["artifacts_byte_verified"] == 5
    assert clean_assurance["summary"]["results_value_verified"] == 17
    assert clean_assurance["summary"]["provenance_pins_total"] == 9
    assert clean_assurance["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert clean_assurance["summary"]["provenance_pins_declared_unverified"] == 8
    assert clean_assurance["scientific_validity"] == "not_evaluated"

    base_assurance = json.loads((work / "assurance-base.json").read_text(encoding="utf-8"))
    assert base_assurance["summary"]["artifacts_byte_verified"] == 5
    assert base_assurance["summary"]["provenance_pins_total"] == 9
    assert base_assurance["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert base_assurance["summary"]["provenance_pins_declared_unverified"] == 8
    assert base_assurance["summary"]["provenance_pins_mismatch"] == 0
    base_pin = next(
        pin
        for pin in base_assurance["provenance_pins"]
        if pin["run_id"] == "ppo-control-summary" and pin["name"] == "evaluation_plan"
    )
    assert base_pin["status"] == "declared_unverified"
    assert base_pin["artifact_id"] is None
    assert base_assurance["scientific_validity"] == "not_evaluated"

    matched_assurance = json.loads(
        (work / "flagmark-celeste-pin" / "assurance.json").read_text(encoding="utf-8")
    )
    assert matched_assurance["summary"]["artifacts_byte_verified"] == 6
    assert matched_assurance["summary"]["provenance_pins_verified_present_bytes"] == 2
    assert matched_assurance["summary"]["provenance_pins_declared_unverified"] == 7
    assert matched_assurance["summary"]["provenance_pins_mismatch"] == 0
    matched_pin = next(
        pin
        for pin in matched_assurance["provenance_pins"]
        if pin["run_id"] == "ppo-control-summary" and pin["name"] == "evaluation_plan"
    )
    assert matched_pin["status"] == "verified_present_bytes"
    assert matched_pin["artifact_id"] == "ppo-evaluation-plan"
    assert matched_pin["assurance_level"] == "recorded_and_byte_verified_present_artifact"
    assert matched_assurance["scientific_validity"] == "not_evaluated"

    mismatch_assurance = json.loads(
        (work / "flagmark-celeste-pin-mismatch" / "assurance.json").read_text(encoding="utf-8")
    )
    assert mismatch_assurance["summary"]["artifacts_byte_verified"] == 6
    assert mismatch_assurance["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert mismatch_assurance["summary"]["provenance_pins_declared_unverified"] == 8
    assert mismatch_assurance["summary"]["provenance_pins_mismatch"] == 0
    mismatch_pin = next(
        pin
        for pin in mismatch_assurance["provenance_pins"]
        if pin["run_id"] == "ppo-control-summary" and pin["name"] == "evaluation_plan"
    )
    assert mismatch_pin["status"] == "declared_unverified"
    assert mismatch_pin["artifact_id"] is None
    assert mismatch_assurance["scientific_validity"] == "not_evaluated"


@WINDOWS_ONLY
def test_windows_powershell_script_refuses_workdir_inside_celeste_source(
    tmp_path: Path,
) -> None:
    pwsh = _find_powershell()
    _version, flagmark_exe = _installed_flagmark()
    source = tmp_path / "celeste-rl"
    source.mkdir()
    (source / "docs").mkdir()
    (source / "docs" / "technical-report.md").write_bytes(b"# synthetic source\n")
    before = _snapshot_tree(source)
    forbidden_work = source / "tutorial-work"

    result = _run_script(
        pwsh,
        [
            "-CelesteSource",
            str(source),
            "-WorkDir",
            str(forbidden_work),
            "-FlagmarkCheckout",
            str(ROOT),
            "-Python",
            sys.executable,
            "-Flagmark",
            str(flagmark_exe),
        ],
        timeout=120,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "outside the Celeste-RL checkout" in combined
    assert not forbidden_work.exists()
    assert _snapshot_tree(source) == before


@WINDOWS_ONLY
def test_windows_powershell_script_refuses_fixture_overlap_with_celeste_source(
    tmp_path: Path,
) -> None:
    pwsh = _find_powershell()
    _version, flagmark_exe = _installed_flagmark()
    _generator, _documents, _hashes, _plan_bytes = _synthetic_source(tmp_path)
    source = tmp_path / "celeste-rl"
    before = _snapshot_tree(source)

    def run_case(
        label: str, fixture: Path, work: Path
    ) -> None:
        result = _run_script(
            pwsh,
            [
                "-CelesteSource",
                str(source),
                "-WorkDir",
                str(work),
                "-Fixture",
                str(fixture),
                "-FlagmarkCheckout",
                str(ROOT),
                "-Python",
                sys.executable,
                "-Flagmark",
                str(flagmark_exe),
            ],
            timeout=120,
        )
        assert result.returncode != 0, label
        combined = result.stdout + result.stderr
        assert "Fixture must be outside the Celeste-RL checkout" in combined, (
            label + ": " + combined
        )
        assert not work.exists(), f"{label} left WorkDir behind: {work}"
        assert _snapshot_tree(source) == before, f"{label} changed source"

    inside_fixture = source / "generated-fixture"
    run_case(
        "fixture-inside-source",
        inside_fixture,
        tmp_path / "work-fixture-inside",
    )
    assert not inside_fixture.exists()
    run_case(
        "source-inside-fixture",
        tmp_path,
        tmp_path / "work-source-inside-fixture",
    )
    run_case(
        "fixture-equals-source",
        source,
        tmp_path / "work-fixture-equals-source",
    )

    junction = tmp_path / "fixture-junction"
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(source)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert created.returncode == 0, created.stdout + created.stderr
    try:
        run_case(
            "junction-pointing-to-source",
            junction,
            tmp_path / "work-fixture-junction",
        )
    finally:
        removed = False
        try:
            os.rmdir(junction)
            removed = True
        except OSError:
            pass
        if not removed:
            subprocess.run(
                ["cmd", "/c", "rmdir", str(junction)],
                capture_output=True,
                text=True,
                check=False,
            )
