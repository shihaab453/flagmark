"""Plan parsing and fixed output envelopes for opt-in claim-text correction.

``claim-correct`` replaces exactly one human-supplied claim text after checking
the exact manifest byte digest bound into a small JSON plan. This module owns
the bounded plan reader and the fixed success/refusal documents and text
formats; the CLI owns the writer lock and atomic replacement seams.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

RESULT_FORMAT = "runevidence-claim-correct-v1"
PLAN_FORMAT = "runevidence-claim-text-correction-plan-v1"
MAX_PLAN_BYTES = 65_536
_PLAN_KEYS = frozenset(
    ("format", "claim_id", "expected_manifest_sha256", "claim")
)
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_READ_CHUNK = 8_192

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

_REVIEW_FOOTER = (
    "Evidence verification: not performed. Scientific validity: not evaluated."
)


class PlanError(ValueError):
    """The claim-correction plan is refused with the fixed INVALID_PLAN code."""


@dataclass(frozen=True)
class ClaimCorrectionPlan:
    claim_id: str
    expected_manifest_sha256: str
    claim: str


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON number {token!r}")


def _non_blank_text(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def read_plan(path: Path) -> ClaimCorrectionPlan:
    """Read and validate one bounded UTF-8 claim-correction plan.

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
    claim_id = _non_blank_text(parsed["claim_id"])
    claim = _non_blank_text(parsed["claim"])
    digest = parsed["expected_manifest_sha256"]
    if claim_id is None or claim is None:
        raise PlanError()
    if not isinstance(digest, str) or _HEX64.fullmatch(digest) is None:
        raise PlanError()
    return ClaimCorrectionPlan(
        claim_id=claim_id,
        expected_manifest_sha256=digest.lower(),
        claim=claim,
    )


def success_document(
    *,
    dry_run: bool,
    written: bool,
    changed: bool,
    claim_id: str,
    old_claim: str,
    new_claim: str,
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
        "claim_id": claim_id,
        "old_claim": old_claim,
        "new_claim": new_claim,
        "expected_manifest_sha256": expected_manifest_sha256,
        "current_manifest_sha256": current_manifest_sha256,
        "result_manifest_sha256": result_manifest_sha256,
        "backup": backup,
        "backup_created": backup_created,
        "human_review": "human_supplied_claim_text",
        "evidence_verification": "not_performed",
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
    if backup is not None:
        document["backup"] = backup
    return document


def _literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def success_text(document: dict) -> str:
    """Render the exact multi-line success text without paths or prose hints."""
    claim_id = _literal(document["claim_id"])
    old_claim = _literal(document["old_claim"])
    new_claim = _literal(document["new_claim"])
    current = _literal(document["current_manifest_sha256"])
    result = _literal(document["result_manifest_sha256"])
    if not document["changed"]:
        if document["dry_run"]:
            last = "Dry run: nothing was written. No backup was made."
        else:
            last = "Nothing was written. No backup was made."
        return "\n".join(
            (
                f"Claim {claim_id} already has the requested text.",
                f"Manifest sha256: {current} (unchanged)",
                _REVIEW_FOOTER,
                last,
            )
        )
    if document["dry_run"]:
        return "\n".join(
            (
                f"Claim {claim_id} text would change:",
                f"  old claim: {old_claim}",
                f"  new claim: {new_claim}",
                f"Manifest sha256: {current} -> {result}",
                _REVIEW_FOOTER,
                "Dry run: nothing was written. No backup was made.",
            )
        )
    if document["backup_created"]:
        backup_line = (
            f"Saved the previous manifest to {document['backup']}"
        )
    else:
        backup_line = (
            "The previous manifest is already saved in "
            f"{document['backup']}"
        )
    return "\n".join(
        (
            f"Claim {claim_id} text changed.",
            f"  old claim: {old_claim}",
            f"  new claim: {new_claim}",
            f"Manifest sha256: {current} -> {result}",
            backup_line,
            _REVIEW_FOOTER,
        )
    )


def refusal_text(document: dict) -> str:
    """Render the fixed single-line refusal with exactly one ERROR prefix."""
    return f"ERROR ({document['code']}): {document['error']}"
