"""Plan parsing and fixed output envelopes for opt-in provenance-pin binding.

``pin-bind`` attaches one existing recorded artifact to one declared
``metadata.provenance_pins`` entry after the artifact's present bytes have been
checked against both the recorded and declared digests. This module owns the
bounded plan reader, the fixed success/refusal documents and text formats, and
the target-artifact-only verification that reuses the existing protected
snapshot and check path. The CLI owns the writer lock, stale-base checks,
backup generation and atomic replacement seams.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .checks import (
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
    _csv_cell_cap,
    _tensorboard_cap,
    _tensorboard_snapshot_ids,
)
from .checks.files import (
    FileCheckResult,
    REFRESHABLE_LOCATOR_TYPES,
    _TreeIndex,
    check_artifact,
)
from .checks.results import check_targeted_results
from .findings import Code, Finding, Severity
from .manifest import LoadedManifest

RESULT_FORMAT = "runevidence-provenance-pin-bind-v1"
PLAN_FORMAT = "runevidence-provenance-pin-binding-plan-v1"
MAX_PLAN_BYTES = 65_536
_PLAN_KEYS = frozenset(
    ("format", "run_id", "pin_name", "artifact_id", "expected_manifest_sha256")
)
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_READ_CHUNK = 8_192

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

_LOCAL_VERIFICATION = (
    "Local verification: artifact bytes matched the declared pin digest. "
    "Scientific validity: not evaluated."
)
_TENSORBOARD_SCHEMAS = (
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
)


class PlanError(ValueError):
    """The binding plan is refused with the fixed INVALID_PLAN code."""


@dataclass(frozen=True)
class PinBindingPlan:
    run_id: str
    pin_name: str
    artifact_id: str
    expected_manifest_sha256: str


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON number {token!r}")


def normalize_digest(value: object) -> str | None:
    """Return one lowercase 64-hex digest, or ``None`` when malformed."""
    if not isinstance(value, str) or _HEX64.fullmatch(value) is None:
        return None
    return value.lower()


def _non_blank_text(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def read_plan(path: Path) -> PinBindingPlan:
    """Read and validate one bounded UTF-8 provenance-pin binding plan.

    The path is opened non-blocking with close-on-exec where available. ``fstat``
    on the opened descriptor requires a regular file, so a symlink to a regular
    file is accepted while a directory, FIFO, device, dangling link or loop is
    refused without blocking. Bytes are read in bounded chunks and any open,
    fstat, read, decode or parse failure raises ``PlanError``.
    """
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOCTTY", 0)
    )
    try:
        fd = os.open(os.fspath(path), flags)
    except (OSError, TypeError, ValueError):
        raise PlanError() from None
    try:
        try:
            info = os.fstat(fd)
        except OSError:
            raise PlanError() from None
        if not stat.S_ISREG(info.st_mode):
            raise PlanError()
        if info.st_size > MAX_PLAN_BYTES:
            raise PlanError()
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_PLAN_BYTES:
            want = min(_READ_CHUNK, MAX_PLAN_BYTES + 1 - total)
            try:
                chunk = os.read(fd, want)
            except OSError:
                raise PlanError() from None
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > MAX_PLAN_BYTES:
            raise PlanError()
        data = b"".join(chunks)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanError() from None
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise PlanError() from None
    if not isinstance(parsed, dict) or set(parsed) != _PLAN_KEYS:
        raise PlanError()
    if parsed["format"] != PLAN_FORMAT:
        raise PlanError()
    run_id = _non_blank_text(parsed["run_id"])
    pin_name = _non_blank_text(parsed["pin_name"])
    artifact_id = _non_blank_text(parsed["artifact_id"])
    digest = normalize_digest(parsed["expected_manifest_sha256"])
    if run_id is None or pin_name is None or artifact_id is None or digest is None:
        raise PlanError()
    return PinBindingPlan(
        run_id=run_id,
        pin_name=pin_name,
        artifact_id=artifact_id,
        expected_manifest_sha256=digest,
    )


def _error_artifact_findings(
    artifact_id: str,
    findings: list[Finding],
) -> list[Finding]:
    return [
        finding
        for finding in findings
        if finding.subject == artifact_id
        and finding.severity is Severity.error
    ]


def _is_refreshable_artifact(loaded: LoadedManifest, artifact_id: str) -> bool:
    manifest = loaded.manifest
    if manifest.schema_version not in _TENSORBOARD_SCHEMAS:
        return False
    results = [r for r in manifest.results if r.artifact_id == artifact_id]
    return bool(results) and all(
        isinstance(result.locator, REFRESHABLE_LOCATOR_TYPES)
        for result in results
    )


def verify_target_artifact(
    loaded: LoadedManifest,
    artifact,
) -> tuple[Optional[str], Optional[str]]:
    """Verify one recorded artifact's present bytes through the existing check.

    Returns ``(refusal_code, verified_sha256)``. The success case is
    ``(None, digest)`` only when the artifact is a present, readable,
    non-volatile regular file with a recorded 64-hex digest, its bytes match the
    recorded digest and recorded size, its applicable cap is respected, and no
    error finding from the artifact check or its targeted result checks names
    the artifact. Hash or size mismatch findings are ``ARTIFACT_STALE``; any
    other error finding naming the artifact is ``ARTIFACT_NOT_VERIFIABLE``.
    """
    recorded = artifact.sha256
    if artifact.artifact_type == "directory":
        return "ARTIFACT_NOT_VERIFIABLE", None
    if artifact.volatile:
        return "ARTIFACT_NOT_VERIFIABLE", None
    if not isinstance(recorded, str) or _HEX64.fullmatch(recorded) is None:
        return "ARTIFACT_NOT_VERIFIABLE", None
    recorded_lower = recorded.lower()
    # Normalise the recorded digest for comparison without touching raw JSON.
    check_artifact_model = (
        artifact
        if artifact.sha256 == recorded_lower
        else artifact.model_copy(update={"sha256": recorded_lower})
    )
    manifest = loaded.manifest
    out = FileCheckResult()
    index = _TreeIndex(loaded.root)
    targeted = [
        result
        for result in manifest.results
        if result.artifact_id == artifact.id and result.locator is not None
    ]
    structured = any(type(result.locator) is not str for result in targeted)
    rescan_readdable = any(
        isinstance(result.locator, REFRESHABLE_LOCATOR_TYPES)
        for result in manifest.results
        if result.artifact_id == artifact.id
    )
    state = check_artifact(
        check_artifact_model,
        loaded.root,
        index,
        out,
        targeted=True,
        tensorboard_raised=artifact.id in _tensorboard_snapshot_ids(manifest),
        structured=structured,
        refreshable=_is_refreshable_artifact(loaded, artifact.id),
        rescan_readdable=rescan_readdable,
    )
    if state.state != "ok" or state.snapshot is None or state.snapshot.over_cap:
        return "ARTIFACT_NOT_VERIFIABLE", None
    csv_cell_capped, csv_cell_eligible = _csv_cell_cap(manifest)
    tensorboard_capped, tensorboard_eligible = _tensorboard_cap(manifest)
    target_findings, _, _ = check_targeted_results(
        manifest,
        check_artifact_model,
        state,
        csv_cell_capped=csv_cell_capped,
        csv_cell_eligible=artifact.id in csv_cell_eligible,
        tensorboard_capped=tensorboard_capped,
        tensorboard_eligible=artifact.id in tensorboard_eligible,
    )
    errors = _error_artifact_findings(
        artifact.id, list(out.findings) + list(target_findings)
    )
    stale_codes = (Code.hash_mismatch, Code.size_mismatch)
    if any(finding.code not in stale_codes for finding in errors):
        return "ARTIFACT_NOT_VERIFIABLE", None
    if errors:
        return "ARTIFACT_STALE", None
    if state.snapshot.digest != recorded_lower:
        return "ARTIFACT_STALE", None
    if (
        artifact.size_bytes is not None
        and artifact.size_bytes != state.snapshot.size
    ):
        return "ARTIFACT_STALE", None
    return None, state.snapshot.digest


def success_document(
    *,
    dry_run: bool,
    written: bool,
    changed: bool,
    run_id: str,
    pin_name: str,
    artifact_id: str,
    declared_sha256: str,
    recorded_artifact_sha256: str,
    verified_artifact_sha256: str,
    expected_manifest_sha256: str,
    current_manifest_sha256: str,
    result_manifest_sha256: str,
    backup: str | None,
    backup_created: bool,
) -> dict:
    """Return the stable success envelope with keys in their pinned order."""
    return {
        "format": RESULT_FORMAT,
        "ok": True,
        "dry_run": dry_run,
        "written": written,
        "changed": changed,
        "run_id": run_id,
        "pin_name": pin_name,
        "artifact_id": artifact_id,
        "declared_sha256": declared_sha256,
        "recorded_artifact_sha256": recorded_artifact_sha256,
        "verified_artifact_sha256": verified_artifact_sha256,
        "expected_manifest_sha256": expected_manifest_sha256,
        "current_manifest_sha256": current_manifest_sha256,
        "result_manifest_sha256": result_manifest_sha256,
        "backup": backup,
        "backup_created": backup_created,
        "local_verification": "artifact_bytes_match_declared_pin_digest",
        "scientific_validity": "not_evaluated",
        "exit_code": 0,
    }


def refusal_document(code: str, *, backup: str | None = None) -> dict:
    """Return the stable refusal envelope; only SAVE_FAILED names a backup."""
    if code not in REFUSAL_MESSAGES:
        raise KeyError(code)
    message = REFUSAL_MESSAGES[code]
    if code == "SAVE_FAILED":
        message = message.format(backup=backup)
    document = {
        "format": RESULT_FORMAT,
        "ok": False,
        "code": code,
        "error": message,
        "exit_code": 2,
    }
    if code == "SAVE_FAILED" and backup is not None:
        document["backup"] = backup
    return document


def _literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def success_text(document: dict) -> str:
    """Render the exact multi-line success text without paths or prose hints."""
    run_id = _literal(document["run_id"])
    pin_name = _literal(document["pin_name"])
    artifact_id = _literal(document["artifact_id"])
    declared = _literal(document["declared_sha256"])
    verified = _literal(document["verified_artifact_sha256"])
    current = _literal(document["current_manifest_sha256"])
    result = _literal(document["result_manifest_sha256"])
    if not document["changed"]:
        if document["dry_run"]:
            last = "Dry run: nothing was written. No backup was made."
        else:
            last = "Nothing was written. No backup was made."
        return "\n".join(
            (
                f"Pin {pin_name} on run {run_id} already names artifact "
                f"{artifact_id} with matching verified bytes.",
                f"Manifest sha256: {current} (unchanged)",
                _LOCAL_VERIFICATION,
                last,
            )
        )
    digest_lines = (
        f"  declared pin sha256: {declared}",
        f"  verified artifact sha256: {verified}",
        f"Manifest sha256: {current} -> {result}",
    )
    if document["dry_run"]:
        return "\n".join(
            (
                f"Pin {pin_name} on run {run_id} would name artifact {artifact_id}.",
                *digest_lines,
                _LOCAL_VERIFICATION,
                "Dry run: nothing was written. No backup was made.",
            )
        )
    if document["backup_created"]:
        backup_line = f"Saved the previous manifest to {document['backup']}"
    else:
        backup_line = (
            f"The previous manifest is already saved in {document['backup']}"
        )
    return "\n".join(
        (
            f"Pin {pin_name} on run {run_id} is now bound to artifact {artifact_id}.",
            *digest_lines,
            backup_line,
            _LOCAL_VERIFICATION,
        )
    )


def refusal_text(document: dict) -> str:
    """Render the fixed single-line refusal with exactly one ERROR prefix."""
    return f"ERROR ({document['code']}): {document['error']}"
