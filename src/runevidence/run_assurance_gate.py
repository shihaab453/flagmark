"""Read-only opt-in policy gate over existing assurance categories.

The gate consumes the complete existing assurance report and never re-runs a
second verifier, writes files, uses locks, opens the database, or performs
network access. A green result covers only the selected assurance policy
requirements and the manifest-integrity precondition; scientific validity is
always ``not_evaluated``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from . import run_assurance
from .manifest import LoadedManifest
from .models import RelationshipType

SUCCESS_FORMAT = "runevidence-assurance-gate-v1"
ERROR_FORMAT = "runevidence-assurance-gate-error-v1"

POLICIES = (
    "verified-results",
    "verified-artifacts",
    "verified-provenance-pins",
)

_SELECTOR_MODES = ("run", "result", "artifact", "claim")
_ALLOWED_MODES = {
    "verified-results": frozenset(("manifest", "run", "result", "claim")),
    "verified-artifacts": frozenset(("manifest", "run", "artifact")),
    "verified-provenance-pins": frozenset(("manifest", "run")),
}
_KIND_BY_POLICY = {
    "verified-results": "result",
    "verified-artifacts": "artifact",
    "verified-provenance-pins": "provenance_pin",
}
_ROWS_BY_POLICY = {
    "verified-results": "results",
    "verified-artifacts": "artifacts",
    "verified-provenance-pins": "provenance_pins",
}

ERROR_MESSAGES = {
    "INVALID_POLICY": (
        "unknown assurance-gate policy; choose: verified-results, "
        "verified-artifacts, verified-provenance-pins"
    ),
    "INVALID_SELECTION": (
        "invalid assurance-gate selection; selectors must be non-empty"
    ),
    "CONFLICTING_SELECTION": (
        "conflicting assurance-gate selection; use at most one selector kind and "
        "only selectors valid for every requested policy"
    ),
    "UNKNOWN_ID": (
        "assurance-gate selection names an ID that is not recorded for that "
        "selector kind"
    ),
    "EMPTY_SCOPE": (
        "assurance-gate selection matches zero recorded rows for a requested policy"
    ),
    "ASSURANCE_ERROR": "assurance-gate could not build the assurance report safely",
}

_NOTE = (
    "Read-only opt-in policy gate over existing assurance categories. "
    "Exit 0 means every requested policy requirement held for the selected "
    "rows and manifest integrity check passed with no errors; it is not a "
    "statistical or scientific truth verdict. Exit 1 means a requested policy "
    "or manifest integrity requirement failed. Exit 2 means the gate could not "
    "evaluate the requested policy. No files were written, no network was used, "
    "and scientific validity remains not_evaluated."
)
_FOOTER = (
    "Read-only assurance policy gate. Exit 1 means a requested policy or manifest "
    "integrity requirement failed, not that the experiment is scientifically false. "
    "Run 'flagmark experiment validate' separately."
)


class AssuranceGateError(ValueError):
    """A fixed semantic refusal from the assurance policy gate."""

    def __init__(self, code: str) -> None:
        if code not in ERROR_MESSAGES:
            code = "ASSURANCE_ERROR"
        self.code = code
        self.message = ERROR_MESSAGES[code]
        super().__init__(self.message)


def error_document(code: str) -> dict[str, Any]:
    """Return the fixed error envelope; an unknown code maps to ASSURANCE_ERROR."""
    if code not in ERROR_MESSAGES:
        code = "ASSURANCE_ERROR"
    return {
        "format": ERROR_FORMAT,
        "ok": False,
        "exit_code": 2,
        "error": {"code": code, "message": ERROR_MESSAGES[code]},
    }


def format_error(code: str) -> str:
    """Return the fixed one-line error text; no submitted value is included."""
    if code not in ERROR_MESSAGES:
        code = "ASSURANCE_ERROR"
    return f"ERROR ({code}): {ERROR_MESSAGES[code]}"


def normalize_request(
    policies: Sequence[str] | None,
    selectors: Mapping[str, Sequence[str] | None],
) -> tuple[list[str], str, list[str]]:
    """Validate policy names and selector shape without reading a manifest."""
    canonical = _canonical_policies(policies)

    families = {
        mode: selectors.get(mode)
        for mode in _SELECTOR_MODES
    }
    present = [
        (mode, values) for mode, values in families.items() if values
    ]
    if not present:
        return canonical, "manifest", []
    if len(present) > 1:
        raise AssuranceGateError("CONFLICTING_SELECTION")
    mode, values = present[0]
    if isinstance(values, (str, bytes)):
        raise AssuranceGateError("INVALID_SELECTION")
    values_list = list(values)
    if any(type(value) is not str or not value for value in values_list):
        raise AssuranceGateError("INVALID_SELECTION")
    if not all(mode in _ALLOWED_MODES[policy] for policy in canonical):
        raise AssuranceGateError("CONFLICTING_SELECTION")
    return canonical, mode, sorted(set(values_list))


def _canonical_policies(policies: Sequence[str] | None) -> list[str]:
    if not policies:
        raise AssuranceGateError("INVALID_POLICY")
    requested: set[str] = set()
    for name in policies:
        if type(name) is not str or name not in POLICIES:
            raise AssuranceGateError("INVALID_POLICY")
        requested.add(name)
    return [name for name in POLICIES if name in requested]


def _normalize_mode(
    canonical: list[str], mode: str, ids: Sequence[str],
) -> tuple[str, list[str]]:
    if mode == "manifest":
        if ids:
            raise AssuranceGateError("CONFLICTING_SELECTION")
        return "manifest", []
    if mode not in _SELECTOR_MODES:
        raise AssuranceGateError("CONFLICTING_SELECTION")
    values = list(ids)
    if not values or any(type(value) is not str or not value for value in values):
        raise AssuranceGateError("INVALID_SELECTION")
    if not all(mode in _ALLOWED_MODES[policy] for policy in canonical):
        raise AssuranceGateError("CONFLICTING_SELECTION")
    return mode, sorted(set(values))


def _failure(
    policy: str | None, kind: str, row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if kind == "manifest":
        return {
            "policy": None,
            "kind": "manifest",
            "id": None,
            "run_id": None,
            "index": None,
            "name": None,
            "status": "integrity_failed",
            "reason": "manifest integrity check reported errors",
        }
    assert row is not None
    if kind in ("result", "artifact"):
        return {
            "policy": policy,
            "kind": kind,
            "id": row.get("id"),
            "run_id": row.get("run_id"),
            "index": None,
            "name": None,
            "status": row.get("status"),
            "reason": row.get("reason"),
        }
    return {
        "policy": policy,
        "kind": kind,
        "id": None,
        "run_id": row.get("run_id"),
        "index": row.get("index"),
        "name": row.get("name"),
        "status": row.get("status"),
        "reason": row.get("reason"),
    }


def _policy_passes(policy: str, row: dict[str, Any]) -> bool:
    if policy == "verified-results":
        return row.get("status") == "value_verified" and row.get("value_verified") is True
    if policy == "verified-artifacts":
        return row.get("status") == "byte_verified" and row.get("byte_verified") is True
    if policy == "verified-provenance-pins":
        return row.get("status") == "verified_present_bytes"
    return False


def _claim_targets(manifest: Any, claim_id: str) -> set[str]:
    claims = {claim.id: claim for claim in manifest.evidence}
    claim = claims[claim_id]
    targets = set(claim.supports) | set(claim.contradicts)
    for rel in manifest.relationships:
        if rel.source == claim_id and rel.type in (
            RelationshipType.supports, RelationshipType.contradicts,
        ):
            targets.add(rel.target)
    return targets


def evaluate_assurance_gate(
    loaded: LoadedManifest,
    *,
    manifest_path: str,
    policies: Sequence[str],
    selector_mode: str = "manifest",
    selector_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Evaluate explicit fixed policies over one existing assurance report."""
    canonical = _canonical_policies(policies)
    mode, ids = _normalize_mode(canonical, selector_mode, selector_ids)

    report = run_assurance.assurance(loaded, manifest_path=manifest_path)
    manifest = loaded.manifest
    run_ids = {run.id for run in manifest.runs}
    result_ids = {result.id for result in manifest.results}
    artifact_ids = {artifact.id for artifact in manifest.artifacts}
    claim_ids = {claim.id for claim in manifest.evidence}

    if mode == "run":
        if any(ident not in run_ids for ident in ids):
            raise AssuranceGateError("UNKNOWN_ID")
    elif mode == "result":
        if any(ident not in result_ids for ident in ids):
            raise AssuranceGateError("UNKNOWN_ID")
    elif mode == "artifact":
        if any(ident not in artifact_ids for ident in ids):
            raise AssuranceGateError("UNKNOWN_ID")
    elif mode == "claim":
        if any(ident not in claim_ids for ident in ids):
            raise AssuranceGateError("UNKNOWN_ID")

    selected_by_policy: dict[str, list[dict[str, Any]]] = {}
    for policy in canonical:
        rows = report[_ROWS_BY_POLICY[policy]]
        if mode == "manifest":
            selected = list(rows)
        elif mode == "run":
            chosen = set(ids)
            for run_id in ids:
                if not any(row.get("run_id") == run_id for row in rows):
                    raise AssuranceGateError("EMPTY_SCOPE")
            selected = [row for row in rows if row.get("run_id") in chosen]
        elif mode == "result":
            row_ids = {row.get("id") for row in rows}
            for ident in ids:
                if ident not in row_ids:
                    raise AssuranceGateError("EMPTY_SCOPE")
            chosen = set(ids)
            selected = [row for row in rows if row.get("id") in chosen]
        elif mode == "artifact":
            row_ids = {row.get("id") for row in rows}
            for ident in ids:
                if ident not in row_ids:
                    raise AssuranceGateError("EMPTY_SCOPE")
            chosen = set(ids)
            selected = [row for row in rows if row.get("id") in chosen]
        elif mode == "claim":
            selected_ids: set[str] = set()
            for claim_id in ids:
                targets = _claim_targets(manifest, claim_id)
                if not any(row.get("id") in targets for row in rows):
                    raise AssuranceGateError("EMPTY_SCOPE")
                selected_ids |= targets
            selected = [row for row in rows if row.get("id") in selected_ids]
        else:
            raise AssuranceGateError("CONFLICTING_SELECTION")
        if not selected:
            raise AssuranceGateError("EMPTY_SCOPE")
        selected_by_policy[policy] = selected

    failures: list[dict[str, Any]] = []
    if report.get("integrity", {}).get("passed") is not True:
        failures.append(_failure(None, "manifest"))
    for policy in canonical:
        for row in selected_by_policy[policy]:
            if not _policy_passes(policy, row):
                failures.append(
                    _failure(policy, _KIND_BY_POLICY[policy], row)
                )
    passed = not failures
    data: dict[str, Any] = {
        "format": SUCCESS_FORMAT,
        "manifest": manifest_path,
        "gate": {
            "passed": passed,
            "exit_code": 0 if passed else 1,
            "policies": canonical,
            "selection": {"mode": mode, "ids": ids},
            "scope_counts": {
                policy: len(selected_by_policy[policy]) for policy in canonical
            },
            "failing_count": len(failures),
            "failures": failures,
        },
        "assurance": report,
        "scientific_validity": "not_evaluated",
        "note": _NOTE,
    }
    try:
        json.dumps(data, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise AssuranceGateError("ASSURANCE_ERROR") from exc
    return data


def format_assurance_gate(data: dict[str, Any]) -> str:
    """Stable, JSON-escaped terminal preview bounded to 16,384 characters."""
    max_field, max_output = 256, 16384

    def compact(value: Any) -> Any:
        if isinstance(value, str) and len(value) > max_field:
            return value[:max_field] + f"... [{len(value) - max_field} chars omitted; use --json]"
        if isinstance(value, list):
            return [compact(item) for item in value]
        if isinstance(value, dict):
            return {key: compact(item) for key, item in value.items()}
        return value

    def shown(value: Any) -> str:
        return json.dumps(compact(value), ensure_ascii=True, allow_nan=False, sort_keys=True)

    gate = data["gate"]
    integrity = data["assurance"]["integrity"]
    policies = gate["policies"]
    lines = [
        f"Manifest: {shown(data['manifest'])}",
        f"Gate: {'PASS' if gate['passed'] else 'FAIL'} (exit {gate['exit_code']})",
        f"Policies: {shown(policies)}",
        f"Selection: {shown(gate['selection'])}",
        "Scope counts: " + ", ".join(
            f"{shown(name)}: {gate['scope_counts'][name]}" for name in policies
        ),
        f"Manifest integrity: {'passed' if integrity['passed'] else 'failed'} "
        f"(exit {integrity['exit_code']}, {integrity['errors']} errors, "
        f"{integrity['warnings']} warnings)",
    ]
    failures = gate["failures"]
    lines.append(f"Failures: {len(failures)}")
    for failure in failures[:50]:
        ident = failure.get("name") or failure.get("id") or "<manifest>"
        lines.append(
            f"  [{failure.get('policy') or 'manifest'}] {failure['kind']} {shown(ident)} "
            f"run {shown(failure.get('run_id'))} status {shown(failure.get('status'))}: "
            f"{shown(failure.get('reason'))}"
        )
    if len(failures) > 50:
        lines.append(f"  and {len(failures) - 50} more failures (use --json)")
    lines.append("Scientific validity: not evaluated")
    lines.append(_FOOTER)
    output = "\n".join(lines)
    if len(output) <= max_output:
        return output
    marker = "\n... text output truncated (use --json for complete gate result).\n"
    budget = max_output - len(marker) - len(_FOOTER)
    prefix = output[:budget]
    boundary = prefix.rfind("\n")
    if boundary >= budget // 2:
        prefix = prefix[:boundary]
    return prefix.rstrip("\n") + marker + _FOOTER
