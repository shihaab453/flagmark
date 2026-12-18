"""Read-only claim review after recorded evidence changes.

This reports recorded old/new values, impacted claims, claim text and source
artifact/result locations. It never rewrites claim prose and never decides that
a claim is scientifically valid. Literal matching against claim text is a
heuristic aid only and may miss or misidentify text.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Optional

from .checks import run_checks
from .findings import Severity
from .histogram_display import value_to_json
from .manifest import LoadedManifest
from .models import Manifest, RelationshipType, locator_to_json
from .run_claim import _json_safe
from .run_impact_diff import ImpactDiffError, compare_claim_impact
from .run_assurance import _artifact_status, _result_status

_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])-?\d+(?:\.\d+)?(?![A-Za-z0-9_])")


class ClaimReviewError(ValueError):
    """The claim review cannot be built safely or unambiguously."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _literal_forms(value: Any) -> tuple[str, ...]:
    if not _is_number(value):
        return ()
    forms = [repr(value), str(value)]
    if isinstance(value, float):
        forms.append(format(value, "g"))
        if math.isfinite(value) and value.is_integer():
            forms.append(str(int(value)))
    out: list[str] = []
    for form in forms:
        if form not in out:
            out.append(form)
    return tuple(out)


def _literal_occurs(text: str, value: Any) -> bool:
    for form in _literal_forms(value):
        pattern = r"(?<![A-Za-z0-9_.])" + re.escape(form) + r"(?![A-Za-z0-9_])"
        if re.search(pattern, text):
            return True
    return False


def _numeric_literals(text: str) -> list[tuple[str, float]]:
    found: list[tuple[str, float]] = []
    for match in _NUMBER.finditer(text):
        raw = match.group(0)
        try:
            number = float(raw)
        except ValueError:
            continue
        if not math.isfinite(number):
            continue
        if (raw, number) not in found:
            found.append((raw, number))
    return found


def _same_number(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if _is_number(left) and _is_number(right):
        if isinstance(left, float) and math.isnan(left):
            return isinstance(right, float) and math.isnan(right)
        if isinstance(right, float) and math.isnan(right):
            return False
        return left == right
    return left == right


def _artifact_map(manifest: Manifest) -> dict[str, Any]:
    return {a.id: a for a in manifest.artifacts}


def _result_map(manifest: Manifest) -> dict[str, Any]:
    return {r.id: r for r in manifest.results}


def _claim_map(manifest: Manifest) -> dict[str, Any]:
    return {e.id: e for e in manifest.evidence}


def _integrity(after: LoadedManifest) -> tuple[dict[str, Any], dict[str, Any], list[Any]]:
    report = run_checks(after)
    findings = report.findings
    errors = [f for f in findings if f.severity is Severity.error]
    warnings = [f for f in findings if f.severity is Severity.warning]
    exit_code = report.exit_code(False)
    artifact_rows = {
        artifact.id: _artifact_status(artifact, findings)
        for artifact in sorted(after.manifest.artifacts, key=lambda item: item.id)
    }
    unverified_results: list[dict[str, Any]] = []
    finding_rows: list[dict[str, str]] = []
    seen_findings: set[tuple[str, str, str, str]] = set()
    for result in sorted(after.manifest.results, key=lambda item: item.id):
        row = _result_status(result, findings, artifact_rows)
        if row["value_verified"]:
            continue
        unverified_results.append({
            "id": result.id,
            "status": row["status"],
            "reason": row["reason"],
            "artifact_id": result.artifact_id,
            "artifact_path": row["artifact_path"],
        })
        related = list(row["findings"])
        artifact_row = artifact_rows.get(result.artifact_id) if result.artifact_id else None
        if artifact_row is not None:
            related.extend(artifact_row["findings"])
        for finding in related:
            key = (
                finding["code"], finding["severity"],
                finding["subject"], finding["message"],
            )
            if key in seen_findings:
                continue
            seen_findings.add(key)
            finding_rows.append(finding)
    integrity = {
        "checked": True,
        "passed": exit_code == 0,
        "exit_code": exit_code,
        "errors": len(errors),
        "warnings": len(warnings),
    }
    source_values = {
        "checked": True,
        "passed": not unverified_results,
        "findings": finding_rows,
        "unverified_results": unverified_results,
    }
    return integrity, source_values, findings


def _result_details(manifest: Manifest, result: Any) -> dict[str, Any]:
    artifacts = _artifact_map(manifest)
    artifact = artifacts.get(result.artifact_id) if result.artifact_id else None
    return {
        "id": result.id,
        "name": result.name,
        "run_id": result.run_id,
        "value": value_to_json(result.value),
        "artifact_id": result.artifact_id,
        "artifact_path": artifact.path if artifact is not None else None,
        "locator": locator_to_json(result.locator),
    }


def _changed_detail(
    before: Manifest, after: Manifest, row: dict[str, Any],
) -> Optional[dict[str, Any]]:
    before_results = _result_map(before)
    after_results = _result_map(after)
    before_artifacts = _artifact_map(before)
    after_artifacts = _artifact_map(after)
    ident = row["id"]
    kind = row.get("after_kind") or row.get("before_kind")
    if kind == "result":
        old = before_results.get(ident)
        new = after_results.get(ident)
        base = new or old
        if base is None:
            return None
        artifact_id = new.artifact_id if new is not None else old.artifact_id
        artifact = (
            after_artifacts.get(artifact_id) if artifact_id else None
        ) or (before_artifacts.get(artifact_id) if artifact_id else None)
        detail = _result_details(after if new is not None else before, base)
        detail.update(
            {
                "kind": "result",
                "change": row["change"],
                "changed_fields": row.get("changed_fields", []),
                "old_value": value_to_json(old.value) if old is not None else None,
                "new_value": value_to_json(new.value) if new is not None else None,
                "old_locator": locator_to_json(old.locator) if old is not None else None,
                "new_locator": locator_to_json(new.locator) if new is not None else None,
                "old_artifact_id": old.artifact_id if old is not None else None,
                "new_artifact_id": new.artifact_id if new is not None else None,
                "artifact_path": artifact.path if artifact is not None else detail.get("artifact_path"),
            }
        )
        return detail
    if kind == "artifact":
        old = before_artifacts.get(ident)
        new = after_artifacts.get(ident)
        base = new or old
        if base is None:
            return None
        return {
            "kind": "artifact",
            "id": ident,
            "change": row["change"],
            "changed_fields": row.get("changed_fields", []),
            "path": base.path,
            "old_sha256": old.sha256 if old is not None else None,
            "new_sha256": new.sha256 if new is not None else None,
            "old_size_bytes": old.size_bytes if old is not None else None,
            "new_size_bytes": new.size_bytes if new is not None else None,
            "old_run_id": old.run_id if old is not None else None,
            "new_run_id": new.run_id if new is not None else None,
            "volatile": base.volatile,
        }
    return None


def _heuristic_for_changes(text: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
    hints: list[dict[str, Any]] = []
    for change in changes:
        if change["kind"] != "result":
            continue
        old = change.get("old_value")
        new = change.get("new_value")
        numeric_changes = []
        if _is_number(old):
            numeric_changes.append({
                "field": "old_value",
                "value": old,
                "literal_in_claim_text": _literal_occurs(text, old),
            })
        if _is_number(new):
            numeric_changes.append({
                "field": "new_value",
                "value": new,
                "literal_in_claim_text": _literal_occurs(text, new),
            })
        if numeric_changes:
            hints.append({
                "result_id": change["id"],
                "checks": numeric_changes,
            })
    return {
        "kind": "literal-matching-heuristic",
        "may_miss_or_misidentify_text": True,
        "result_hints": hints,
    }


def _before_after_review(
    before: LoadedManifest, after: LoadedManifest,
    *, before_path: str, after_path: str,
) -> list[dict[str, Any]]:
    try:
        impact = compare_claim_impact(
            before.manifest, after.manifest,
            before_path=before_path, after_path=after_path,
        )
    except ImpactDiffError as exc:
        raise ClaimReviewError(str(exc)) from exc
    before_results = _result_map(before.manifest)
    after_results = _result_map(after.manifest)
    before_artifacts = _artifact_map(before.manifest)
    after_artifacts = _artifact_map(after.manifest)
    changed: dict[str, dict[str, Any]] = {}
    for row in impact["changes"]["objects"]:
        detail = _changed_detail(before.manifest, after.manifest, row)
        if detail is not None:
            changed[detail["id"]] = detail
    claims_out: list[dict[str, Any]] = []
    for row in impact["claims"]:
        ident = row["id"]
        before_claim = _claim_map(before.manifest).get(ident)
        after_claim = _claim_map(after.manifest).get(ident)
        claim = after_claim or before_claim
        text = claim.claim if claim is not None else ""
        source = claim.source if claim is not None else None
        node_ids: set[str] = set()
        for side_name in ("before", "after"):
            side = row.get(side_name)
            if side is None:
                continue
            for stance in ("supports", "contradicts"):
                for path_row in side.get(stance, []):
                    node_ids.update(path_row.get("path", []))
                    if path_row.get("root_id"):
                        node_ids.add(path_row["root_id"])
                    if path_row.get("changed_id"):
                        node_ids.add(path_row["changed_id"])
        changes = [
            changed[node] for node in sorted(node_ids) if node in changed
        ]
        reasons: list[str] = []
        if row.get("presence") != "both":
            reasons.append("claim_removed" if row.get("presence") == "before_only" else "claim_added")
        if row.get("direct_change"):
            reasons.append("claim_changed")
        if changes:
            reasons.append("dependency_changed")
        if not reasons:
            reasons.append("review_candidate")
        claims_out.append({
            "id": ident,
            "presence": row.get("presence"),
            "direct_change": row.get("direct_change"),
            "claim": text,
            "source": source,
            "review_required": True,
            "reasons": reasons,
            "changes": changes,
            "heuristic": _heuristic_for_changes(text, changes),
        })
    return sorted(claims_out, key=lambda item: item["id"])


def _current_heuristic_review(
    after: LoadedManifest, findings: list[Any],
) -> list[dict[str, Any]]:
    manifest = after.manifest
    results = {r.id: r for r in manifest.results}
    artifacts = _artifact_map(manifest)
    at_risk: dict[str, list[dict[str, Any]]] = {}
    for finding in findings:
        if finding.code.value == "claim-at-risk":
            at_risk.setdefault(finding.subject, []).append({
                "code": finding.code.value,
                "severity": finding.severity.value,
                "message": finding.message,
            })
    relation_links: dict[str, list[tuple[str, str]]] = {}
    for rel in manifest.relationships:
        if rel.type in (RelationshipType.supports, RelationshipType.contradicts):
            relation_links.setdefault(rel.source, []).append((rel.target, rel.type.value))
    claims_out: list[dict[str, Any]] = []
    for claim in manifest.evidence:
        direct: list[tuple[str, str]] = [
            (target, "supports") for target in claim.supports
        ] + [(target, "contradicts") for target in claim.contradicts]
        direct.extend(relation_links.get(claim.id, []))
        seen: set[tuple[str, str]] = set()
        supporting_results = []
        numeric_results = []
        for target, stance in direct:
            if (target, stance) in seen:
                continue
            seen.add((target, stance))
            result = results.get(target)
            if result is None:
                continue
            details = _result_details(manifest, result)
            details["stance"] = stance
            supporting_results.append(details)
            if _is_number(result.value):
                numeric_results.append((result, details))
        literals = _numeric_literals(claim.claim)
        near_misses: list[dict[str, Any]] = []
        for raw, number in literals:
            # A literal that matches any directly supporting numeric result is
            # not a stale-value candidate. Only unmatched literals are compared
            # against the nearest result as a labelled heuristic aid.
            if any(_same_number(number, result.value) for result, _ in numeric_results):
                continue
            best: Optional[dict[str, Any]] = None
            best_difference: Optional[float] = None
            for result, details in numeric_results:
                value = result.value
                if not _is_number(value):
                    continue
                try:
                    difference = abs(number - value)
                    threshold = max(0.01, abs(value) * 0.01)
                except OverflowError:
                    continue
                if not math.isfinite(difference):
                    continue
                if difference <= threshold and (
                    best_difference is None or difference < best_difference
                ):
                    best_difference = difference
                    best = {
                        "literal": raw,
                        "result_id": result.id,
                        "result_name": result.name,
                        "result_value": value_to_json(value),
                        "artifact_id": result.artifact_id,
                        "artifact_path": artifacts.get(result.artifact_id).path
                        if result.artifact_id in artifacts else None,
                        "locator": locator_to_json(result.locator),
                        "difference": difference,
                    }
            if best is not None:
                near_misses.append(best)
        reasons: list[str] = []
        integrity_claims = at_risk.get(claim.id, [])
        if integrity_claims:
            reasons.append("integrity_claim_at_risk")
        if near_misses:
            reasons.append("heuristic_near_miss_literal")
        claims_out.append({
            "id": claim.id,
            "claim": claim.claim,
            "source": claim.source,
            "review_required": bool(reasons),
            "reasons": reasons,
            "supporting_results": supporting_results,
            "near_misses": near_misses,
            "integrity_findings": integrity_claims,
            "heuristic": {
                "kind": "literal-matching-heuristic",
                "may_miss_or_misidentify_text": True,
                "numeric_literals_in_claim": [{"literal": raw, "value": number} for raw, number in literals],
            },
        })
    return sorted(claims_out, key=lambda item: item["id"])


def claim_review(
    after: LoadedManifest, before: Optional[LoadedManifest],
    *, after_path: str, before_path: Optional[str] = None,
) -> dict[str, Any]:
    integrity, source_values, findings = _integrity(after)
    if before is not None:
        if before_path is None:
            raise ClaimReviewError("a before manifest path is required with a before manifest")
        claims = _before_after_review(
            before, after, before_path=before_path, after_path=after_path
        )
        mode = "before-after-diff"
    else:
        claims = _current_heuristic_review(after, findings)
        mode = "current-heuristic"
    outstanding = [c for c in claims if c.get("review_required")]
    data: dict[str, Any] = {
        "format": "runevidence-claim-review-v1",
        "manifest": after_path,
        "before_manifest": before_path,
        "mode": mode,
        "integrity": integrity,
        "source_values": source_values,
        "claim_review": {
            "outstanding": len(outstanding),
            "total_claims": len(after.manifest.evidence),
            "heuristic_literal_matching": True,
        },
        "scientific_validity": "not_evaluated",
        "claims": claims,
        "note": (
            "Integrity and recorded source values are checked for the current manifest only. "
            "Claim prose is free text and is not semantically validated. Old/new values and "
            "impacted claims are authoritative only when a before manifest is supplied and "
            "recorded result values changed. Literal-in-claim hints are heuristic and may miss "
            "or misidentify text. A clean result does not establish scientific validity."
        ),
    }
    flags: list[dict[str, str]] = []
    try:
        data = _json_safe(data, "", flags)
        if flags:
            data["nonfinite_recorded_values"] = flags
        json.dumps(data, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ClaimReviewError("claim review contains non-JSON recorded values") from exc
    return data


def format_claim_review(data: dict[str, Any]) -> str:
    def shown(value: Any) -> str:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True)

    integrity = data["integrity"]
    source = data["source_values"]
    review = data["claim_review"]
    lines = [
        f"Manifest: {shown(data['manifest'])}",
        ("Before manifest: " + shown(data["before_manifest"])) if data["before_manifest"] else "Before manifest: none (current heuristic mode)",
        f"Artifact integrity: {'passed' if integrity['passed'] else 'failed'} "
        f"(exit {integrity['exit_code']}, {integrity['errors']} errors, {integrity['warnings']} warnings)",
        f"Source values: {'checked and passed' if source['passed'] else 'checked with unverified or mismatched values'}",
        f"Claim review outstanding: {review['outstanding']} of {review['total_claims']}",
        "Scientific validity: not evaluated",
    ]
    if data["before_manifest"]:
        lines.append("Mode: authoritative before/after recorded-diff")
    else:
        lines.append("Mode: current-manifest heuristic literal review (may miss or misidentify text)")
    outstanding = [c for c in data["claims"] if c.get("review_required")]
    for claim in outstanding[:25]:
        lines.append(f"\nClaim {shown(claim['id'])}: needs human text review [{shown(claim.get('reasons', []))}]")
        if claim.get("source") is not None:
            lines.append(f"  source: {shown(claim['source'])}")
        lines.append(f"  claim text: {shown(claim['claim'])}")
        for change in claim.get("changes", [])[:20]:
            if change["kind"] == "result":
                old = change.get("old_value")
                new = change.get("new_value")
                locator = change.get("new_locator") if change.get("new_locator") is not None else change.get("old_locator")
                lines.append(
                    f"  result {shown(change['id'])} {shown(change['name'])}: "
                    f"{shown(old)} -> {shown(new)} (artifact {shown(change.get('artifact_path'))}, "
                    f"locator {shown(locator)})"
                )
            else:
                lines.append(
                    f"  artifact {shown(change['id'])}: {shown(change.get('path'))} "
                    f"sha256 {shown(change.get('old_sha256'))} -> {shown(change.get('new_sha256'))}"
                )
        for near in claim.get("near_misses", [])[:20]:
            lines.append(
                f"  heuristic near-miss literal {shown(near['literal'])} vs result "
                f"{shown(near['result_id'])} {shown(near['result_name'])} = {shown(near['result_value'])} "
                f"(artifact {shown(near['artifact_path'])}, locator {shown(near['locator'])})"
            )
        hints = claim.get("heuristic", {}).get("result_hints", [])
        for hint in hints[:20]:
            checks = [
                f"{check['field']}={shown(check['value'])} literal_in_claim_text={check['literal_in_claim_text']}"
                for check in hint["checks"]
            ]
            lines.append(f"  heuristic literal check: result {shown(hint['result_id'])} " + ", ".join(checks))
        for finding in claim.get("integrity_findings", [])[:20]:
            lines.append(f"  integrity finding: {shown(finding['message'])}")
    if not outstanding:
        lines.append("\nNo claim review candidates detected by this mode; this does not prove claim prose is current.")
    if data.get("nonfinite_recorded_values"):
        lines.append(f"Nonfinite recorded values: {len(data['nonfinite_recorded_values'])} (use --json)")
    lines.append(
        "Recorded consistency and heuristic claim-text hints only; no prose was rewritten and "
        "scientific validity was not evaluated."
    )
    return "\n".join(lines)
