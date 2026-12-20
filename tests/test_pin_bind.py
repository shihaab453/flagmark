"""Opt-in local provenance-pin binding: plans, preview, apply, refusals."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from runevidence import cli, pin_bind
from runevidence.cli import main
from runevidence.manifest import dump_raw

REPO = Path(__file__).resolve().parents[1]
MANIFEST = "runevidence.json"
PLAN_FORMAT = "runevidence-provenance-pin-binding-plan-v1"
RESULT_FORMAT = "runevidence-provenance-pin-bind-v1"
SUCCESS_JSON_KEYS = [
    "format",
    "ok",
    "dry_run",
    "written",
    "changed",
    "run_id",
    "pin_name",
    "artifact_id",
    "declared_sha256",
    "recorded_artifact_sha256",
    "verified_artifact_sha256",
    "expected_manifest_sha256",
    "current_manifest_sha256",
    "result_manifest_sha256",
    "backup",
    "backup_created",
    "local_verification",
    "scientific_validity",
    "exit_code",
]
REFUSAL_JSON_KEYS = ["format", "ok", "code", "error", "exit_code"]
REFUSAL_MESSAGES = {
    "INVALID_PLAN": (
        "The provenance-pin binding plan is malformed, unavailable or too large; "
        "nothing was written."
    ),
    "MANIFEST_INVALID": "The manifest could not be loaded; nothing was written.",
    "STALE_MANIFEST": (
        "The manifest changed since the plan was prepared; nothing was written. "
        "No backup was made."
    ),
    "RUN_NOT_FOUND": (
        "The manifest has no run with the planned ID; nothing was written."
    ),
    "AMBIGUOUS_RUN": (
        "The manifest has more than one run with the planned ID; nothing was "
        "written."
    ),
    "PIN_NOT_FOUND": (
        "The planned run has no provenance pin with the planned name; nothing was "
        "written."
    ),
    "AMBIGUOUS_PIN": (
        "The planned run has more than one provenance pin with the planned name; "
        "nothing was written."
    ),
    "INVALID_PIN": (
        "The planned provenance pin or pin list is malformed; nothing was written."
    ),
    "ALREADY_BOUND": (
        "The planned provenance pin already names a different artifact; nothing "
        "was written."
    ),
    "ARTIFACT_NOT_FOUND": (
        "The manifest has no artifact with the planned ID; nothing was written."
    ),
    "AMBIGUOUS_ARTIFACT": (
        "The manifest has more than one artifact with the planned ID; nothing was "
        "written."
    ),
    "ARTIFACT_NOT_VERIFIABLE": (
        "The planned artifact is not a present, readable, non-volatile regular "
        "file with a recorded digest; nothing was written."
    ),
    "ARTIFACT_STALE": (
        "The planned artifact bytes no longer match the recorded artifact digest; "
        "nothing was written."
    ),
    "PIN_DIGEST_MISMATCH": (
        "The verified artifact digest differs from the declared pin digest; "
        "nothing was written."
    ),
    "INVALID_EDIT": (
        "The planned pin binding is not valid for this manifest; nothing was "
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
LOCAL_LINE = (
    "Local verification: artifact bytes matched the declared pin digest. "
    "Scientific validity: not evaluated."
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_text(document: object) -> str:
    return json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2) + "\n"


def _refusal_message(code: str, backup: str | None = None) -> str:
    message = REFUSAL_MESSAGES[code]
    if code == "SAVE_FAILED":
        message = message.format(backup=backup)
    return message


def _refusal_text(
    code: str, *, backup: str | None = None, as_json: bool = True
) -> str:
    message = _refusal_message(code, backup)
    if not as_json:
        return f"ERROR ({code}): {message}\n"
    document: dict = {
        "format": RESULT_FORMAT,
        "ok": False,
        "code": code,
        "error": message,
        "exit_code": 2,
    }
    if code == "SAVE_FAILED":
        document["backup"] = backup
    return _json_text(document)


def success_document(
    *,
    old_manifest: bytes,
    new_manifest: bytes | None,
    dry_run: bool,
    written: bool,
    changed: bool = True,
    run_id: str = "run-a",
    pin_name: str = "pin-a",
    artifact_id: str = "art-plan",
    declared_sha256: str | None = None,
    recorded_sha256: str | None = None,
    verified_sha256: str | None = None,
    expected: str | None = None,
    backup: str | None = None,
    backup_created: bool = False,
) -> dict:
    current = _sha(old_manifest)
    result = current if not changed else _sha(new_manifest)
    source_hash = _sha(PLAN_BYTES)
    return {
        "format": RESULT_FORMAT,
        "ok": True,
        "dry_run": dry_run,
        "written": written,
        "changed": changed,
        "run_id": run_id,
        "pin_name": pin_name,
        "artifact_id": artifact_id,
        "declared_sha256": declared_sha256 or source_hash,
        "recorded_artifact_sha256": recorded_sha256 or source_hash,
        "verified_artifact_sha256": verified_sha256 or source_hash,
        "expected_manifest_sha256": expected or current,
        "current_manifest_sha256": current,
        "result_manifest_sha256": result,
        "backup": backup,
        "backup_created": backup_created,
        "local_verification": "artifact_bytes_match_declared_pin_digest",
        "scientific_validity": "not_evaluated",
        "exit_code": 0,
    }


PLAN_BYTES = b'{"decision": {"median": 0.5}, "steps": [1, 2]}\n'
OTHER_BYTES = b'{"other": true}\n'


def base_document(
    *,
    artifact_bytes: bytes = PLAN_BYTES,
    artifact_sha: str | None = None,
    declared_sha: str | None = None,
    artifact_id: str = "art-plan",
    path: str = "data/plan.json",
    result_locator: object = "/decision/median",
    schema_version: str = "0.2",
) -> dict:
    digest = _sha(artifact_bytes)
    return {
        "schema_version": schema_version,
        "project": {
            "id": "proj",
            "name": "Pin binding probe",
            "description": "Synthetic local fixture",
            "tags": ["pin", "probe"],
            "metadata": {"owner": "fixture"},
        },
        "runs": [
            {
                "id": "run-a",
                "name": "Run A",
                "started_at": "2026-12-20T00:00:00Z",
                "params": {"seed": 3},
                "conditions": {"environment": {"seed": 3}},
                "metadata": {
                    "role": "analysis-summary",
                    "analysis_summary": {
                        "source_artifacts": [artifact_id],
                        "contributing_runs": ["run-b"],
                        "notes": "keep this summary",
                    },
                    "celeste_rl_source": {"commit": "abc123"},
                    "provenance_pins": [
                        {
                            "name": "pin-a",
                            "sha256": declared_sha or digest,
                            "notes": "keep this pin note",
                        },
                        {
                            "name": "pin-b",
                            "sha256": "1" * 64,
                            "notes": "other pin",
                        },
                    ],
                    "z_tail": "last metadata key",
                },
            },
            {
                "id": "run-b",
                "name": "Run B",
                "metadata": {"other": True},
            },
        ],
        "artifacts": [
            {
                "id": artifact_id,
                "path": path,
                "kind": "config",
                "run_id": "run-a",
                "sha256": artifact_sha or digest,
                "size_bytes": len(artifact_bytes),
                "metadata": {"source": "local copy"},
            },
            {
                "id": "art-other",
                "path": "data/other.json",
                "kind": "metrics",
                "run_id": "run-b",
                "sha256": _sha(OTHER_BYTES),
                "size_bytes": len(OTHER_BYTES),
            },
        ],
        "results": [
            {
                "id": "res-a",
                "run_id": "run-a",
                "name": "metric",
                "value": 0.5,
                "artifact_id": artifact_id,
                "locator": result_locator,
                "metadata": {"unit": "x"},
            }
        ],
        "evidence": [
            {
                "id": "claim-a",
                "claim": "Recorded claim text.",
                "supports": ["res-a"],
                "contradicts": [],
                "source": "docs/report.md",
                "metadata": {"reviewer": "n"},
            }
        ],
        "relationships": [
            {
                "source": "claim-a",
                "target": "res-a",
                "type": "supports",
                "note": "recorded link",
            }
        ],
    }


def write_manifest(folder: Path, document: dict) -> tuple[Path, bytes]:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MANIFEST
    data = dump_raw(document).encode("utf-8")
    path.write_bytes(data)
    return path, data


def make_exp(
    tmp_path: Path,
    *,
    name: str = "exp",
    document: dict | None = None,
    artifact_bytes: bytes = PLAN_BYTES,
    artifact_rel: str = "data/plan.json",
) -> tuple[Path, Path, bytes]:
    folder = tmp_path / name
    doc = document if document is not None else base_document(artifact_bytes=artifact_bytes)
    path, data = write_manifest(folder, doc)
    artifact = folder / artifact_rel
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(artifact_bytes)
    other = folder / "data" / "other.json"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(OTHER_BYTES)
    return folder, path, data


def plan_document(
    manifest_bytes: bytes,
    *,
    run_id: str = "run-a",
    pin_name: str = "pin-a",
    artifact_id: str = "art-plan",
    expected: str | None = None,
) -> dict:
    return {
        "format": PLAN_FORMAT,
        "run_id": run_id,
        "pin_name": pin_name,
        "artifact_id": artifact_id,
        "expected_manifest_sha256": _sha(manifest_bytes) if expected is None else expected,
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


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def expected_applied(manifest_bytes: bytes) -> bytes:
    document = json.loads(manifest_bytes)
    document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = "art-plan"
    return dump_raw(document).encode("utf-8")


def assert_refusal(
    capsys, folder: Path, plan_path: Path, old: bytes, code: str, *,
    backup: str | None = None, apply: bool = False
):
    before = snapshot(folder)
    for as_json in (True, False):
        argv = [
            "pin-bind",
            str(folder),
            "--plan",
            str(plan_path),
            *(["--apply"] if apply else []),
            *(["--json"] if as_json else []),
        ]
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == _refusal_text(code, backup=backup, as_json=as_json)
        assert plan_path.name not in captured.out
        assert str(folder) not in captured.out
        assert "Traceback" not in captured.out
    assert folder.joinpath(MANIFEST).read_bytes() == old
    assert snapshot(folder) == before
    assert backups(folder) == []


# --------------------------------------------------------------------------- #
# Preview and apply exact behavior
# --------------------------------------------------------------------------- #


def test_preview_apply_json_exact_preserves_metadata_and_creates_backup(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path)
    source = folder / "data" / "plan.json"
    source_bytes = source.read_bytes()
    source_mtime = source.stat().st_mtime_ns
    if os.name != "nt":
        path.chmod(0o640)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_bytes = expected_applied(old)
    expected_preview = success_document(
        old_manifest=old, new_manifest=new_bytes, dry_run=True, written=False
    )

    assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == _json_text(expected_preview)
    assert list(json.loads(captured.out)) == SUCCESS_JSON_KEYS
    assert str(folder) not in captured.out
    assert str(plan_path) not in captured.out
    assert path.read_bytes() == old
    assert backups(folder) == []

    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--dry-run", "--json"]
    ) == 0
    assert capsys.readouterr().out == _json_text(expected_preview)
    assert path.read_bytes() == old

    preview_lines = [
        'Pin "pin-a" on run "run-a" would name artifact "art-plan".',
        f'  declared pin sha256: "{_sha(PLAN_BYTES)}"',
        f'  verified artifact sha256: "{_sha(PLAN_BYTES)}"',
        f'Manifest sha256: "{_sha(old)}" -> "{_sha(new_bytes)}"',
        LOCAL_LINE,
        "Dry run: nothing was written. No backup was made.",
    ]
    assert main(["pin-bind", str(folder), "--plan", str(plan_path)]) == 0
    assert capsys.readouterr().out == "\n".join(preview_lines) + "\n"

    expected_apply = success_document(
        old_manifest=old,
        new_manifest=new_bytes,
        dry_run=False,
        written=True,
        backup=f"{MANIFEST}.bak",
        backup_created=True,
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == _json_text(expected_apply)
    assert list(json.loads(captured.out)) == SUCCESS_JSON_KEYS
    assert path.read_bytes() == new_bytes
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]
    assert not any(".tmp" in p.name for p in folder.iterdir())
    assert source.read_bytes() == source_bytes
    assert source.stat().st_mtime_ns == source_mtime
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640

    old_doc = json.loads(old)
    new_doc = json.loads(new_bytes)
    run_old = old_doc["runs"][0]["metadata"]
    run_new = new_doc["runs"][0]["metadata"]
    unchanged = json.loads(json.dumps(run_new))
    del unchanged["provenance_pins"][0]["artifact_id"]
    assert unchanged == run_old
    assert list(run_new) == [
        "role", "analysis_summary", "celeste_rl_source",
        "provenance_pins", "z_tail",
    ]
    assert list(run_new["provenance_pins"][0]) == [
        "name", "sha256", "notes", "artifact_id",
    ]
    assert run_new["provenance_pins"][0]["sha256"] == run_old["provenance_pins"][0]["sha256"]
    assert run_new["provenance_pins"][1] == run_old["provenance_pins"][1]
    assert new_doc["project"] == old_doc["project"]
    assert new_doc["runs"][1] == old_doc["runs"][1]
    assert new_doc["artifacts"] == old_doc["artifacts"]
    assert new_doc["results"] == old_doc["results"]
    assert new_doc["evidence"] == old_doc["evidence"]
    assert new_doc["relationships"] == old_doc["relationships"]


def test_apply_text_exact_and_existing_null_artifact_id_updates_in_place(
    tmp_path, capsys
):
    document = base_document()
    document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = None
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_bytes = expected_applied(old)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply"]
    ) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        'Pin "pin-a" on run "run-a" is now bound to artifact "art-plan".',
        f'  declared pin sha256: "{_sha(PLAN_BYTES)}"',
        f'  verified artifact sha256: "{_sha(PLAN_BYTES)}"',
        f'Manifest sha256: "{_sha(old)}" -> "{_sha(new_bytes)}"',
        "Saved the previous manifest to runevidence.json.bak",
        LOCAL_LINE,
    ]
    assert path.read_bytes() == new_bytes
    pin = json.loads(new_bytes)["runs"][0]["metadata"]["provenance_pins"][0]
    assert list(pin) == ["name", "sha256", "notes", "artifact_id"]
    assert pin["artifact_id"] == "art-plan"


def test_preview_never_takes_writer_lock_or_writes(tmp_path, capsys, monkeypatch):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def denied(*args, **kwargs):
        raise AssertionError("preview took the writer lock")

    monkeypatch.setattr(cli, "_writer_lock", denied)
    for extra in ([], ["--dry-run"], ["--json"], ["--dry-run", "--json"]):
        assert main(["pin-bind", str(folder), "--plan", str(plan_path), *extra]) == 0
        capsys.readouterr()
        assert path.read_bytes() == old
        assert backups(folder) == []


def test_preview_apply_noop_never_open_network_or_write_artifact(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    artifact = folder / "data" / "plan.json"
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    before_bytes = artifact.read_bytes()
    before_mtime = artifact.stat().st_mtime_ns
    real_match = socket.socket

    def denied_socket(*args, **kwargs):
        raise AssertionError("pin-bind attempted network access")

    monkeypatch.setattr(socket, "socket", denied_socket)
    for extra in ([], ["--dry-run"], ["--apply"]):
        assert main(["pin-bind", str(folder), "--plan", str(plan_path), *extra]) == 0
        capsys.readouterr()
    assert artifact.read_bytes() == before_bytes
    assert artifact.stat().st_mtime_ns == before_mtime
    assert isinstance(real_match, type)
    new_bytes = path.read_bytes()
    assert new_bytes != old
    refreshed = write_plan(tmp_path / "refreshed.json", plan_document(new_bytes))
    assert main(
        ["pin-bind", str(folder), "--plan", str(refreshed), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    assert artifact.read_bytes() == before_bytes
    assert artifact.stat().st_mtime_ns == before_mtime


def test_successful_apply_then_assurance_reports_verified_present_bytes(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert main(["assurance", str(folder), "--json"]) == 0
    before = json.loads(capsys.readouterr().out)
    pin_before = next(p for p in before["provenance_pins"] if p["name"] == "pin-a")
    assert pin_before["status"] == "declared_unverified"
    assert before["summary"]["provenance_pins_verified_present_bytes"] == 0

    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    assert main(["validate", str(folder), "--strict"]) == 0
    capsys.readouterr()
    assert main(["assurance", str(folder), "--json"]) == 0
    after = json.loads(capsys.readouterr().out)
    pin_after = next(p for p in after["provenance_pins"] if p["name"] == "pin-a")
    assert pin_after["status"] == "verified_present_bytes"
    assert pin_after["artifact_id"] == "art-plan"
    assert pin_after["declared_sha256"] == _sha(PLAN_BYTES)
    assert pin_after["recorded_artifact_sha256"] == _sha(PLAN_BYTES)
    assert after["summary"]["provenance_pins_verified_present_bytes"] == 1
    assert after["summary"]["provenance_pins_declared_unverified"] == 1
    assert after["summary"]["provenance_pins_mismatch"] == 0
    assert after["scientific_validity"] == "not_evaluated"


def test_repeat_noop_refreshed_plan_old_plan_and_stale_bound_artifact(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    applied = path.read_bytes()
    assert backups(folder) == [f"{MANIFEST}.bak"]

    # Reusing the applied plan without refreshing refuses before no-op.
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == applied
    assert backups(folder) == [f"{MANIFEST}.bak"]

    refreshed = write_plan(tmp_path / "refreshed.json", plan_document(applied))
    expected_noop_preview = success_document(
        old_manifest=applied,
        new_manifest=None,
        dry_run=True,
        written=False,
        changed=False,
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(refreshed), "--json"]
    ) == 0
    assert capsys.readouterr().out == _json_text(expected_noop_preview)
    noop_preview_lines = [
        'Pin "pin-a" on run "run-a" already names artifact "art-plan" with '
        "matching verified bytes.",
        f'Manifest sha256: "{_sha(applied)}" (unchanged)',
        LOCAL_LINE,
        "Dry run: nothing was written. No backup was made.",
    ]
    assert main(["pin-bind", str(folder), "--plan", str(refreshed)]) == 0
    assert capsys.readouterr().out == "\n".join(noop_preview_lines) + "\n"

    expected_noop_apply = success_document(
        old_manifest=applied,
        new_manifest=None,
        dry_run=False,
        written=False,
        changed=False,
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(refreshed), "--apply", "--json"]
    ) == 0
    assert capsys.readouterr().out == _json_text(expected_noop_apply)
    noop_apply_lines = [
        'Pin "pin-a" on run "run-a" already names artifact "art-plan" with '
        "matching verified bytes.",
        f'Manifest sha256: "{_sha(applied)}" (unchanged)',
        LOCAL_LINE,
        "Nothing was written. No backup was made.",
    ]
    assert main(
        ["pin-bind", str(folder), "--plan", str(refreshed), "--apply"]
    ) == 0
    assert capsys.readouterr().out == "\n".join(noop_apply_lines) + "\n"
    assert path.read_bytes() == applied
    assert backups(folder) == [f"{MANIFEST}.bak"]

    # An already-bound pin whose artifact bytes later become stale refuses
    # ARTIFACT_STALE rather than reporting a clean no-op.
    artifact = folder / "data" / "plan.json"
    artifact.write_bytes(PLAN_BYTES + b"tampered\n")
    assert main(
        ["pin-bind", str(folder), "--plan", str(refreshed), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("ARTIFACT_STALE")
    assert path.read_bytes() == applied
    assert backups(folder) == [f"{MANIFEST}.bak"]


# --------------------------------------------------------------------------- #
# Digest and artifact refusals
# --------------------------------------------------------------------------- #


def test_wrong_declared_digest_refuses_mismatch_no_write_no_backup(tmp_path, capsys):
    document = base_document(declared_sha="2" * 64)
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert_refusal(capsys, folder, plan_path, old, "PIN_DIGEST_MISMATCH")
    assert_refusal(
        capsys, folder, plan_path, old, "PIN_DIGEST_MISMATCH", apply=True
    )
    # The pin remains unbound: assurance reports declared_unverified, not a
    # verified or mismatched binding.
    assert main(["assurance", str(folder), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    pin = next(p for p in data["provenance_pins"] if p["name"] == "pin-a")
    assert pin["status"] == "declared_unverified"
    assert "artifact_id" not in pin or pin["artifact_id"] is None
    assert data["summary"]["provenance_pins_mismatch"] == 0


def test_stale_recorded_artifact_refuses_artifact_stale_no_digest_rewrite(
    tmp_path, capsys
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    artifact = folder / "data" / "plan.json"
    artifact.write_bytes(PLAN_BYTES + b"changed\n")
    assert_refusal(capsys, folder, plan_path, old, "ARTIFACT_STALE")
    assert_refusal(
        capsys, folder, plan_path, old, "ARTIFACT_STALE", apply=True
    )
    doc = json.loads(path.read_bytes())
    assert doc["artifacts"][0]["sha256"] == _sha(PLAN_BYTES)
    assert doc["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] == _sha(
        PLAN_BYTES
    )
    assert "artifact_id" not in doc["runs"][0]["metadata"]["provenance_pins"][0]
    assert main(["validate", str(folder), "--strict"]) == 1
    capsys.readouterr()


def test_size_mismatch_refuses_artifact_stale_without_write(tmp_path, capsys):
    document = base_document()
    document["artifacts"][0]["size_bytes"] = len(PLAN_BYTES) + 5
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("ARTIFACT_STALE")
    assert path.read_bytes() == old
    assert backups(folder) == []


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "path-directory",
        "artifact-directory",
        "volatile",
        "digestless",
        "escaping-path",
        "symlinked-parent",
        "unreadable",
    ],
)
def test_not_verifiable_artifact_matrix_refuses_without_write(
    tmp_path, capsys, monkeypatch, case
):
    if case == "symlinked-parent" and os.name != "posix":
        pytest.skip("parent symlink detection needs POSIX directory-descriptor support")
    folder = tmp_path / f"case-{case}"
    document = base_document()
    artifact_rel = "data/plan.json"
    if case == "artifact-directory":
        document["artifacts"][0]["artifact_type"] = "directory"
        document["artifacts"][0]["digest_format"] = "runevidence-directory-v1"
        document["artifacts"][0].pop("sha256", None)
        document["artifacts"][0].pop("size_bytes", None)
    elif case == "volatile":
        document["artifacts"][0]["volatile"] = True
    elif case == "digestless":
        document["artifacts"][0].pop("sha256", None)
    elif case == "escaping-path":
        document["artifacts"][0]["path"] = "../outside.json"
    elif case == "symlinked-parent":
        target = folder / "real"
        target.mkdir(parents=True)
        (target / "plan.json").write_bytes(PLAN_BYTES)
        document["artifacts"][0]["path"] = "link/plan.json"
    path, old = write_manifest(folder, document)
    artifact = folder / artifact_rel
    if case in ("missing",):
        pass
    elif case == "path-directory":
        artifact.mkdir(parents=True, exist_ok=True)
    elif case == "symlinked-parent":
        (folder / "link").symlink_to(folder / "real", target_is_directory=True)
    elif case == "escaping-path":
        (tmp_path / "outside.json").write_bytes(PLAN_BYTES)
    elif case in ("unreadable",):
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(PLAN_BYTES)
    else:
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(PLAN_BYTES)
    if case != "artifact-directory":
        (folder / "data" / "other.json").unlink(missing_ok=True)
        (folder / "data" / "other.json").parent.mkdir(parents=True, exist_ok=True)
        (folder / "data" / "other.json").write_bytes(OTHER_BYTES)
    if case == "unreadable":
        if os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0):
            pytest.skip("file permission unreadability needs a non-root POSIX user")
        artifact.chmod(0)
    try:
        plan_path = write_plan(tmp_path / f"plan-{case}.json", plan_document(old))
        assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 2
        assert capsys.readouterr().out == _refusal_text("ARTIFACT_NOT_VERIFIABLE")
        assert main(
            ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
        ) == 2
        assert capsys.readouterr().out == _refusal_text("ARTIFACT_NOT_VERIFIABLE")
        assert path.read_bytes() == old
        assert backups(folder) == []
    finally:
        if case == "unreadable":
            artifact.chmod(0o600)


def test_over_cap_state_is_not_verifiable_without_second_hasher(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    from runevidence.checks.files import TargetCheck

    monkeypatch.setattr(
        pin_bind,
        "check_artifact",
        lambda *args, **kwargs: TargetCheck("art-plan", "over-cap"),
    )
    assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("ARTIFACT_NOT_VERIFIABLE")
    assert path.read_bytes() == old


def test_tensorboard_and_csv_cap_error_findings_map_to_not_verifiable(
    tmp_path, capsys, monkeypatch
):
    folder = tmp_path / "tb"
    document = base_document(schema_version="0.5")
    document["results"][0]["locator"] = {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0}
    document["artifacts"][0]["path"] = "events.tfevents.1"
    path, old = write_manifest(folder, document)
    artifact = folder / "events.tfevents.1"
    artifact.write_bytes(PLAN_BYTES)
    plan_path = write_plan(tmp_path / "tb-plan.json", plan_document(old))
    monkeypatch.setattr(
        pin_bind, "_tensorboard_cap", lambda manifest: (True, frozenset({"art-plan"}))
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("ARTIFACT_NOT_VERIFIABLE")
    assert path.read_bytes() == old
    assert backups(folder) == []

    folder2 = tmp_path / "csv"
    csv_doc = base_document(schema_version="0.5")
    csv_bytes = b"metric\n0.5\n"
    csv_doc["artifacts"][0]["path"] = "data/metrics.csv"
    csv_doc["artifacts"][0]["sha256"] = _sha(csv_bytes)
    csv_doc["artifacts"][0]["size_bytes"] = len(csv_bytes)
    csv_doc["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] = _sha(csv_bytes)
    csv_doc["results"][0]["locator"] = {
        "kind": "csv-cell", "row": 1, "column": 1, "header": "metric",
    }
    path2, old2 = write_manifest(folder2, csv_doc)
    (folder2 / "data").mkdir(parents=True, exist_ok=True)
    (folder2 / "data" / "metrics.csv").write_bytes(csv_bytes)
    (folder2 / "data" / "other.json").write_bytes(OTHER_BYTES)
    plan2 = write_plan(tmp_path / "csv-plan.json", plan_document(old2))
    monkeypatch.setattr(
        pin_bind, "_csv_cell_cap", lambda manifest: (True, frozenset({"art-plan"}))
    )
    assert main(["pin-bind", str(folder2), "--plan", str(plan2), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("ARTIFACT_NOT_VERIFIABLE")
    assert path2.read_bytes() == old2


def test_target_artifact_tensorboard_raised_flag_derived_per_existing_rules(
    tmp_path, capsys, monkeypatch
):
    folder = tmp_path / "eligible"
    document = base_document(schema_version="0.5")
    document["results"][0]["locator"] = {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0}
    document["artifacts"][0]["path"] = "events.tfevents.1"
    path, old = write_manifest(folder, document)
    (folder / "events.tfevents.1").write_bytes(PLAN_BYTES)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    seen: list[bool] = []
    real_check = pin_bind.check_artifact

    def spy(*args, **kwargs):
        seen.append(kwargs.get("tensorboard_raised"))
        return real_check(*args, **kwargs)

    monkeypatch.setattr(pin_bind, "check_artifact", spy)
    assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 0
    capsys.readouterr()
    assert seen == [True]
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_artifact_bytes_read_once_and_no_whole_manifest_check(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    import runevidence.checks.files as files_module

    real_read = files_module._read_snapshot_parts
    reads: list[tuple] = []

    def spy(*args, **kwargs):
        reads.append((args, kwargs))
        return real_read(*args, **kwargs)

    monkeypatch.setattr(files_module, "_read_snapshot_parts", spy)

    def denied(*args, **kwargs):
        raise AssertionError("whole-manifest checks must not run")

    monkeypatch.setattr(files_module, "check_files", denied)
    import runevidence.checks as checks_module
    monkeypatch.setattr(checks_module, "run_checks", denied)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    capsys.readouterr()
    assert len(reads) == 1
    assert path.read_bytes() == expected_applied(old)


def test_unrelated_manifest_findings_do_not_block_target_binding(
    tmp_path, capsys
):
    document = base_document()
    document["artifacts"][1]["sha256"] = "4" * 64
    folder, path, old = make_exp(tmp_path, document=document)
    (folder / "data" / "other.json").write_bytes(b"changed other file\n")
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["written"] is True
    assert data["run_id"] == "run-a"
    assert path.read_bytes() == expected_applied(old)
    # The unrelated broken artifact remains a validate finding, unchanged.
    assert main(["validate", str(folder), "--strict"]) == 1
    capsys.readouterr()


def test_uppercase_digests_are_accepted_normalized_and_raw_bytes_preserved(
    tmp_path, capsys
):
    document = base_document()
    document["artifacts"][0]["sha256"] = document["artifacts"][0]["sha256"].upper()
    document["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] = (
        document["runs"][0]["metadata"]["provenance_pins"][0]["sha256"].upper()
    )
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old, expected=_sha(old).upper()),
    )
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    digest = _sha(PLAN_BYTES)
    assert data["declared_sha256"] == digest
    assert data["recorded_artifact_sha256"] == digest
    assert data["verified_artifact_sha256"] == digest
    assert data["expected_manifest_sha256"] == _sha(old)
    rewritten = json.loads(path.read_bytes())
    assert rewritten["artifacts"][0]["sha256"] == digest.upper()
    assert rewritten["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] == (
        digest.upper()
    )
    expected = json.loads(old)
    expected["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = "art-plan"
    assert path.read_bytes() == dump_raw(expected).encode("utf-8")


# --------------------------------------------------------------------------- #
# Selection and shape refusals
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("case", ["missing-metadata", "missing-pins", "missing-pin-name"])
def test_pin_not_found_cases(tmp_path, capsys, case):
    document = base_document()
    metadata = document["runs"][0]["metadata"]
    if case == "missing-metadata":
        del document["runs"][0]["metadata"]
    elif case == "missing-pins":
        del metadata["provenance_pins"]
    else:
        metadata["provenance_pins"] = [{"name": "other", "sha256": "1" * 64}]
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("PIN_NOT_FOUND")
    assert path.read_bytes() == old
    assert backups(folder) == []


@pytest.mark.parametrize(
    "case",
    [
        "missing-run",
        "ambiguous-run",
        "missing-artifact",
        "ambiguous-artifact",
        "ambiguous-pin",
        "invalid-pin-list",
        "invalid-pin-sha-missing",
        "invalid-pin-sha-short",
        "invalid-pin-sha-nonhex",
        "invalid-pin-existing-int",
        "already-bound-other",
        "already-bound-dangling",
        "already-bound-blank",
    ],
)
def test_selection_and_pin_shape_refusals_exact(tmp_path, capsys, case):
    document = base_document()
    plan_kwargs = {}
    expected_code = None
    if case == "missing-run":
        plan_kwargs["run_id"] = "CANARY_MISSING_RUN"
        expected_code = "RUN_NOT_FOUND"
    elif case == "ambiguous-run":
        document["runs"].append({"id": "run-a", "name": "duplicate"})
        expected_code = "AMBIGUOUS_RUN"
    elif case == "missing-artifact":
        plan_kwargs["artifact_id"] = "CANARY_MISSING_ARTIFACT"
        expected_code = "ARTIFACT_NOT_FOUND"
    elif case == "ambiguous-artifact":
        document["artifacts"].append(
            {"id": "art-plan", "path": "data/other.json", "sha256": "3" * 64, "size_bytes": 1}
        )
        expected_code = "AMBIGUOUS_ARTIFACT"
    elif case == "ambiguous-pin":
        document["runs"][0]["metadata"]["provenance_pins"].append(
            {"name": "pin-a", "sha256": _sha(PLAN_BYTES)}
        )
        expected_code = "AMBIGUOUS_PIN"
    elif case == "invalid-pin-list":
        document["runs"][0]["metadata"]["provenance_pins"] = {"name": "pin-a"}
        expected_code = "INVALID_PIN"
    elif case == "invalid-pin-sha-missing":
        del document["runs"][0]["metadata"]["provenance_pins"][0]["sha256"]
        expected_code = "INVALID_PIN"
    elif case == "invalid-pin-sha-short":
        document["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] = "a" * 63
        expected_code = "INVALID_PIN"
    elif case == "invalid-pin-sha-nonhex":
        document["runs"][0]["metadata"]["provenance_pins"][0]["sha256"] = "g" * 64
        expected_code = "INVALID_PIN"
    elif case == "invalid-pin-existing-int":
        document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = 7
        expected_code = "INVALID_PIN"
    elif case == "already-bound-other":
        document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = "art-other"
        expected_code = "ALREADY_BOUND"
    elif case == "already-bound-dangling":
        document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = (
            "CANARY_DANGLING_ARTIFACT"
        )
        expected_code = "ALREADY_BOUND"
    elif case == "already-bound-blank":
        document["runs"][0]["metadata"]["provenance_pins"][0]["artifact_id"] = ""
        expected_code = "ALREADY_BOUND"
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(
        tmp_path / "plan.json", plan_document(old, **plan_kwargs)
    )
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text(expected_code)
        assert "CANARY" not in out
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_invalid_edit_refuses_candidate_validation_without_write(tmp_path, capsys):
    document = base_document()
    document["evidence"].append(
        {
            "id": "claim-b",
            "claim": "Another claim.",
            "supports": ["claim-a"],
            "contradicts": [],
        }
    )
    folder, path, old = make_exp(tmp_path, document=document)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    assert_refusal(capsys, folder, plan_path, old, "INVALID_EDIT")
    assert_refusal(
        capsys, folder, plan_path, old, "INVALID_EDIT", apply=True
    )


def test_candidate_serialization_failure_is_invalid_edit(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_dump(raw):
        raise TypeError("CANARY_DUMP_SECRET")

    monkeypatch.setattr(cli, "dump_raw", fail_dump)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_EDIT")
    assert "CANARY" not in out
    assert path.read_bytes() == old
    assert backups(folder) == []


# --------------------------------------------------------------------------- #
# Stale manifest and pre-backup recheck
# --------------------------------------------------------------------------- #


def test_stale_manifest_wrong_digest_and_intervening_edit(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    wrong = write_plan(
        tmp_path / "wrong.json", plan_document(old, expected="0" * 64)
    )
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(wrong), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        assert capsys.readouterr().out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == old
    assert backups(folder) == []

    ready = write_plan(tmp_path / "ready.json", plan_document(old))
    edit_file = tmp_path / "edit.json"
    edit_file.write_text(
        json.dumps({"id": "claim-a", "claim": "Intervening edit."}),
        encoding="utf-8",
    )
    assert main(["evidence", "edit", str(folder), "--file", str(edit_file)]) == 0
    capsys.readouterr()
    intervening = path.read_bytes()
    assert intervening != old
    assert main(
        ["pin-bind", str(folder), "--plan", str(ready), "--apply", "--json"]
    ) == 2
    assert capsys.readouterr().out == _refusal_text("STALE_MANIFEST")
    assert path.read_bytes() == intervening
    assert backups(folder) == []


@pytest.mark.parametrize(
    ("failure", "as_json"),
    [("mismatch", True), ("mismatch", False), ("read_error", True), ("read_error", False)],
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
                    return old + b" "
                raise OSError(errno.EIO, "CANARY_PREBACKUP_READ_SECRET")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", intercept)
    argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--apply"]
    if as_json:
        argv.append("--json")
    assert main(argv) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("STALE_MANIFEST", as_json=as_json)
    assert "CANARY" not in out
    assert str(folder) not in out
    assert calls["count"] == 2
    assert path.read_bytes() == old
    assert backups(folder) == []


# --------------------------------------------------------------------------- #
# Backup generation and failure injection
# --------------------------------------------------------------------------- #


def test_backup_reuse_and_alias_refusal_report_honestly(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path, name="reuse")
    existing = folder / f"{MANIFEST}.bak"
    existing.write_bytes(old)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    new_bytes = expected_applied(old)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["backup"] == f"{MANIFEST}.bak"
    assert data["backup_created"] is False
    assert path.read_bytes() == new_bytes
    assert existing.read_bytes() == old
    assert backups(folder) == [f"{MANIFEST}.bak"]

    folder2, path2, old2 = make_exp(tmp_path, name="alias")
    hardlink = folder2 / f"{MANIFEST}.bak"
    try:
        os.link(path2, hardlink)
    except OSError as exc:
        pytest.skip(f"hard links unavailable: {exc}")
    plan2 = write_plan(tmp_path / "plan2.json", plan_document(old2))
    assert main(
        ["pin-bind", str(folder2), "--plan", str(plan2), "--apply", "--json"]
    ) == 0
    data2 = json.loads(capsys.readouterr().out)
    assert data2["backup"] == f"{MANIFEST}.bak.2"
    assert data2["backup_created"] is True
    assert hardlink.read_bytes() == old2
    assert (folder2 / f"{MANIFEST}.bak.2").read_bytes() == old2

    if os.name == "posix":
        folder3, path3, old3 = make_exp(tmp_path, name="symlink")
        symlink = folder3 / f"{MANIFEST}.bak"
        symlink.symlink_to(MANIFEST)
        plan3 = write_plan(tmp_path / "plan3.json", plan_document(old3))
        assert main(
            ["pin-bind", str(folder3), "--plan", str(plan3), "--apply", "--json"]
        ) == 0
        data3 = json.loads(capsys.readouterr().out)
        assert data3["backup"] == f"{MANIFEST}.bak.2"
        assert data3["backup_created"] is True
        assert symlink.is_symlink()
        assert (folder3 / f"{MANIFEST}.bak.2").read_bytes() == old3


def test_backup_failure_refuses_without_replacing_manifest(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    earlier = folder / f"{MANIFEST}.bak"
    earlier.write_bytes(b"earlier backup bytes\n")
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_backup(out, data):
        raise OSError(errno.EACCES, "CANARY_BACKUP_SECRET")

    monkeypatch.setattr(cli, "_write_backup_generation", fail_backup)
    for as_json in (True, False):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--apply"]
        if as_json:
            argv.append("--json")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("BACKUP_FAILED", as_json=as_json)
        assert "CANARY" not in out
        assert str(folder) not in out
    assert path.read_bytes() == old
    assert earlier.read_bytes() == b"earlier backup bytes\n"
    assert backups(folder) == [f"{MANIFEST}.bak"]


def test_save_raw_stale_and_generic_errors_map_to_save_failed_with_backup_only(
    tmp_path, capsys, monkeypatch
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    intervening = dump_raw(base_document(path="changed.json")).encode("utf-8")
    real_save_raw = cli.save_raw

    def racing_save(raw, target, *, expected_bytes):
        target.write_bytes(intervening)
        return real_save_raw(raw, target, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", racing_save)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak", as_json=True
    )
    assert str(folder) not in out
    assert "Manifest changed since it was loaded" not in out
    assert list(json.loads(out)) == REFUSAL_JSON_KEYS + ["backup"]
    assert path.read_bytes() == intervening
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert not any(".tmp" in p.name for p in folder.iterdir())

    folder2, path2, old2 = make_exp(tmp_path, name="generic-save")
    plan2 = write_plan(tmp_path / "plan2.json", plan_document(old2))

    def fail_save(raw, target, *, expected_bytes):
        raise OSError(errno.EIO, "CANARY_SAVE_SECRET")

    monkeypatch.setattr(cli, "save_raw", fail_save)
    assert main(
        ["pin-bind", str(folder2), "--plan", str(plan2), "--apply", "--json"]
    ) == 2
    out2 = capsys.readouterr().out
    assert out2 == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak", as_json=True
    )
    assert "CANARY" not in out2
    assert path2.read_bytes() == old2
    assert (folder2 / f"{MANIFEST}.bak").read_bytes() == old2


def test_replace_failure_maps_to_save_failed_and_cleans_temp(
    tmp_path, capsys, monkeypatch
):
    from runevidence import manifest as manifest_module

    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))

    def fail_replace(source, destination, *args, **kwargs):
        raise OSError(errno.EIO, "CANARY_REPLACE_SECRET")

    monkeypatch.setattr(manifest_module.os, "replace", fail_replace)
    assert main(
        ["pin-bind", str(folder), "--plan", str(plan_path), "--apply", "--json"]
    ) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text(
        "SAVE_FAILED", backup=f"{MANIFEST}.bak", as_json=True
    )
    assert "CANARY" not in out
    assert path.read_bytes() == old
    assert (folder / f"{MANIFEST}.bak").read_bytes() == old
    assert not any(".tmp" in p.name for p in folder.iterdir())


# --------------------------------------------------------------------------- #
# Plan validation, caps, symlink and redaction
# --------------------------------------------------------------------------- #


def test_plan_is_parsed_before_manifest_read_and_lock(tmp_path, capsys, monkeypatch):
    folder, path, old = make_exp(tmp_path)
    bad = write_plan_bytes(tmp_path / "bad.json", b"{not json CANARY_PLAN_SECRET")

    def denied(*args, **kwargs):
        raise AssertionError("invalid plan reached manifest or lock")

    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)
    for extra in ([], ["--apply"], ["--json"], ["--apply", "--json"]):
        assert main(["pin-bind", str(folder), "--plan", str(bad), *extra]) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text(
            "INVALID_PLAN", as_json="--json" in extra
        )
        assert "CANARY" not in out
        assert str(folder) not in out
        assert str(bad) not in out
    assert path.read_bytes() == old
    assert backups(folder) == []


def _invalid_plan_payload(case: str, old: bytes, plan_path: Path) -> None:
    secret = "CANARY_PLAN_SECRET_9f3a"
    good = plan_document(old)
    if case == "malformed":
        write_plan_bytes(plan_path, b"{not valid json " + secret.encode())
        return
    if case == "duplicate-key":
        digest = _sha(old)
        raw = (
            '{"format":"' + PLAN_FORMAT + '","run_id":"run-a",'
            '"run_id":"run-b","pin_name":"pin-a","artifact_id":"art-plan",'
            '"expected_manifest_sha256":"' + digest + '"}'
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
            '{"format":"' + PLAN_FORMAT + '","run_id":"run-a",'
            '"pin_name":NaN,"artifact_id":"art-plan",'
            '"expected_manifest_sha256":"' + _sha(old) + '"}'
        ).encode("utf-8")
        write_plan_bytes(plan_path, raw)
        return
    if case == "missing-key":
        good.pop("pin_name")
    elif case == "extra-key":
        good["extra"] = secret
    elif case == "wrong-format":
        good["format"] = "other-format"
    elif case == "run-id-int":
        good["run_id"] = 3
    elif case == "run-id-empty":
        good["run_id"] = ""
    elif case == "run-id-whitespace":
        good["run_id"] = " \t\n "
    elif case == "pin-name-null":
        good["pin_name"] = None
    elif case == "pin-name-whitespace":
        good["pin_name"] = " \n\t "
    elif case == "artifact-id-int":
        good["artifact_id"] = []
    elif case == "artifact-id-blank":
        good["artifact_id"] = " "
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
        "run-id-int",
        "run-id-empty",
        "run-id-whitespace",
        "pin-name-null",
        "pin-name-whitespace",
        "artifact-id-int",
        "artifact-id-blank",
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
    before = snapshot(folder)
    plan_path = tmp_path / "CANARY_PLAN_PATH_7b2c.json"
    _invalid_plan_payload(case, old, plan_path)

    def denied(*args, **kwargs):
        raise AssertionError("invalid plan read manifest or took lock")

    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)
    for as_json in (True, False):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path)]
        if as_json:
            argv.append("--json")
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == _refusal_text("INVALID_PLAN", as_json=as_json)
        for canary in (
            "CANARY_MANIFEST_PATH_4d1e",
            "CANARY_PLAN_PATH_7b2c",
            "CANARY_PLAN_SECRET_9f3a",
        ):
            assert canary not in captured.out
        assert "Traceback" not in captured.out
    assert path.read_bytes() == old
    assert snapshot(folder) == before
    assert backups(folder) == []


@pytest.mark.parametrize("case", ["missing", "directory"])
def test_missing_or_directory_plan_is_invalid_plan(tmp_path, capsys, case):
    folder, path, old = make_exp(tmp_path)
    target = tmp_path / ("plan.json" if case == "missing" else "plan-dir")
    if case == "directory":
        target.mkdir()
    assert main(["pin-bind", str(folder), "--plan", str(target), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_plan_65536_byte_boundary_accepts_and_65537_refuses(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    base = plan_document(old, run_id="CANARY_MISSING_RUN")
    encoded = json.dumps(base, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    padding = 65_536 - len(encoded)
    assert padding > 0
    base["run_id"] = "R" * (len(base["run_id"]) + padding)
    at_limit = json.dumps(base, ensure_ascii=True, separators=(",", ":")).encode(
        "utf-8"
    )
    assert len(at_limit) == 65_536
    plan_ok = write_plan_bytes(tmp_path / "at-limit.json", at_limit)
    assert main(["pin-bind", str(folder), "--plan", str(plan_ok), "--json"]) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("RUN_NOT_FOUND")
    assert "R" * 20 not in out
    assert path.read_bytes() == old
    assert backups(folder) == []

    over = at_limit + b" "
    assert len(over) == 65_537
    plan_over = write_plan_bytes(tmp_path / "over-limit.json", over)
    assert main(["pin-bind", str(folder), "--plan", str(plan_over), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")
    assert path.read_bytes() == old
    assert backups(folder) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink and FIFO behavior")
def test_plan_symlink_rules_and_fifo_refusal_without_blocking(tmp_path, capsys):
    folder, path, old = make_exp(tmp_path)
    good_plan = write_plan(tmp_path / "plan.json", plan_document(old))
    link = tmp_path / "plan-link.json"
    link.symlink_to(good_plan)
    assert main(["pin-bind", str(folder), "--plan", str(link), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert path.read_bytes() == old

    directory_target = tmp_path / "plan-dir"
    directory_target.mkdir()
    dir_link = tmp_path / "plan-dir-link.json"
    dir_link.symlink_to(directory_target)
    assert main(["pin-bind", str(folder), "--plan", str(dir_link), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")

    dangling = tmp_path / "plan-dangling.json"
    dangling.symlink_to(tmp_path / "missing-target.json")
    assert main(["pin-bind", str(folder), "--plan", str(dangling), "--json"]) == 2
    assert capsys.readouterr().out == _refusal_text("INVALID_PLAN")

    loop_a = tmp_path / "loop-a.json"
    loop_b = tmp_path / "loop-b.json"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    assert main(["pin-bind", str(folder), "--plan", str(loop_a), "--json"]) == 2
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
                "pin-bind",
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
    before = snapshot(folder)

    def denied(*args, **kwargs):
        raise AssertionError("invalid plan reached manifest or lock")

    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)

    real_open = os.open

    def bad_open(*args, **kwargs):
        raise OSError(errno.EIO, "CANARY_OPEN_ERROR")

    monkeypatch.setattr(pin_bind.os, "open", bad_open)
    assert main(["pin-bind", str(folder), "--plan", str(good_plan), "--json"]) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_OPEN_ERROR" not in out
    monkeypatch.setattr(pin_bind.os, "open", real_open)

    def bad_fstat(fd):
        raise OSError(errno.EIO, "CANARY_FSTAT_ERROR")

    monkeypatch.setattr(pin_bind.os, "fstat", bad_fstat)
    assert main(["pin-bind", str(folder), "--plan", str(good_plan), "--json"]) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_FSTAT_ERROR" not in out
    monkeypatch.undo()
    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)

    real_read = os.read

    def bad_read(fd, size):
        raise OSError(errno.EIO, "CANARY_READ_ERROR")

    monkeypatch.setattr(pin_bind.os, "read", bad_read)
    assert main(["pin-bind", str(folder), "--plan", str(good_plan), "--json"]) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("INVALID_PLAN")
    assert "CANARY_READ_ERROR" not in out
    assert path.read_bytes() == old
    assert snapshot(folder) == before


@pytest.mark.parametrize(
    "case",
    ["missing", "invalid-utf8", "invalid-json", "duplicate-key", "non-finite", "schema-invalid"],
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
        path.write_bytes(b'{"project":{"id":"p","name":NaN},"schema_version":"0.1"}')
    elif case == "schema-invalid":
        path.write_bytes(b'{"project":{"name":"Missing id"},"schema_version":"0.1"}')
    old = path.read_bytes() if path.exists() else None
    plan_path = write_plan(
        tmp_path / "plan.json",
        plan_document(old or b"", run_id="CANARY_RUN", artifact_id="CANARY_ART"),
    )
    for apply in (False, True):
        argv = ["pin-bind", str(folder), "--plan", str(plan_path), "--json"]
        if apply:
            argv.append("--apply")
        assert main(argv) == 2
        out = capsys.readouterr().out
        assert out == _refusal_text("MANIFEST_INVALID")
        assert "CANARY" not in out
        assert str(folder) not in out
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
    assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 2
    out = capsys.readouterr().out
    assert out == _refusal_text("MANIFEST_INVALID")
    assert "CANARY_MANIFEST_READ_SECRET" not in out
    assert str(folder) not in out
    assert backups(folder) == []


@pytest.mark.parametrize(
    "argv",
    [
        ["pin-bind", "FOLDER", "--plan", "PLAN", "--apply", "--dry-run"],
        ["pin-bind", "FOLDER", "--apply", "--dry-run"],
        ["pin-bind", "FOLDER", "--plan"],
        ["pin-bind", "FOLDER", "--plan", "PLAN", "--strict"],
    ],
)
def test_apply_and_dry_run_are_mutually_exclusive_grammar_refusals(
    tmp_path, capsys, monkeypatch, argv
):
    folder, path, old = make_exp(tmp_path)
    plan_path = write_plan(tmp_path / "plan.json", plan_document(old))
    resolved = [
        str(folder) if item == "FOLDER" else str(plan_path) if item == "PLAN"
        else str(tmp_path / "plan2.json") if item == "PLAN2" else item
        for item in argv
    ]

    def denied(*args, **kwargs):
        raise AssertionError("usage refusal read plan or manifest")

    monkeypatch.setattr(cli.pin_bind, "read_plan", denied)
    monkeypatch.setattr(cli, "load_manifest", denied)
    monkeypatch.setattr(cli, "_writer_lock", denied)
    assert main(resolved) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err != ""
    assert path.read_bytes() == old
    assert backups(folder) == []


def test_non_ascii_and_control_pin_name_is_ascii_escaped_and_line_safe(
    tmp_path, capsys
):
    document = base_document()
    pin_name = 'pin-\u2603\nCANARY_FORGED_LINE "x"'
    document["runs"][0]["metadata"]["provenance_pins"][0]["name"] = pin_name
    folder, path, old = make_case = make_exp(tmp_path, document=document)
    plan_path = write_plan(
        tmp_path / "plan.json", plan_document(old, pin_name=pin_name)
    )
    assert main(["pin-bind", str(folder), "--plan", str(plan_path), "--json"]) == 0
    out = capsys.readouterr().out
    assert out.encode("ascii")
    assert b"\r" not in out.encode("ascii")
    data = json.loads(out)
    assert data["pin_name"] == pin_name
    assert main(["pin-bind", str(folder), "--plan", str(plan_path)]) == 0
    text = capsys.readouterr().out
    assert text.encode("ascii")
    lines = text.splitlines()
    assert len(lines) == 6
    assert lines[0].startswith('Pin "pin-\\u2603\\nCANARY_FORGED_LINE')
    assert not any(line == "CANARY_FORGED_LINE" for line in lines)
    assert path.read_bytes() == old


def test_legacy_runevidence_and_flagmark_experiment_parity(tmp_path, capsys):
    from runevidence import flagmark_cli

    folder_a, path_a, old_a = make_exp(tmp_path, name="legacy")
    folder_b, path_b, old_b = make_exp(tmp_path, name="flagmark")
    assert old_a == old_b
    plan_a = write_plan(tmp_path / "plan-a.json", plan_document(old_a))
    plan_b = write_plan(tmp_path / "plan-b.json", plan_document(old_b))

    assert main(["pin-bind", str(folder_a), "--plan", str(plan_a)]) == 0
    legacy_preview = capsys.readouterr().out
    assert flagmark_cli.main(
        ["experiment", "pin-bind", str(folder_b), "--plan", str(plan_b)]
    ) == 0
    assert capsys.readouterr().out == legacy_preview

    assert main(
        ["pin-bind", str(folder_a), "--plan", str(plan_a), "--apply", "--json"]
    ) == 0
    legacy_apply = capsys.readouterr().out
    assert flagmark_cli.main(
        [
            "experiment",
            "pin-bind",
            str(folder_b),
            "--plan",
            str(plan_b),
            "--apply",
            "--json",
        ]
    ) == 0
    assert capsys.readouterr().out == legacy_apply
    assert path_a.read_bytes() == path_b.read_bytes()

    old_plan_a = write_plan(
        tmp_path / "old-a.json", plan_document(old_a, expected="0" * 64)
    )
    assert main(["pin-bind", str(folder_a), "--plan", str(old_plan_a), "--json"]) == 2
    legacy_refusal = capsys.readouterr().out
    old_plan_b = write_plan(
        tmp_path / "old-b.json", plan_document(old_b, expected="0" * 64)
    )
    assert flagmark_cli.main(
        ["experiment", "pin-bind", str(folder_b), "--plan", str(old_plan_b), "--json"]
    ) == 2
    assert capsys.readouterr().out == legacy_refusal
