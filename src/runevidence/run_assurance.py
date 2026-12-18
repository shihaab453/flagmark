"""Read-only evidence assurance summary for one manifest.

Categorises recorded artifacts, result locators, analysis-summary runs and
declared provenance pins by what was actually checked. It never fetches
network resources, executes referenced files, or treats an arbitrary metadata
value as verified evidence.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from .checks import run_checks
from .findings import Severity
from .histogram_display import value_to_json
from .manifest import LoadedManifest
from .models import locator_to_json
from .run_claim import _json_safe


class AssuranceError(ValueError):
    """The assurance summary cannot be built safely."""


def _finding_row(finding: Any) -> dict[str, str]:
    return {
        "code": finding.code.value,
        "severity": finding.severity.value,
        "subject": finding.subject,
        "message": finding.message,
    }


def _artifact_status(artifact: Any, findings: list[Any]) -> dict[str, Any]:
    related = [f for f in findings if f.subject == artifact.id]
    errors = [f for f in related if f.severity is Severity.error]
    warnings = [f for f in related if f.severity is Severity.warning]
    kind = getattr(artifact, "artifact_type", "file")
    if kind == "directory":
        status = "directory_not_checked"
        byte_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "directory artifacts are not checked by this summary"
    elif errors:
        status = "not_verified"
        byte_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "artifact check reported errors"
    elif artifact.volatile or artifact.sha256 is None:
        status = "existence_only"
        byte_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "artifact is volatile or has no recorded digest"
    else:
        status = "byte_verified"
        byte_verified = True
        level = "recorded_and_byte_verified_present_artifact"
        reason = None
    row = {
        "id": artifact.id,
        "path": artifact.path,
        "kind": artifact.kind,
        "run_id": artifact.run_id,
        "volatile": artifact.volatile,
        "recorded_sha256": artifact.sha256,
        "recorded_size_bytes": artifact.size_bytes,
        "status": status,
        "byte_verified": byte_verified,
        "assurance_level": level,
        "reason": reason,
        "findings": [_finding_row(f) for f in related],
    }
    if warnings and byte_verified:
        row["warnings"] = [_finding_row(f) for f in warnings]
    return row


def _result_status(
    result: Any, findings: list[Any], artifact_rows: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    related = [f for f in findings if f.subject == result.id]
    errors = [f for f in related if f.severity is Severity.error]
    warnings = [f for f in related if f.severity is Severity.warning]
    artifact = artifact_rows.get(result.artifact_id) if result.artifact_id else None
    artifact_path = artifact["path"] if artifact is not None else None
    review_codes = {
        "result-unverified", "result-unverifiable", "locator-unverified",
        "locator-no-digest", "locator-verifier-unavailable",
    }
    if result.locator is None:
        status = "no_locator"
        value_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "result has no recorded source locator"
    elif errors:
        status = "value_not_verified"
        value_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "source value check reported errors"
    elif any(f.code.value in review_codes for f in warnings):
        status = "value_unverified"
        value_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "source value check reported an unverified warning"
    elif artifact is None:
        status = "source_artifact_not_recorded"
        value_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "artifact_id is not in the manifest"
    elif not artifact["byte_verified"]:
        status = "source_not_verified"
        value_verified = False
        level = "unsupported_or_unknown_upstream_evidence"
        reason = "source artifact is not byte-verified"
    else:
        status = "value_verified"
        value_verified = True
        level = "recorded_metric_value_with_verified_locator"
        reason = None
    return {
        "id": result.id,
        "run_id": result.run_id,
        "name": result.name,
        "value": value_to_json(result.value),
        "artifact_id": result.artifact_id,
        "artifact_path": artifact_path,
        "locator": locator_to_json(result.locator),
        "status": status,
        "value_verified": value_verified,
        "assurance_level": level,
        "reason": reason,
        "findings": [_finding_row(f) for f in related],
    }


def _provenance_pins(
    loaded: LoadedManifest, artifact_rows: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    manifest = loaded.manifest
    run_ids = {run.id for run in manifest.runs}
    artifacts = {a.id: a for a in manifest.artifacts}
    pins_out: list[dict[str, Any]] = []
    for run in manifest.runs:
        metadata = run.metadata if isinstance(run.metadata, dict) else {}
        pins = metadata.get("provenance_pins")
        if pins is None:
            continue
        if not isinstance(pins, list):
            pins_out.append({
                "run_id": run.id,
                "index": None,
                "status": "invalid_declared_pin",
                "assurance_level": "unsupported_or_unknown_upstream_evidence",
                "reason": "metadata.provenance_pins is not a list",
            })
            continue
        for index, pin in enumerate(pins):
            row: dict[str, Any] = {"run_id": run.id, "index": index}
            if not isinstance(pin, dict):
                row.update({
                    "status": "invalid_declared_pin",
                    "assurance_level": "unsupported_or_unknown_upstream_evidence",
                    "reason": "pin is not an object",
                })
                pins_out.append(row)
                continue
            name = pin.get("name")
            declared = pin.get("sha256")
            artifact_id = pin.get("artifact_id")
            row["name"] = name if isinstance(name, str) else None
            row["declared_sha256"] = declared.lower() if isinstance(declared, str) else None
            row["artifact_id"] = artifact_id if isinstance(artifact_id, str) else None
            row["notes"] = pin.get("notes") if isinstance(pin.get("notes"), str) else None
            valid_sha = (
                isinstance(declared, str) and len(declared) == 64
                and all(ch in "0123456789abcdefABCDEF" for ch in declared)
            )
            if not isinstance(name, str) or not name.strip() or not valid_sha:
                row.update({
                    "status": "invalid_declared_pin",
                    "assurance_level": "unsupported_or_unknown_upstream_evidence",
                    "reason": "pin needs a non-empty name and a 64-hex sha256",
                })
            elif artifact_id is None:
                row.update({
                    "status": "declared_unverified",
                    "assurance_level": "declared_unverified_provenance_pin",
                    "reason": "no present artifact_id names the pinned source",
                })
            elif not isinstance(artifact_id, str) or artifact_id not in artifacts:
                row.update({
                    "status": "declared_unverified",
                    "assurance_level": "declared_unverified_provenance_pin",
                    "reason": "artifact_id is not a recorded artifact in the manifest",
                })
            else:
                artifact = artifacts[artifact_id]
                art_row = artifact_rows[artifact_id]
                row["artifact_path"] = artifact.path
                row["recorded_artifact_sha256"] = artifact.sha256
                if not art_row["byte_verified"]:
                    row.update({
                        "status": "declared_unverified",
                        "assurance_level": "declared_unverified_provenance_pin",
                        "reason": "named artifact is not byte-verified",
                    })
                elif (artifact.sha256 or "").lower() != declared.lower():
                    row.update({
                        "status": "declared_mismatch",
                        "assurance_level": "declared_unverified_provenance_pin",
                        "reason": "declared sha256 differs from the verified artifact sha256",
                        "mismatch": True,
                    })
                else:
                    row.update({
                        "status": "verified_present_bytes",
                        "assurance_level": "recorded_and_byte_verified_present_artifact",
                        "reason": None,
                    })
            pins_out.append(row)
    return pins_out


def _analysis_summaries(
    loaded: LoadedManifest,
    artifact_rows: dict[str, dict[str, Any]],
    result_rows: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    manifest = loaded.manifest
    run_ids = {run.id for run in manifest.runs}
    artifacts = {a.id: a for a in manifest.artifacts}
    summaries: list[dict[str, Any]] = []
    for run in manifest.runs:
        metadata = run.metadata if isinstance(run.metadata, dict) else {}
        role = metadata.get("role")
        summary = metadata.get("analysis_summary")
        if role != "analysis-summary" and summary is None:
            continue
        summary_dict = summary if isinstance(summary, dict) else {}
        source_ids: list[str] = []
        contributing_ids: list[str] = []
        notes = None
        if isinstance(summary_dict.get("source_artifacts"), list):
            source_ids = [
                item for item in summary_dict["source_artifacts"] if isinstance(item, str)
            ]
        if isinstance(summary_dict.get("contributing_runs"), list):
            contributing_ids = [
                item for item in summary_dict["contributing_runs"] if isinstance(item, str)
            ]
        if isinstance(summary_dict.get("notes"), str):
            notes = summary_dict["notes"]
        source_rows = []
        for ident in source_ids:
            if ident in artifacts:
                row = artifact_rows[ident]
                source_rows.append({
                    "id": ident,
                    "path": row["path"],
                    "status": row["status"],
                    "byte_verified": row["byte_verified"],
                    "recorded_sha256": row["recorded_sha256"],
                })
            else:
                source_rows.append({
                    "id": ident,
                    "path": None,
                    "status": "not_recorded",
                    "byte_verified": False,
                    "recorded_sha256": None,
                })
        contributing_rows = [
            {"id": ident, "recorded": ident in run_ids}
            for ident in contributing_ids
        ]
        run_results = [
            result_rows[r.id]
            for r in manifest.results
            if r.run_id == run.id and r.id in result_rows
        ]
        summaries.append({
            "run_id": run.id,
            "name": run.name,
            "role": role if isinstance(role, str) else "analysis-summary",
            "analysis_summary": summary_dict if isinstance(summary, dict) else None,
            "source_artifacts": source_rows,
            "contributing_runs": contributing_rows,
            "notes": notes,
            "results": run_results,
        })
    return summaries


def assurance(loaded: LoadedManifest, *, manifest_path: str) -> dict[str, Any]:
    manifest = loaded.manifest
    report = run_checks(loaded)
    findings = report.findings
    artifact_rows = {
        artifact.id: _artifact_status(artifact, findings)
        for artifact in sorted(manifest.artifacts, key=lambda item: item.id)
    }
    result_rows = {
        result.id: _result_status(result, findings, artifact_rows)
        for result in sorted(manifest.results, key=lambda item: item.id)
    }
    pins = _provenance_pins(loaded, artifact_rows)
    summaries = _analysis_summaries(loaded, artifact_rows, result_rows)
    levels = {
        "recorded_and_byte_verified_present_artifacts": sum(
            1 for row in artifact_rows.values() if row["byte_verified"]
        ),
        "recorded_metric_values_with_verified_locator": sum(
            1 for row in result_rows.values() if row["value_verified"]
        ),
        "declared_unverified_provenance_pins": sum(
            1 for row in pins if row.get("assurance_level") == "declared_unverified_provenance_pin"
        ),
        "unsupported_or_unknown_upstream_evidence": (
            sum(1 for row in artifact_rows.values()
                if row["assurance_level"] == "unsupported_or_unknown_upstream_evidence")
            + sum(1 for row in result_rows.values()
                  if row["assurance_level"] == "unsupported_or_unknown_upstream_evidence")
            + sum(1 for row in pins
                  if row.get("assurance_level") == "unsupported_or_unknown_upstream_evidence")
        ),
    }
    data: dict[str, Any] = {
        "format": "runevidence-assurance-v1",
        "manifest": manifest_path,
        "integrity": {
            "checked": True,
            "passed": report.exit_code(False) == 0,
            "exit_code": report.exit_code(False),
            "errors": sum(1 for f in findings if f.severity is Severity.error),
            "warnings": sum(1 for f in findings if f.severity is Severity.warning),
        },
        "summary": {
            "artifacts_total": len(artifact_rows),
            "artifacts_byte_verified": levels["recorded_and_byte_verified_present_artifacts"],
            "results_total": len(result_rows),
            "results_value_verified": levels["recorded_metric_values_with_verified_locator"],
            "provenance_pins_total": len(pins),
            "provenance_pins_verified_present_bytes": sum(
                1 for row in pins if row.get("status") == "verified_present_bytes"
            ),
            "provenance_pins_declared_unverified": levels["declared_unverified_provenance_pins"],
            "provenance_pins_mismatch": sum(
                1 for row in pins if row.get("status") == "declared_mismatch"
            ),
            "analysis_summaries": len(summaries),
        },
        "assurance_levels": levels,
        "analysis_summaries": summaries,
        "artifacts": [artifact_rows[key] for key in sorted(artifact_rows)],
        "results": [result_rows[key] for key in sorted(result_rows)],
        "provenance_pins": pins,
        "scientific_validity": "not_evaluated",
        "note": (
            "Categorises what was actually checked in this manifest and its present files. "
            "Declared provenance pins without present byte-verified artifacts are not verified. "
            "No network fetch, code execution or scientific validity evaluation is performed."
        ),
    }
    flags: list[dict[str, str]] = []
    try:
        data = _json_safe(data, "", flags)
        if flags:
            data["nonfinite_recorded_values"] = flags
        json.dumps(data, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise AssuranceError("assurance summary contains non-JSON recorded values") from exc
    return data


def format_assurance(data: dict[str, Any]) -> str:
    def shown(value: Any) -> str:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True)

    integrity = data["integrity"]
    summary = data["summary"]
    levels = data["assurance_levels"]
    lines = [
        f"Manifest: {shown(data['manifest'])}",
        f"Artifact integrity: {'passed' if integrity['passed'] else 'failed'} "
        f"(exit {integrity['exit_code']}, {integrity['errors']} errors, {integrity['warnings']} warnings)",
        "Assurance categories:",
        f"  recorded and byte-verified present artifacts: {levels['recorded_and_byte_verified_present_artifacts']}",
        f"  recorded metric values with verified locator: {levels['recorded_metric_values_with_verified_locator']}",
        f"  declared unverified provenance pins: {levels['declared_unverified_provenance_pins']}",
        f"  unsupported or unknown upstream evidence: {levels['unsupported_or_unknown_upstream_evidence']}",
        "Scientific validity: not evaluated",
    ]
    lines.append(f"\nAnalysis summaries ({summary['analysis_summaries']}):")
    for item in data["analysis_summaries"]:
        lines.append(f"  run {shown(item['run_id'])} ({shown(item.get('role'))}): {shown(item.get('name'))}")
        sources = ", ".join(
            f"{shown(src['id'])} ({shown(src['path'])}) {shown(src['status'])}"
            for src in item["source_artifacts"]
        ) or "none recorded"
        lines.append(f"    source artifacts: {sources}")
        contributors = ", ".join(
            f"{shown(row['id'])} ({'recorded' if row['recorded'] else 'not in manifest'})"
            for row in item["contributing_runs"]
        ) or "none recorded"
        lines.append(f"    contributing runs: {contributors}")
        if item.get("notes"):
            lines.append(f"    notes: {shown(item['notes'])}")
        for result in item["results"][:20]:
            lines.append(
                f"    result {shown(result['id'])} {shown(result['name'])} = "
                f"{shown(result['value'])} [{result['status']}] "
                f"(artifact {shown(result['artifact_path'])}, locator {shown(result['locator'])})"
            )
    lines.append(f"\nArtifacts ({len(data['artifacts'])}):")
    for row in data["artifacts"][:50]:
        lines.append(
            f"  {shown(row['id'])}: {shown(row['path'])} [{row['status']}] "
            f"sha256 {shown(row['recorded_sha256'])}"
        )
    lines.append(f"\nResults ({len(data['results'])}):")
    for row in data["results"][:50]:
        lines.append(
            f"  {shown(row['id'])} {shown(row['name'])} = {shown(row['value'])} [{row['status']}] "
            f"(artifact {shown(row['artifact_path'])}, locator {shown(row['locator'])})"
        )
    lines.append(f"\nProvenance pins ({len(data['provenance_pins'])}):")
    for pin in data["provenance_pins"]:
        artifact = f" artifact {shown(pin.get('artifact_id'))}" if pin.get("artifact_id") else ""
        lines.append(
            f"  run {shown(pin.get('run_id'))} pin {shown(pin.get('name'))}: {pin.get('status')}"
            f"{artifact} declared {shown(pin.get('declared_sha256'))}"
            + (f" recorded {shown(pin.get('recorded_artifact_sha256'))}" if pin.get("recorded_artifact_sha256") else "")
            + (f" ({pin.get('reason')})" if pin.get("reason") else "")
        )
    if data.get("nonfinite_recorded_values"):
        lines.append(f"Nonfinite recorded values: {len(data['nonfinite_recorded_values'])} (use --json)")
    lines.append(
        "Read-only assurance report. Declared pins without present byte-verified artifacts are "
        "not verified; scientific validity was not evaluated."
    )
    return "\n".join(lines)
