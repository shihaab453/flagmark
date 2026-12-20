"""Opt-in claim-text correction: plan, preview, apply, refusals and boundaries."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence import claim_correct, cli
from runevidence import manifest as manifest_module
from runevidence.cli import main
from runevidence.manifest import dump_raw

REPO = Path(__file__).resolve().parents[1]
MANIFEST = "runevidence.json"
PLAN_FORMAT = "runevidence-claim-text-correction-plan-v1"
RESULT_FORMAT = "runevidence-claim-correct-v1"
REVIEW_FOOTER = (
    "Evidence verification: not performed. Scientific validity: not evaluated."
)

SUCCESS_JSON_KEYS = [
    "format",
    "ok",
    "dry_run",
    "written",
    "changed",
    "claim_id",
    "old_claim",
    "new_claim",
    "expected_manifest_sha256",
    "current_manifest_sha256",
    "result_manifest_sha256",
    "backup",
    "backup_created",
    "human_review",
    "evidence_verification",
    "scientific_validity",
    "exit_code",
]
REFUSAL_JSON_KEYS = ["format", "ok", "code", "error", "exit_code"]
REFUSAL_MESSAGES = {
    "INVALID_PLAN": (
        "The claim correction plan is malformed, unavailable or too large; "
        "nothing was written."
    ),
    "MANIFEST_INVALID": "The manifest could not be loaded; nothing was written.",
    "STALE_MANIFEST": (
        "The manifest changed since the plan was prepared; nothing was written. "
        "No backup was made."
    ),
    "CLAIM_NOT_FOUND": (
        "The manifest has no claim with the planned ID; nothing was written."
    ),
    "AMBIGUOUS_CLAIM": (
        "The manifest has more than one claim with the planned ID; nothing was "
        "written."
    ),
    "INVALID_EDIT": (
        "The planned claim text is not valid for this manifest; nothing was "
        "written."
    ),
    "BUSY": (
        "another RunEvidence writer is updating the manifest. Nothing was written."
    ),
    "LOCK_UNAVAILABLE": (
        "the manifest folder could not be locked. Nothing was written."
    ),
    "BACKUP_FAILED": (
        "The previous manifest could not be backed up; the manifest was not "
        "replaced."
    ),
    "SAVE_FAILED": (
        "The manifest could not be replaced. The previous manifest is saved in "
        "{backup}."
    ),
}


def _json_text(document: object) -> str:
    return json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2) + "\n"


def _refusal_text(code: str, *, backup: str | None = None, as_json: bool = True) -> str:
    message = REFUSAL_MESSAGES[code]
    if code == "SAVE_FAILED":
        message = message.format(backup=backup)
    if not as_json:
        return f"ERROR ({code}): {message}\n"
    document: dict = {
        "format": RESULT_FORMAT,
        "ok": False,
        "code": code,
        "error": message,
        "exit_code": 2,
    }
    if backup is not None:
        document["backup"] = backup
    return _json_text(document)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def minimal_doc(
    *,
    alpha: str = "The measured accuracy is 0.91.",
    beta: str = "The baseline remains 0.50.",
) -> dict:
    return {
        "schema_version": "0.1",
        "project": {"id": "proj", "name": "Minimal"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [
            {
                "id": "claim-alpha",
                "claim": alpha,
                "supports": [],
                "contradicts": [],
            },
            {
                "id": "claim-beta",
                "claim": beta,
                "supports": [],
                "contradicts": [],
            },
        ],
    }


def write_manifest(folder: Path, document: dict) -> tuple[Path, bytes]:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MANIFEST
    data = dump_raw(document).encode("utf-8")
    path.write_bytes(data)
    return path, data


def make_exp(tmp_path: Path, name: str = "exp", **kwargs) -> tuple[Path, Path, bytes]:
    folder = tmp_path / name
    path, data = write_manifest(folder, minimal_doc(**kwargs))
    return folder, path, data


def make_rich_manifest(
    folder: Path,
    *,
    claim_text: str = (
        "The standard PPO control recipe recorded a median drop of 0.8709."
    ),
    median: float = 0.8709,
    second_claim: str = "The retained share median is summarized separately.",
) -> tuple[Path, bytes, Path]:
    source = folder / "docs" / "results" / "mixed-self-distillation-ppo.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    source_bytes = (
        json.dumps(
            {
                "decision": {"median_drop": median},
                "runs": {"SD-k0": {"drop_one_unit": 0.9063}},
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    source.write_bytes(source_bytes)
    report = folder / "docs" / "report.md"
    report.write_text("# Report\n", encoding="utf-8", newline="\n")
    document = {
        "schema_version": "0.2",
        "project": {
            "id": "celeste-like",
            "name": "Celeste-like fixture",
            "description": "Synthetic aggregate checks",
            "tags": ["ppo", "clone"],
            "metadata": {"owner": "fixture"},
        },
        "runs": [
            {
                "id": "ppo-summary",
                "name": "PPO summary run",
                "started_at": "2026-12-20T00:00:00Z",
                "params": {"seed": 7},
                "conditions": {"environment": {"seed": 7}},
                "metadata": {"role": "analysis-summary"},
            }
        ],
        "artifacts": [
            {
                "id": "docs-results-mixed-self-distillation-ppo.json",
                "path": "docs/results/mixed-self-distillation-ppo.json",
                "kind": "metrics",
                "run_id": "ppo-summary",
                "sha256": _sha(source_bytes),
                "size_bytes": len(source_bytes),
                "metadata": {"source": "copied aggregate"},
            }
        ],
        "results": [
            {
                "id": "control-ppo-loss-median",
                "run_id": "ppo-summary",
                "name": "median_drop",
                "value": median,
                "artifact_id": "docs-results-mixed-self-distillation-ppo.json",
                "locator": "/decision/median_drop",
                "metadata": {"units": "margin"},
            }
        ],
        "evidence": [
            {
                "id": "claim-control-ppo-loss",
                "claim": claim_text,
                "supports": ["control-ppo-loss-median"],
                "contradicts": [],
                "source": "docs/report.md",
                "metadata": {"reviewer_note": "old"},
            },
            {
                "id": "claim-second",
                "claim": second_claim,
                "supports": ["ppo-summary"],
                "contradicts": [],
                "source": "docs/report.md",
                "metadata": {},
            },
        ],
        "relationships": [
            {
                "source": "claim-control-ppo-loss",
                "target": "control-ppo-loss-median",
                "type": "supports",
                "note": "recorded link",
            }
        ],
    }
    path, data = write_manifest(folder, document)
    return path, data, source


def plan_document(
    manifest_bytes: bytes,
    *,
    claim_id: str = "claim-alpha",
    claim: str = "The measured accuracy is 0.92.",
    expected: str | None = None,
) -> dict:
    return {
        "format": PLAN_FORMAT,
        "claim_id": claim_id,
        "expected_manifest_sha256": (
            _sha(manifest_bytes) if expected is None else expected
        ),
        "claim": claim,
    }


def write_plan(path: Path, document: dict) -> Path:
    path.write_text(
        json.dumps(document, ensure_ascii=True, separators=(",", ":")),
        encoding="utf-8",
        newline="\n",
    )
    return path


def write_plan_bytes(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def backups(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(MANIFEST + ".bak"))


def folder_bytes(folder: Path) -> dict[str, bytes]:
    return {
        p.name: p.read_bytes()
        for p in sorted(folder.iterdir())
        if p.is_file()
    }


def success_document(
    *,
    old_manifest: bytes,
    new_manifest: bytes | None,
    claim_id: str = "claim-alpha",
    old_claim: str = "The measured accuracy is 0.91.",
    new_claim: str = "The measured accuracy is 0.92.",
    dry_run: bool,
    written: bool,
    changed: bool = True,
    backup: str | None = None,
    backup_created: bool = False,
) -> dict:
    current = _sha(old_manifest)
    result = current if not changed else _sha(new_manifest)
    return {
        "format": RESULT_FORMAT,
        "ok": True,
        "dry_run": dry_run,
        "written": written,
        "changed": changed,
        "claim_id": claim_id,
        "old_claim": old_claim,
        "new_claim": new_claim,
        "expected_manifest_sha256": current,
        "current_manifest_sha256": current,
        "result_manifest_sha256": result,
        "backup": backup,
        "backup_created": backup_created,
        "human_review": "human_supplied_claim_text",
        "evidence_verification": "not_performed",
        "scientific_validity": "not_evaluated",
        "exit_code": 0,
    }


# --------------------------------------------------------------------------- #
# Preview and apply exact bytes
# --------------------------------------------------------------------------- #


def test_preview_json_and_text_are_exact_and_write_nothing(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    if os.name != "nt":
        path.chmod(0o640)
    before_folder = folder_bytes(folder)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old),
    )
    new_doc = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes = dump_raw(new_doc).encode("utf-8")
    expected = success_document(
        old_manifest=old,
        new_manifest=new_bytes,
        dry_run=True,
        written=False,
    )

    assert main(["claim-correct", str(folder), "--plan", str(plan_path), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == _json_text(expected)
    assert list(json.loads(captured.out)) == SUCCESS_JSON_KEYS
    assert str(folder) not in captured.out
    assert str(plan_path) not in captured.out
    assert b"\r" not in captured.out.encode("utf-8")
    assert path.read_bytes() == old
    assert folder_bytes(folder) == before_folder
    assert backups(folder) == []
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640

    # Default preview and explicit --dry-run produce identical JSON bytes.
    assert main(["claim-correct", str(folder), "--plan", str(plan_path), "--dry-run", "--json"]) == 0
    assert capsys.readouterr().out == _json_text(expected)
    assert path.read_bytes() == old
    assert backups(folder) == []

    expected_lines = [
        'Claim "claim-alpha" text would change:',
        '  old claim: "The measured accuracy is 0.91."',
        '  new claim: "The measured accuracy is 0.92."',
        f'Manifest sha256: "{_sha(old)}" -> "{_sha(new_bytes)}"',
        REVIEW_FOOTER,
        "Dry run: nothing was written. No backup was made.",
    ]
    assert main(["claim-correct", str(folder), "--plan", str(plan_path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == "\n".join(expected_lines) + "\n"
    assert captured.out.splitlines() == expected_lines
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_preview_never_takes_writer_lock(tmp_path, capsys, monkeypatch):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def denied(*args, **kwargs):
        raise AssertionError("preview took the writer lock")

    monkeypatch.setattr(cli, "_writer_lock", denied)
    for extra in ([], ["--dry-run"], ["--json"], ["--dry-run", "--json"]):
        assert main(["claim-correct", str(folder), "--plan", str(plan_path), *extra]) == 0
        capsys.readouterr()
        assert path.read_bytes() == old
        assert backups(folder) == []


def test_apply_json_is_exact_and_writes_only_target_claim_and_next_backup(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    if os.name != "nt":
        path.chmod(0o640)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_doc = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes = dump_raw(new_doc).encode("utf-8")
    expected = success_document(
        old_manifest=old,
        new_manifest=new_bytes,
        dry_run=False,
        written=True,
        backup=f"{MANIFEST}.bak",
        backup_created=True,
    )

    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == _json_text(expected)
    assert list(json.loads(captured.out)) == SUCCESS_JSON_KEYS
    assert str(folder) not in captured.out
    assert str(plan_path) not in captured.out
    assert path.read_bytes() == new_bytes
    assert json.loads(new_bytes) == new_doc
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    assert not any(p.name.endswith(".tmp") or ".tmp" in p.name for p in folder.iterdir())
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_apply_text_exact_lines_and_second_backup_generation(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    first_plan = write_plan(tmp_path / "first.json", plan_document(old))
    first_new = minimal_doc(alpha="The measured accuracy is 0.92.")
    first_bytes = dump_raw(first_new).encode("utf-8")

    assert main(
        ["claim-correct", str(folder), "--plan", str(first_plan), "--apply"]
    ) == 0
    captured = capsys.readouterr()
    expected_first = [
        'Claim "claim-alpha" text changed.',
        '  old claim: "The measured accuracy is 0.91."',
        '  new claim: "The measured accuracy is 0.92."',
        f'Manifest sha256: "{_sha(old)}" -> "{_sha(first_bytes)}"',
        "Saved the previous manifest to runevidence.json.bak",
        REVIEW_FOOTER,
    ]
    assert captured.err == ""
    assert captured.out == "\n".join(expected_first) + "\n"
    assert path.read_bytes() == first_bytes
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old

    second_doc = minimal_doc(
        alpha="The measured accuracy is 0.92.",
        beta="The baseline remains 0.51.",
    )
    second_bytes = dump_raw(second_doc).encode("utf-8")
    second_plan = write_plan(
        tmp_path / "second.json",
        plan_document(first_bytes, claim_id="claim-beta", claim="The baseline remains 0.51."),
    )
    assert main(
        ["claim-correct", str(folder), "--plan", str(second_plan), "--apply"]
    ) == 0
    captured = capsys.readouterr()
    expected_second = [
        'Claim "claim-beta" text changed.',
        '  old claim: "The baseline remains 0.50."',
        '  new claim: "The baseline remains 0.51."',
        f'Manifest sha256: "{_sha(first_bytes)}" -> "{_sha(second_bytes)}"',
        "Saved the previous manifest to runevidence.json.bak.2",
        REVIEW_FOOTER,
    ]
    assert captured.out == "\n".join(expected_second) + "\n"
    assert path.read_bytes() == second_bytes
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert (folder / f"{MANIFEST}.bak.2").read_bytes() == first_bytes
    assert backups(folder) == [f"{MANIFEST}.bak", f"{MANIFEST}.bak.2"]


def test_rich_manifest_apply_preserves_every_other_field_and_source_bytes(tmp_path, capsys):
    folder = tmp_path / "rich"
    path, old, source = make_rich_manifest(folder)
    if os.name != "nt":
        path.chmod(0o640)
    source_bytes = source.read_bytes()
    source_mtime = source.stat().st_mtime_ns
    old_doc = json.loads(old)
    new_text = (
        "The standard PPO control recipe recorded a median drop of 0.75."
    )
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(
            old,
            claim_id="claim-control-ppo-loss",
            claim=new_text,
        ),
    )
    expected_doc = json.loads(old)
    expected_doc["evidence"][0]["claim"] = new_text
    expected_bytes = dump_raw(expected_doc).encode("utf-8")

    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["written"] is True
    assert payload["backup"] == f"{MANIFEST}.bak"
    assert payload["backup_created"] is True
    assert payload["result_manifest_sha256"] == _sha(expected_bytes)
    assert payload["human_review"] == "human_supplied_claim_text"
    assert payload["evidence_verification"] == "not_performed"
    assert payload["scientific_validity"] == "not_evaluated"
    assert path.read_bytes() == expected_bytes
    rewritten = json.loads(path.read_bytes())
    assert rewritten == expected_doc
    assert rewritten["project"] == old_doc["project"]
    assert rewritten["runs"] == old_doc["runs"]
    assert rewritten["artifacts"] == old_doc["artifacts"]
    assert rewritten["results"] == old_doc["results"]
    assert rewritten["relationships"] == old_doc["relationships"]
    assert rewritten["evidence"][1] == old_doc["evidence"][1]
    assert rewritten["evidence"][0]["supports"] == old_doc["evidence"][0]["supports"]
    assert rewritten["evidence"][0]["source"] == old_doc["evidence"][0]["source"]
    assert rewritten["evidence"][0]["metadata"] == old_doc["evidence"][0]["metadata"]
    assert rewritten["results"][0]["value"] == 0.8709
    assert source.read_bytes() == source_bytes
    assert source.stat().st_mtime_ns == source_mtime
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert not any(".tmp" in p.name for p in folder.iterdir())
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640


# --------------------------------------------------------------------------- #
# No-op and refreshed digest
# --------------------------------------------------------------------------- #


def test_noop_preview_and_apply_require_refreshed_expected_digest(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    same_plan = write_plan(
        tmp_path / "same.json",
        plan_document(old, claim_id="claim-beta", claim="The baseline remains 0.50."),
    )
    expected_preview = success_document(
        old_manifest=old,
        new_manifest=None,
        claim_id="claim-beta",
        old_claim="The baseline remains 0.50.",
        new_claim="The baseline remains 0.50.",
        dry_run=True,
        written=False,
        changed=False,
    )

    assert main(["claim-correct", str(folder), "--plan", str(same_plan), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.out == _json_text(expected_preview)
    assert list(json.loads(captured.out)) == SUCCESS_JSON_KEYS
    assert path.read_bytes() == old
    assert backups(folder) == []

    noop_preview_lines = [
        'Claim "claim-beta" already has the requested text.',
        f'Manifest sha256: "{_sha(old)}" (unchanged)',
        REVIEW_FOOTER,
        "Dry run: nothing was written. No backup was made.",
    ]
    assert main(["claim-correct", str(folder), "--plan", str(same_plan)]) == 0
    assert capsys.readouterr().out == "\n".join(noop_preview_lines) + "\n"

    expected_apply = success_document(
        old_manifest=old,
        new_manifest=None,
        claim_id="claim-beta",
        old_claim="The baseline remains 0.50.",
        new_claim="The baseline remains 0.50.",
        dry_run=False,
        written=False,
        changed=False,
    )
    assert main(
        ["claim-correct", str(folder), "--plan", str(same_plan), "--apply", "--json"]
    ) == 0
    assert capsys.readouterr().out == _json_text(expected_apply)
    assert path.read_bytes() == old
    assert backups(folder) == []

    noop_apply_lines = [
        'Claim "claim-beta" already has the requested text.',
        f'Manifest sha256: "{_sha(old)}" (unchanged)',
        REVIEW_FOOTER,
        "Nothing was written. No backup was made.",
    ]
    assert main(["claim-correct", str(folder), "--plan", str(same_plan), "--apply"]) == 0
    assert capsys.readouterr().out == "\n".join(noop_apply_lines) + "\n"
    assert path.read_bytes() == old
    assert backups(folder) == []

    # A changed apply followed by reuse of the old plan is stale even though
    # the planned text now equals the current claim text.
    change_plan = write_plan(tmp_path / "change.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(change_plan), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    changed_bytes = path.read_bytes()
    assert backups(folder) == [f"{MANIFEST}.bak"]

    assert main(
        ["claim-correct", str(folder), "--plan", str(change_plan), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == changed_bytes
    assert backups(folder) == [f"{MANIFEST}.bak"]

    # Refreshing the expected digest reaches the no-op result with no backup.
    refreshed = write_plan(
        tmp_path / "refreshed.json",
        plan_document(changed_bytes, claim="The measured accuracy is 0.92."),
    )
    assert main(
        ["claim-correct", str(folder), "--plan", str(refreshed), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["changed"] is False
    assert data["written"] is False
    assert data["backup"] is None
    assert data["backup_created"] is False
    assert data["current_manifest_sha256"] == data["result_manifest_sha256"] == _sha(changed_bytes)
    assert path.read_bytes() == changed_bytes
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_non_ascii_claim_text_is_ascii_escaped_in_json_and_text(tmp_path, capsys):
    old_text = "The measured café value is 0.91."
    new_text = "The naïve ☃ value is 0.92.\nSecond line."
    folder, path, old = make_exp(tmp_path, alpha=old_text)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, claim=new_text),
    )
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
    ) == 0
    out = capsys.readouterr().out
    assert out.encode("ascii")
    assert b"\r" not in out.encode("ascii")
    data = json.loads(out)
    assert data["old_claim"] == old_text
    assert data["new_claim"] == new_text
    assert list(data) == SUCCESS_JSON_KEYS
    assert main(["claim-correct", str(folder), "--plan", str(plan_path)]) == 0
    text = capsys.readouterr().out
    assert text.encode("ascii")
    lines = text.splitlines()
    assert len(lines) == 6
    assert lines[0] == 'Claim "claim-alpha" text would change:'
    assert lines[1] == "  old claim: " + json.dumps(old_text, ensure_ascii=True)
    assert lines[2] == "  new claim: " + json.dumps(new_text, ensure_ascii=True)
    assert path.read_bytes() == old


def test_flagmark_experiment_and_legacy_claim_correct_parity(tmp_path, capsys):
    from runevidence import flagmark_cli

    folder_a, path_a, old_a = make_exp(tmp_path, name="legacy")
    folder_b, path_b, old_b = make_exp(tmp_path, name="flagmark")
    assert old_a == old_b
    plan_a = write_plan(tmp_path / "plan-a.json", plan_document(old_a))
    plan_b = write_plan(tmp_path / "plan-b.json", plan_document(old_b))

    assert main(["claim-correct", str(folder_a), "--plan", str(plan_a)]) == 0
    legacy_preview = capsys.readouterr().out
    assert flagmark_cli.main(
        ["experiment", "claim-correct", str(folder_b), "--plan", str(plan_b)]
    ) == 0
    flagmark_preview = capsys.readouterr().out
    assert flagmark_preview == legacy_preview

    assert main(
        ["claim-correct", str(folder_a), "--plan", str(plan_a), "--apply", "--json"]
    ) == 0
    legacy_apply = capsys.readouterr().out
    assert flagmark_cli.main(
        [
            "experiment",
            "claim-correct",
            str(folder_b),
            "--plan",
            str(plan_b),
            "--apply",
            "--json",
        ]
    ) == 0
    flagmark_apply = capsys.readouterr().out
    assert flagmark_apply == legacy_apply
    assert path_a.read_bytes() == path_b.read_bytes()


def test_uppercase_expected_digest_is_accepted_and_reporting_is_lowercase(tmp_path, capsys):
    folder, _, old = make_exp(tmp_path)
    digest = _sha(old)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, expected=digest.upper()),
    )
    assert main(["claim-correct", str(folder), "--plan", str(plan_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["expected_manifest_sha256"] == digest
    assert data["current_manifest_sha256"] == digest
    assert data["expected_manifest_sha256"] == data["expected_manifest_sha256"].lower()


# --------------------------------------------------------------------------- #
# Plan validation matrix
# --------------------------------------------------------------------------- #


def _invalid_plan_payload(case: str, old: bytes, plan_path: Path) -> None:
    digest = _sha(old)
    good = plan_document(old)
    secret = "CANARY_PLAN_SECRET_9f3a"
    if case == "malformed":
        write_plan_bytes(plan_path, b"{not valid json " + secret.encode())
        return
    if case == "duplicate-key":
        raw = (
            '{"format":"' + PLAN_FORMAT + '","claim_id":"claim-alpha",'
            '"claim_id":"claim-beta","expected_manifest_sha256":"' + digest + '",'
            '"claim":"' + secret + '"}'
        ).encode("utf-8")
        write_plan_bytes(plan_path, raw)
        return
    if case == "list-root":
        write_plan_bytes(plan_path, b"[]")
        return
    if case == "non-utf8":
        write_plan_bytes(plan_path, b"\xff\xfe" + secret.encode())
        return
    if case == "non-finite":
        raw = (
            '{"format":"' + PLAN_FORMAT + '","claim_id":"claim-alpha",'
            '"expected_manifest_sha256":"' + digest + '","claim":NaN}'
        ).encode("utf-8")
        write_plan_bytes(plan_path, raw)
        return
    if case == "missing-key":
        good.pop("claim")
    elif case == "extra-key":
        good["extra"] = secret
    elif case == "wrong-format":
        good["format"] = "other-format"
    elif case == "claim-id-int":
        good["claim_id"] = 3
    elif case == "claim-id-empty":
        good["claim_id"] = ""
    elif case == "claim-id-whitespace":
        good["claim_id"] = " \t\n "
    elif case == "claim-empty":
        good["claim"] = ""
    elif case == "claim-whitespace":
        good["claim"] = " \n\t "
    elif case == "claim-null":
        good["claim"] = None
    elif case == "expected-int":
        good["expected_manifest_sha256"] = 123
    elif case == "expected-short":
        good["expected_manifest_sha256"] = "a" * 63
    elif case == "expected-long":
        good["expected_manifest_sha256"] = "a" * 65
    elif case == "expected-nonhex":
        good["expected_manifest_sha256"] = "g" * 64
    elif case == "expected-newline":
        good["expected_manifest_sha256"] = "a" * 64 + "\n"
    else:
        raise AssertionError(case)
    write_plan(plan_path, good)


@pytest.mark.parametrize(
    "case",
    [
        "malformed",
        "duplicate-key",
        "list-root",
        "non-utf8",
        "non-finite",
        "missing-key",
        "extra-key",
        "wrong-format",
        "claim-id-int",
        "claim-id-empty",
        "claim-id-whitespace",
        "claim-empty",
        "claim-whitespace",
        "claim-null",
        "expected-int",
        "expected-short",
        "expected-long",
        "expected-nonhex",
        "expected-newline",
    ],
)
def test_invalid_plan_matrix_is_redacted_and_reads_nothing(
    tmp_path, capsys, monkeypatch, case
):
    folder, path, old = make_exp(tmp_path, name="CANARY_MANIFEST_PATH_4d1e")
    before_folder = folder_bytes(folder)
    plan_path = tmp_path / "CANARY_PLAN_PATH_7b2c.json"
    _invalid_plan_payload(case, old, plan_path)
    assert plan_path.exists()

    def denied(*args, **kwargs):
        raise AssertionError("invalid plan read manifest or took lock")

    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)
    for as_json in (True, False):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path)]
        if as_json:
            argv.append("--json")
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == _refusal_text(
            "INVALID_PLAN", as_json=as_json
        )
        for canary in (
            "CANARY_MANIFEST_PATH_4d1e",
            "CANARY_PLAN_PATH_7b2c",
            "CANARY_PLAN_SECRET_9f3a",
        ):
            assert canary not in captured.out
        assert "Traceback" not in captured.out
    assert path.read_bytes() == old
    assert folder_bytes(folder) == before_folder
    assert backups(folder) == []


@pytest.mark.parametrize("case", ["missing", "directory"])
def test_missing_or_directory_plan_is_invalid_plan(tmp_path, capsys, case):
    folder, path, old = make_exp(tmp_path)
    target = tmp_path / ("plan.json" if case == "missing" else "plan-dir")
    if case == "directory":
        target.mkdir()
    assert main(
        ["claim-correct", str(folder), "--plan", str(target), "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_plan_65536_byte_boundary_accepts_and_65537_refuses(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    base = plan_document(old, claim_id="missing-claim", claim="A")
    encoded = json.dumps(base, ensure_ascii=True).encode("utf-8")
    padding = 65_536 - len(encoded)
    assert padding > 0
    base["claim"] = "A" + "x" * padding
    at_limit = json.dumps(base, ensure_ascii=True).encode("utf-8")
    assert len(at_limit) == 65_536
    plan_ok = write_plan_bytes(tmp_path / "at-limit.json", at_limit)

    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_ok), "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("CLAIM_NOT_FOUND")
    assert path.read_bytes() == old
    assert backups(folder) == []

    over = at_limit + b" "
    assert len(over) == 65_537
    plan_over = write_plan_bytes(tmp_path / "over-limit.json", over)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_over), "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")
    assert path.read_bytes() == old
    assert backups(folder) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink and FIFO behavior")
def test_plan_symlink_rules_and_fifo_refusal_without_blocking(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    good_plan = write_plan(tmp_path / "plan.json", plan_document(old))

    link = tmp_path / "plan-link.json"
    link.symlink_to(good_plan)
    assert main(["claim-correct", str(folder), "--plan", str(link), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert path.read_bytes() == old

    directory_target = tmp_path / "plan-dir"
    directory_target.mkdir()
    dir_link = tmp_path / "plan-dir-link.json"
    dir_link.symlink_to(directory_target)
    assert main(["claim-correct", str(folder), "--plan", str(dir_link), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")

    dangling = tmp_path / "plan-dangling.json"
    dangling.symlink_to(tmp_path / "missing-target.json")
    assert main(["claim-correct", str(folder), "--plan", str(dangling), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")

    loop_a = tmp_path / "loop-a.json"
    loop_b = tmp_path / "loop-b.json"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    assert main(["claim-correct", str(folder), "--plan", str(loop_a), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")

    fifo = tmp_path / "plan-fifo.json"
    os.mkfifo(fifo)
    fifo_link = tmp_path / "plan-fifo-link.json"
    fifo_link.symlink_to(fifo)
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    for operand in (fifo, fifo_link):
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "runevidence.cli",
                "claim-correct",
                str(folder),
                "--plan",
                str(operand),
                "--json",
            ],
            cwd=str(REPO),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert completed.returncode == 2
        assert completed.stdout == _refusal_text("INVALID_PLAN")
        assert completed.stderr == ""
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_plan_open_fstat_and_midread_oserror_map_to_invalid_plan(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    good_plan = write_plan(tmp_path / "plan.json", plan_document(old))
    before_folder = folder_bytes(folder)

    def denied(*args, **kwargs):
        raise AssertionError("invalid plan reached manifest or lock")

    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)

    real_open = os.open

    def bad_open(*args, **kwargs):
        raise OSError(errno.EIO, "CANARY_OPEN_ERROR")

    monkeypatch.setattr(claim_correct.os, "open", bad_open)
    assert main(
        ["claim-correct", str(folder), "--plan", str(good_plan), "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_OPEN_ERROR" not in out
    monkeypatch.setattr(claim_correct.os, "open", real_open)

    def bad_fstat(fd):
        raise OSError(errno.EIO, "CANARY_FSTAT_ERROR")

    monkeypatch.setattr(claim_correct.os, "fstat", bad_fstat)
    assert main(
        ["claim-correct", str(folder), "--plan", str(good_plan), "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_FSTAT_ERROR" not in out
    monkeypatch.undo()
    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)

    real_read = os.read

    def bad_read(fd, size):
        raise OSError(errno.EIO, "CANARY_READ_ERROR")

    monkeypatch.setattr(claim_correct.os, "read", bad_read)
    assert main(
        ["claim-correct", str(folder), "--plan", str(good_plan), "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_READ_ERROR" not in out
    assert path.read_bytes() == old
    assert folder_bytes(folder) == before_folder
    assert backups(folder) == []


# --------------------------------------------------------------------------- #
# Manifest and edit refusals
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "invalid-utf8",
        "invalid-json",
        "duplicate-key",
        "non-finite",
        "schema-invalid",
    ],
)
def test_invalid_manifest_refuses_manifest_invalid_without_write(
    tmp_path, capsys, case
):
    folder = tmp_path / "CANARY_MANIFEST_DIR_a1b2"
    folder.mkdir()
    path = folder / MANIFEST
    if case == "missing":
        pass
    elif case == "invalid-utf8":
        path.write_bytes(b"\xff\xfeCANARY_MANIFEST_SECRET")
    elif case == "invalid-json":
        path.write_bytes(b"{not json CANARY_MANIFEST_SECRET")
    elif case == "duplicate-key":
        path.write_bytes(
            b'{"project":{"id":"p","id":"q","name":"x"},"schema_version":"0.1"}'
        )
    elif case == "non-finite":
        path.write_bytes(
            b'{"project":{"id":"p","name":NaN},"schema_version":"0.1"}'
        )
    elif case == "schema-invalid":
        path.write_bytes(b'{"project":{"name":"Missing id"},"schema_version":"0.1"}')
    old = path.read_bytes() if path.exists() else None
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old or b"", claim_id="claim-alpha", claim="CANARY_CLAIM_SECRET"),
    )
    for apply in (False, True):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("MANIFEST_INVALID")
        assert "CANARY" not in out
        assert str(folder) not in out
        assert "Traceback" not in out
    if old is None:
        assert not path.exists()
    else:
        assert path.read_bytes() == old
    assert backups(folder) == []


def test_unreadable_manifest_maps_to_manifest_invalid(tmp_path, capsys, monkeypatch):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    real_read_bytes = Path.read_bytes

    def unreadable(self):
        if self == path:
            raise OSError(errno.EACCES, "CANARY_MANIFEST_READ_SECRET")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", unreadable)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("MANIFEST_INVALID")
    assert "CANARY_MANIFEST_READ_SECRET" not in out
    assert str(folder) not in out
    assert backups(folder) == []


def test_preview_missing_folder_is_manifest_invalid_and_apply_admission_order(
    tmp_path, capsys
):
    missing = tmp_path / "CANARY_MISSING_PARENT" / "CANARY_MISSING_FOLDER"
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(b"", claim_id="claim-alpha", claim="x"),
    )
    assert main(
        ["claim-correct", str(missing), "--plan", str(plan_path), "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("MANIFEST_INVALID")
    assert main(
        [
            "claim-correct",
            str(missing),
            "--plan",
            str(plan_path),
            "--apply",
            "--json",
        ]
    ) == 2
    out = capsys.readouterr().out
    if os.name == "posix" and cli._directory_flock_available():
        assert out == _refusal_text("LOCK_UNAVAILABLE")
    else:
        assert out == _refusal_text("MANIFEST_INVALID")
    assert "CANARY" not in out
    assert not missing.exists()
    assert not missing.parent.exists()


def test_missing_manifest_inside_existing_folder_apply_is_manifest_invalid(
    tmp_path, capsys
):
    folder = tmp_path / "empty-exp"
    folder.mkdir()
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(b"", claim_id="claim-alpha", claim="x"),
    )
    for apply in (False, True):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("MANIFEST_INVALID")
    assert not (folder / MANIFEST).exists()


def test_stale_manifest_wrong_digest_and_second_intervening_edit(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    wrong_digest = "0" * 64
    wrong_plan = write_plan(
        tmp_path / "wrong.json",
        plan_document(old, expected=wrong_digest),
    )
    for as_json in (True, False):
        argv = ["claim-correct", str(folder), "--plan", str(wrong_plan)]
        if as_json:
            argv.extend(["--apply", "--json"])
        else:
            argv.append("--apply")
        # For the JSON case use apply; for the text case also apply.
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("STALE_MANIFEST", as_json=as_json)
        assert path.read_bytes() == old
        assert backups(folder) == []

    ready_plan = write_plan(tmp_path / "ready.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(ready_plan), "--json"]
    ) == 0
    capsys.readouterr()
    edit_file = tmp_path / "edit.json"
    edit_file.write_text(
        json.dumps({"id": "claim-beta", "claim": "Intervening edit."}),
        encoding="utf-8",
    )
    assert main(
        ["evidence", "edit", str(folder), "--file", str(edit_file)]
    ) == 0
    capsys.readouterr()
    intervening = path.read_bytes()
    assert intervening != old

    assert main(
        ["claim-correct", str(folder), "--plan", str(ready_plan), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == intervening
    assert backups(folder) == []


@pytest.mark.parametrize(
    ("failure", "as_json"),
    [
        ("mismatch", True),
        ("mismatch", False),
        ("read_error", True),
        ("read_error", False),
    ],
)
def test_prebackup_recheck_refuses_stale_without_backup(
    tmp_path, capsys, monkeypatch, failure, as_json
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    real_read_bytes = Path.read_bytes
    calls = {"count": 0}

    def intercept(self):
        if self == path:
            calls["count"] += 1
            if calls["count"] == 2:
                if failure == "mismatch":
                    return b'{"intervening": true}\n'
                raise OSError(errno.EIO, "CANARY_PREBACKUP_READ_SECRET")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", intercept)
    argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--apply"]
    if as_json:
        argv.append("--json")
    assert main(argv) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("STALE_MANIFEST", as_json=as_json)
    assert "CANARY_PREBACKUP_READ_SECRET" not in out
    assert str(folder) not in out
    assert calls["count"] == 2
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_unknown_id_is_claim_not_found(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, claim_id="CANARY_UNKNOWN_ID", claim="CANARY_TEXT"),
    )
    for apply in (False, True):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("CLAIM_NOT_FOUND")
        assert "CANARY" not in out
        assert str(folder) not in out
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_duplicate_claim_id_is_ambiguous_claim(tmp_path, capsys):
    folder = tmp_path / "ambiguous"
    document = minimal_doc()
    document["evidence"].append(
        {
            "id": "claim-alpha",
            "claim": "A duplicate claim entry.",
            "supports": [],
            "contradicts": [],
        }
    )
    path, old = write_manifest(folder, document)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, claim="Replacement text."),
    )
    for apply in (False, True):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("AMBIGUOUS_CLAIM")
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_existing_evidence_edit_validation_failure_is_invalid_edit(tmp_path, capsys):
    folder = tmp_path / "broken-ref"
    document = minimal_doc()
    document["evidence"][0]["supports"] = ["CANARY_MISSING_RESULT"]
    path, old = write_manifest(folder, document)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, claim="Replacement text with valid shape."),
    )
    for apply in (False, True):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("INVALID_EDIT")
        assert "CANARY_MISSING_RESULT" not in out
        assert str(folder) not in out
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_apply_and_dry_run_are_mutually_exclusive_grammar_refusals(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def denied(*args, **kwargs):
        raise AssertionError("usage refusal read plan or manifest")

    monkeypatch.setattr(cli.claim_correct, "read_plan", denied)
    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)
    for argv in (
        [
            "claim-correct",
            str(folder),
            "--plan",
            str(plan_path),
            "--apply",
            "--dry-run",
        ],
        ["claim-correct", str(folder), "--apply", "--dry-run"],
        ["claim-correct", str(folder), "--plan"],
        ["claim-correct", str(folder), "--plan", str(plan_path), "--strict"],
    ):
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "error:" in captured.err
    assert path.read_bytes() == old
    assert backups(folder) == []


# --------------------------------------------------------------------------- #
# Backup, save and failure injection
# --------------------------------------------------------------------------- #


def test_backup_failure_refuses_and_keeps_earlier_backup_and_manifest(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    earlier = b"earlier backup bytes\n"
    (folder / f"{MANIFEST}.bak").write_bytes(earlier)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_backup(out, data):
        raise OSError(errno.EACCES, "CANARY_BACKUP_SECRET")

    monkeypatch.setattr(cli, "_write_backup_generation", fail_backup)
    for as_json in (True, False):
        argv = ["claim-correct", str(folder), "--plan", str(plan_path), "--apply"]
        if as_json:
            argv.append("--json")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("BACKUP_FAILED", as_json=as_json)
        assert "CANARY_BACKUP_SECRET" not in out
        assert str(folder) not in out
    assert path.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == earlier
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_save_raw_stale_error_maps_to_save_failed_with_backup_base_name(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    intervening = minimal_doc(alpha="A concurrent writer changed this.").copy()
    intervening_bytes = dump_raw(intervening).encode("utf-8")
    real_save_raw = cli.save_raw

    def racing_save(raw, target, *, expected_bytes):
        # Simulate a non-cooperating writer landing after the pre-backup
        # recheck. The real save_raw stale-byte check then raises OSError.
        target.write_bytes(intervening_bytes)
        return real_save_raw(raw, target, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", racing_save)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak", as_json=True
    )
    assert str(folder) not in out
    assert "Manifest changed since it was loaded" not in out
    document = json.loads(out)
    assert list(document) == REFUSAL_JSON_KEYS + ["backup"]
    assert "ERROR (" not in document["error"]
    assert path.read_bytes() == intervening_bytes
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    assert not any(".tmp" in p.name for p in folder.iterdir())


def test_save_raw_generic_oserror_text_maps_to_save_failed_without_raw_error(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_save(raw, target, *, expected_bytes):
        raise OSError(errno.EIO, "CANARY_SAVE_SECRET")

    monkeypatch.setattr(cli, "save_raw", fail_save)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak", as_json=False
    )
    assert "CANARY_SAVE_SECRET" not in out
    assert str(folder) not in out
    assert out.count("ERROR (") == 1
    assert path.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old


def test_os_replace_failure_maps_to_save_failed_and_leaves_no_temp(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_replace(source, destination, *args, **kwargs):
        raise OSError(errno.EIO, "CANARY_REPLACE_SECRET")

    monkeypatch.setattr(manifest_module.os, "replace", fail_replace)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("SAVE_FAILED", backup=f"{MANIFEST}.bak")
    assert "CANARY_REPLACE_SECRET" not in out
    assert str(folder) not in out
    assert path.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    assert not any(".tmp" in p.name for p in folder.iterdir())


def test_cleanup_failure_after_committed_replace_still_reports_success(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_doc = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes = dump_raw(new_doc).encode("utf-8")
    calls: list[Path] = []

    class StagedPath(type(Path())):
        def unlink(self, missing_ok: bool = False) -> None:
            calls.append(self)
            raise OSError(errno.EIO, "simulated cleanup failure")

    monkeypatch.setattr(manifest_module, "Path", StagedPath)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    out = capsys.readouterr().out
    expected = success_document(
        old_manifest=old,
        new_manifest=new_bytes,
        dry_run=False,
        written=True,
        backup=f"{MANIFEST}.bak",
        backup_created=True,
    )
    assert out == _json_text(expected)
    assert calls
    assert path.read_bytes() == new_bytes
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert not any(".tmp" in p.name for p in folder.iterdir())


def test_backup_reuse_sets_backup_created_false_and_already_saved_wording(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path, name="reuse")
    existing = folder / f"{MANIFEST}.bak"
    existing.write_bytes(old)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_doc = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes = dump_raw(new_doc).encode("utf-8")
    expected = success_document(
        old_manifest=old,
        new_manifest=new_bytes,
        dry_run=False,
        written=True,
        backup=f"{MANIFEST}.bak",
        backup_created=False,
    )

    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    out = capsys.readouterr().out
    assert out == _json_text(expected)
    assert json.loads(out)["backup_created"] is False
    assert path.read_bytes() == new_bytes
    assert existing.read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]

    folder2, path2, old2 = make_exp(tmp_path, name="reuse-text")
    existing2 = folder2 / f"{MANIFEST}.bak"
    existing2.write_bytes(old2)
    plan2 = write_plan(tmp_path / "plan2.json", plan_document(old2))
    new_doc2 = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes2 = dump_raw(new_doc2).encode("utf-8")
    assert main(
        ["claim-correct", str(folder2), "--plan", str(plan2), "--apply"]
    ) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        'Claim "claim-alpha" text changed.',
        '  old claim: "The measured accuracy is 0.91."',
        '  new claim: "The measured accuracy is 0.92."',
        f'Manifest sha256: "{_sha(old2)}" -> "{_sha(new_bytes2)}"',
        "The previous manifest is already saved in runevidence.json.bak",
        REVIEW_FOOTER,
    ]
    assert path2.read_bytes() == new_bytes2
    assert existing2.read_bytes() == old2
    assert backups(folder2) == [f"{MANIFEST}.bak"]


def test_backup_reuse_refuses_hardlink_and_symlink_aliases(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path, name="hardlink-backup")
    hardlink = folder / f"{MANIFEST}.bak"
    try:
        os.link(path, hardlink)
    except OSError as exc:
        pytest.skip(f"hard links unavailable: {exc}")
    plan_path = write_plan(tmp_path / "plan-hardlink.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["backup"] == f"{MANIFEST}.bak.2"
    assert data["backup_created"] is True
    assert hardlink.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak.2").read_bytes() == old

    if os.name != "posix":
        return
    folder2, path2, old2 = make_exp(tmp_path, name="symlink-backup")
    symlink_backup = folder2 / f"{MANIFEST}.bak"
    symlink_backup.symlink_to(MANIFEST)
    plan2 = write_plan(tmp_path / "plan-symlink.json", plan_document(old2))
    assert main(
        ["claim-correct", str(folder2), "--plan", str(plan2), "--apply", "--json"]
    ) == 0
    data2 = json.loads(capsys.readouterr().out)
    assert data2["backup"] == f"{MANIFEST}.bak.2"
    assert data2["backup_created"] is True
    assert symlink_backup.is_symlink()
    assert (folder2 / f"{MANIFEST}.bak.2").read_bytes() == old2
    assert path2.read_bytes() != old2


@pytest.mark.skipif(os.name != "posix", reason="POSIX manifest symlink behavior")
def test_manifest_symlink_to_regular_file_is_followed_and_written(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    real = folder / "real-manifest.json"
    path.rename(real)
    path.symlink_to("real-manifest.json")
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["written"] is True
    assert path.is_symlink()
    assert real.read_bytes() != old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old


def test_backup_newest_different_bytes_creates_next_generation(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    existing = folder / f"{MANIFEST}.bak"
    original_backup = b"older generation bytes\n"
    existing.write_bytes(original_backup)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["backup"] == f"{MANIFEST}.bak.2"
    assert data["backup_created"] is True
    assert existing.read_bytes() == original_backup
    assert (folder / f"{MANIFEST}.bak.2").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak", f"{MANIFEST}.bak.2"]


# --------------------------------------------------------------------------- #
# Legacy unlocked path, crash simulation and artifact boundary
# --------------------------------------------------------------------------- #


def test_legacy_unlocked_path_when_directory_flock_unavailable(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_doc = minimal_doc(alpha="The measured accuracy is 0.92.")
    new_bytes = dump_raw(new_doc).encode("utf-8")
    monkeypatch.setattr(cli, "_directory_flock_available", lambda: False)
    monkeypatch.setattr(
        cli,
        "_writer_lock",
        lambda target, *, enabled=True, follow_manifest_symlink=True: contextlib.nullcontext(target),
    )
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    out = capsys.readouterr().out
    assert "BUSY" not in out
    assert json.loads(out)["written"] is True
    assert path.read_bytes() == new_bytes
    assert backups(folder) == [f"{MANIFEST}.bak"]
    # The stale-digest refusal still holds on the legacy path.
    old_plan = write_plan(tmp_path / "old.json", plan_document(old))
    assert main(
        ["claim-correct", str(folder), "--plan", str(old_plan), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == new_bytes
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_legacy_unlocked_save_raw_stale_check_maps_to_save_failed(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    monkeypatch.setattr(cli, "_directory_flock_available", lambda: False)
    monkeypatch.setattr(
        cli,
        "_writer_lock",
        lambda target, *, enabled=True, follow_manifest_symlink=True: contextlib.nullcontext(target),
    )
    intervening = dump_raw(minimal_doc(beta="Intervening on legacy path.")).encode("utf-8")
    real_save_raw = cli.save_raw

    def racing_save(raw, target, *, expected_bytes):
        target.write_bytes(intervening)
        return real_save_raw(raw, target, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", racing_save)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak"
    )
    assert path.read_bytes() == intervening
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old


def test_crash_before_save_leaves_manifest_and_reuses_backup_honestly(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    crash_code = (
        "import os, sys\n"
        "from runevidence import cli\n"
        "def crash(*args, **kwargs):\n"
        "    os._exit(97)\n"
        "cli.save_raw = crash\n"
        "raise SystemExit(cli.main([\n"
        f"    'claim-correct', {str(folder)!r}, '--plan', {str(plan_path)!r}, '--apply', '--json'\n"
        "]))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", crash_code],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 97
    assert path.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    assert not any(".tmp" in p.name for p in folder.iterdir())

    # Retrying the same plan succeeds and reports the pre-crash backup honestly.
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["written"] is True
    assert data["backup"] == f"{MANIFEST}.bak"
    assert data["backup_created"] is False
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_claim_correct_never_reads_or_writes_artifact_files_and_reports_boundary(
    tmp_path, capsys, monkeypatch
):
    folder = tmp_path / "boundary"
    path, old, source = make_rich_manifest(folder)
    source_bytes = source.read_bytes()
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(
            old,
            claim_id="claim-control-ppo-loss",
            claim="The illustrative replacement claim text.",
        ),
    )
    real_read_bytes = Path.read_bytes
    real_write_bytes = Path.write_bytes
    source_resolved = source.resolve()

    def read_guard(self):
        assert self.resolve() != source_resolved, "claim-correct read an artifact"
        return real_read_bytes(self)

    def write_guard(self, data):
        assert self.resolve() != source_resolved, "claim-correct wrote an artifact"
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "read_bytes", read_guard)
    monkeypatch.setattr(Path, "write_bytes", write_guard)
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--json"]
    ) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["human_review"] == "human_supplied_claim_text"
    assert preview["evidence_verification"] == "not_performed"
    assert preview["scientific_validity"] == "not_evaluated"
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["human_review"] == "human_supplied_claim_text"
    assert applied["evidence_verification"] == "not_performed"
    assert applied["scientific_validity"] == "not_evaluated"
    monkeypatch.undo()
    assert source.read_bytes() == source_bytes
    rewritten = json.loads(path.read_bytes())
    assert rewritten["results"][0]["value"] == 0.8709
    assert rewritten["evidence"][0]["claim"] == "The illustrative replacement claim text."


# --------------------------------------------------------------------------- #
# Integration with validate, rehash and claim-review
# --------------------------------------------------------------------------- #


def test_celeste_like_rehash_correction_and_claim_review_before_after(tmp_path, capsys):
    folder = tmp_path / "variation" / "experiment"
    path, initial_bytes, source = make_rich_manifest(
        folder,
        claim_text=(
            "The standard PPO control recipe recorded a median drop of 0.8709."
        ),
        median=0.8709,
    )
    before = tmp_path / "before.json"
    before.write_bytes(initial_bytes)
    assert main(["validate", str(folder), "--strict"]) == 0
    capsys.readouterr()

    source.write_bytes(
        source.read_bytes().replace(b"0.8709", b"0.75")
    )
    assert main(["validate", str(folder), "--strict"]) == 1
    capsys.readouterr()
    assert main(["rehash", str(folder), "id:docs-results-mixed-self-distillation-ppo.json"]) == 0
    capsys.readouterr()
    rehashed_bytes = path.read_bytes()
    source_after_rehash = source.read_bytes()
    assert main(["validate", str(folder), "--strict"]) == 0
    capsys.readouterr()
    assert main(["claim-review", str(folder), "--before", str(before), "--gate"]) == 1
    capsys.readouterr()

    replacement = (
        "The standard PPO control recipe recorded a median drop of 0.75."
    )
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(
            rehashed_bytes,
            claim_id="claim-control-ppo-loss",
            claim=replacement,
        ),
    )
    assert main(["claim-correct", str(folder), "--plan", str(plan_path), "--json"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["written"] is False
    assert path.read_bytes() == rehashed_bytes
    assert main(
        ["claim-correct", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["written"] is True
    assert source.read_bytes() == source_after_rehash
    assert main(["validate", str(folder), "--strict"]) == 0
    capsys.readouterr()

    assert main(["claim-review", str(folder), "--json"]) == 0
    current = json.loads(capsys.readouterr().out)
    assert current["claim_review"]["outstanding"] == 0
    assert current["scientific_validity"] == "not_evaluated"

    assert main(["claim-review", str(folder), "--before", str(before), "--gate"]) == 1
    capsys.readouterr()
    assert main(["claim-review", str(folder), "--before", str(before), "--json"]) == 0
    before_after = json.loads(capsys.readouterr().out)
    assert before_after["claim_review"]["outstanding"] == 1
    claim = next(c for c in before_after["claims"] if c["id"] == "claim-control-ppo-loss")
    assert claim["claim"] == replacement
    assert claim["reasons"] == ["claim_changed", "dependency_changed"]

    # An independent later source mutation is not silently clean.
    source.write_bytes(source.read_bytes().replace(b"\"median_drop\": 0.75", b"\"median_drop\": 0.5"))
    assert main(["validate", str(folder), "--strict"]) == 1
    capsys.readouterr()
    assert main(["claim-review", str(folder), "--json"]) == 0
    broken = json.loads(capsys.readouterr().out)
    assert broken["integrity"]["passed"] is False
    assert main(["claim-review", str(folder), "--gate"]) == 1
    capsys.readouterr()
