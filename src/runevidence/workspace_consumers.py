"""Read-only report, impact and comparison projections for a workspace."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import sys
from typing import Any, Optional

from pydantic import BaseModel

from ._workspace_index import (
    _MemberView,
    _failed_index,
    _member_index,
    _model_views,
)
from .findings import Severity
from .metric_steps import split_step_name
from .models import Manifest
from .workspace import LoadedWorkspace
from .workspace_graph import (
    ClaimState,
    Graph,
    _build_claim_block,
    _build_member_block,
    _cycles,
    _provenance_conflicts,
    claim_support_closure,
    node_id,
)


def _node_detail_from(
    manifest, document, node, lookup: Optional[dict[str, dict[str, Any]]] = None
) -> Optional[dict[str, Any]]:
    """The delivered per-node detail, from a live model or a first-match map."""
    if node.kind == "claim":
        claim = next((entry for entry in document.claims if entry.id == node.local), None)
        return claim.model_dump(mode="json") if claim is not None else None
    if manifest is None:
        return None
    if node.kind == "project":
        return manifest.project.model_dump(mode="json")
    if lookup is not None:
        entry = lookup.get(node.kind, {}).get(node.local)
        return entry.model_dump(mode="json") if entry is not None else None
    collections = {
        "run": manifest.runs,
        "artifact": manifest.artifacts,
        "result": manifest.results,
        "evidence": manifest.evidence,
    }
    entries = collections.get(node.kind)
    if entries is None:
        return None
    entry = next((value for value in entries if value.id == node.local), None)
    return entry.model_dump(mode="json") if entry is not None else None


def _node_detail(loaded: LoadedWorkspace, node) -> Optional[dict[str, Any]]:
    item = loaded.members.get(node.member) if node.member is not None else None
    manifest = item.manifest if item is not None else None
    return _node_detail_from(manifest, loaded.document, node)


def _first_match_lookup(manifest) -> dict[str, dict[str, Any]]:
    """One first-occurrence map per object kind, exactly what ``next`` returns."""
    lookup: dict[str, dict[str, Any]] = {}
    for kind, entries in (
        ("run", manifest.runs),
        ("artifact", manifest.artifacts),
        ("result", manifest.results),
        ("evidence", manifest.evidence),
    ):
        by_id: dict[str, Any] = {}
        for value in entries:
            by_id.setdefault(value.id, value)
        lookup[kind] = by_id
    return lookup


def _write_node_rows(out, keys, graph, manifest, document, lookup, first: bool) -> bool:
    """Write the rows for one key slice, one row dict and two strings at a time."""
    for key in keys:
        node = graph.nodes[key]
        row: dict[str, Any] = {
            "id": node.id,
            "kind": node.kind,
            "member": node.member,
            "status": node.status,
            "label": node.label,
        }
        data = _node_detail_from(manifest, document, node, lookup)
        if data is not None:
            row["data"] = data
        if not first:
            out.write(",")
        out.write("\n    ")
        text = json.dumps(row, indent=2, sort_keys=False)
        out.write(text.replace("\n", "\n    "))
        first = False
    return first


def _write_array(out, items) -> None:
    """One JSON array, each item serialized as ``json.dumps(..., indent=2)``."""
    out.write("[")
    first = True
    for item in items:
        if not first:
            out.write(",")
        out.write("\n    ")
        text = json.dumps(item, indent=2, sort_keys=False)
        out.write(text.replace("\n", "\n    "))
        first = False
    if not first:
        out.write("\n  ")
    out.write("]")


class _DetailClaimView:
    """The only view state the claim pass reads after the member loop."""

    __slots__ = ("readable", "objects")

    def __init__(self, readable, objects) -> None:
        self.readable = readable
        self.objects = objects


def _referenced_member_ids(document) -> set[str]:
    """Member ids named by document claims and relationships."""
    referenced: set[str] = set()
    for claim in document.claims:
        for ref in (*claim.supports, *claim.contradicts):
            if ref.member is not None:
                referenced.add(ref.member)
    for relationship in document.relationships:
        for ref in (relationship.source, relationship.target):
            if ref.member is not None:
                referenced.add(ref.member)
    return referenced


def _claim_view(view, referenced: set[str]) -> _DetailClaimView:
    """Keep only the readable flag and objects the claim pass can resolve."""
    if view.readable is None or view.duplicates or view.member_id not in referenced:
        objects = ()
    else:
        objects = view.objects
    return _DetailClaimView(view.readable, objects)


def _graph_detail_body(root, document, members, out) -> Graph:
    """One read, one parse and one model per member; emit its rows and release it."""
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    graph = Graph()
    referenced = _referenced_member_ids(document)
    views: dict[str, _DetailClaimView] = {}
    first = True
    for item in members.values():
        member_id = item.member.id
        lookup = None
        try:
            source, digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError) as exc:
            source = None
            digest = None
            manifest = None
            lookup = None
            view = _failed_index(item, str(exc))
        else:
            view = _member_index(item, manifest, digest)
            del source
        views[member_id] = _claim_view(view, referenced)
        node_keys = _build_member_block(graph, member_id, view)
        if manifest is not None and view.readable and not view.duplicates:
            lookup = _first_match_lookup(manifest)
        else:
            lookup = None
        first = _write_node_rows(out, node_keys, graph, manifest, document, lookup, first)
        del lookup, manifest, digest, view, node_keys
    node_keys = _build_claim_block(graph, document, views)
    first = _write_node_rows(out, node_keys, graph, None, document, None, first)
    del node_keys
    out.write("]" if first else "\n  ]")
    _provenance_conflicts(graph)
    graph.cycles = _cycles(graph)
    return graph


def _graph_detail_stream(
    root, document, members, *, fail_on_unresolved: bool = False, out=None
) -> int:
    """Stream the delivered ``graph --detail`` JSON envelope and return its exit code."""
    stream = sys.stdout if out is None else out
    stream.write(
        "{\n"
        '  "format": "rungraph-graph",\n'
        '  "version": "0.1",\n'
        '  "detail": true,\n'
        '  "nodes": ['
    )
    graph = _graph_detail_body(root, document, members, stream)
    stream.write(',\n  "edges": ')
    _write_array(
        stream,
        (
            {
                "source": edge.source,
                "target": edge.target,
                "relation": edge.relation,
                "origin": edge.origin,
            }
            for edge in graph.edges
        ),
    )
    stream.write(',\n  "context": ')
    _write_array(stream, graph.context)
    stream.write(',\n  "cycles": ')
    _write_array(stream, graph.cycles)
    stream.write(',\n  "unresolved": ')
    _write_array(stream, graph.unresolved)
    exit_code = 1 if fail_on_unresolved and graph.unresolved else 0
    stream.write(',\n  "exit_code": ')
    stream.write("1" if exit_code else "0")
    stream.write("\n}\n")
    # Flush here so a write or flush failure surfaces inside the route with a
    # traceback, rather than during CPython's interpreter-shutdown flush.
    stream.flush()
    return exit_code


def graph_data(loaded: LoadedWorkspace, graph: Graph, *, detail: bool = False) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    for node in graph.nodes.values():
        row: dict[str, Any] = {
            "id": node.id,
            "kind": node.kind,
            "member": node.member,
            "status": node.status,
            "label": node.label,
        }
        if detail:
            data = _node_detail(loaded, node)
            if data is not None:
                row["data"] = data
        nodes.append(row)
    return {
        "format": "rungraph-graph",
        "version": "0.1",
        "detail": detail,
        "nodes": nodes,
        "edges": [
            {
                "source": edge.source,
                "target": edge.target,
                "relation": edge.relation,
                "origin": edge.origin,
            }
            for edge in graph.edges
        ],
        "context": graph.context,
        "cycles": graph.cycles,
        "unresolved": graph.unresolved,
    }


def _claim_closure_core(document, graph: Graph, state: ClaimState) -> set[str]:
    if state.member is not None:
        start = node_id("evidence", state.member, state.id)
        relations = {"supports"}
    else:
        start = node_id("claim", document.id, state.id)
        relations = {"supports", "contradicts"}
    return claim_support_closure(graph, start, relations)


def claim_closure(loaded: LoadedWorkspace, graph: Graph, state: ClaimState) -> set[str]:
    return _claim_closure_core(loaded.document, graph, state)


def _report_data_core(
    document,
    views: dict[str, _MemberView],
    graph: Graph,
    states: list[ClaimState],
    checks: dict[str, Any],
    *,
    directory_artifacts: bool = False,
    baseline: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    members = []
    for member_id, view in views.items():
        findings = checks["findings"].get(member_id, [])
        counts = {"error": 0, "warning": 0}
        for finding in findings:
            if finding.severity == Severity.error:
                counts["error"] += 1
            else:
                counts["warning"] += 1
        members.append(
            {
                "id": member_id,
                "path": view.path,
                "schema_version": view.schema_version,
                "load_error": view.error,
                "counts": counts,
                "findings": [
                    {
                        "code": finding.code.value,
                        "severity": finding.severity.value,
                        "subject": finding.subject,
                        "path": finding.path,
                        "message": finding.message,
                    }
                    for finding in findings
                ],
            }
        )
    claims = [
        {
            "id": state.id,
            "member": state.member,
            "text": state.text,
            "labels": state.labels,
            "label": state.label,
        }
        for state in states
    ]
    impact = []
    closures: Optional[list[Optional[set[str]]]] = None
    for member_id, findings in checks["findings"].items():
        for finding in findings:
            if finding.severity != Severity.error or finding.subject is None:
                continue
            node = None
            for kind in ("evidence", "result", "artifact", "run", "project"):
                candidate = node_id(kind, member_id, finding.subject)
                if candidate in graph.nodes:
                    node = candidate
                    break
            if node is None:
                continue
            affected = []
            if states:
                if closures is None:
                    closures = [None] * len(states)
                for index, state in enumerate(states):
                    closure = closures[index]
                    if closure is None:
                        closure = _claim_closure_core(document, graph, state)
                        closures[index] = closure
                    if node in closure:
                        affected.append(state.id)
            impact.append(
                {
                    "member": member_id,
                    "subject": finding.subject,
                    "node": node,
                    "code": finding.code.value,
                    "claims": affected,
                }
            )
    return {
        "format": "rungraph-report",
        "version": "0.1",
        "check_policy": {"directory_artifacts": directory_artifacts},
        "baseline": baseline,
        "members": members,
        "claims": claims,
        "impact": impact,
        "exit_code": 1 if any(m["counts"]["error"] or m["load_error"] for m in members) else 0,
    }


def report_data(
    loaded: LoadedWorkspace,
    graph: Graph,
    states: list[ClaimState],
    checks: dict[str, Any],
    *,
    directory_artifacts: bool = False,
    baseline_root=None,
) -> dict[str, Any]:
    views = _model_views(loaded)
    baseline = None
    if baseline_root is not None:
        baseline = _baseline_diff_core(
            loaded.document, views, _model_target_states(loaded), baseline_root
        )
    return _report_data_core(
        loaded.document,
        views,
        graph,
        states,
        checks,
        directory_artifacts=directory_artifacts,
        baseline=baseline,
    )


def _report_baseline_data(
    document,
    views: dict[str, _MemberView],
    target_states: dict[str, "_TargetState"],
    graph: Graph,
    states: list[ClaimState],
    checks: dict[str, Any],
    *,
    directory_artifacts: bool = False,
    baseline_root,
) -> dict[str, Any]:
    """The baseline report core over the indexed views and compact target state."""
    baseline = _baseline_diff_core(document, views, target_states, baseline_root)
    return _report_data_core(
        document,
        views,
        graph,
        states,
        checks,
        directory_artifacts=directory_artifacts,
        baseline=baseline,
    )


def impact_data(
    loaded: LoadedWorkspace,
    graph: Graph,
    states: list[ClaimState],
    node: str,
) -> dict[str, Any]:
    if node not in graph.nodes:
        return {
            "format": "rungraph-impact",
            "version": "0.1",
            "source": node,
            "claims": [],
            "unresolved": [node],
            "exit_code": 2,
        }
    affected = [
        {"id": state.id, "member": state.member, "labels": state.labels}
        for state in states
        if node in claim_closure(loaded, graph, state)
    ]
    return {
        "format": "rungraph-impact",
        "version": "0.1",
        "source": node,
        "claims": affected,
        "unresolved": [],
        "exit_code": 0,
    }


def _json_value(value: Any) -> Any:
    from .metric_stats import json_value

    return json_value(value)


def _latest_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the highest ``<name> @ <step>`` value per member, run and base name.

    Rows without a step suffix are kept only when the group has no stepped row.
    Ties at the highest step are all kept, so the matrix still reports them as
    ambiguous instead of choosing silently.
    """
    if not rows:
        return rows
    seen_members: set[str] = set()
    previous_member: Any = object()
    contiguous = True
    for row in rows:
        member = row["member"]
        if member != previous_member:
            if member in seen_members:
                contiguous = False
                break
            seen_members.add(member)
            previous_member = member
    if not contiguous:
        grouped: dict[tuple[str, str, str], list[tuple[Optional[int], dict[str, Any]]]] = {}
        for row in rows:
            base, step = split_step_name(row["name"])
            grouped.setdefault((row["member"], row["run"], base), []).append((step, row))
        keep: set[tuple[str, str, str, str]] = set()
        for (member, run, base), items in grouped.items():
            steps = [step for step, _ in items if step is not None]
            if steps:
                highest = max(steps)
                chosen = [row for step, row in items if step == highest]
            else:
                chosen = [row for _, row in items]
            for row in chosen:
                keep.add((member, run, base, row["result"]))
        selected: list[dict[str, Any]] = []
        for row in rows:
            base, step = split_step_name(row["name"])
            if (row["member"], row["run"], base, row["result"]) not in keep:
                continue
            latest = dict(row)
            latest["name"] = base
            latest["result_name"] = row["name"]
            if step is not None:
                latest["step"] = step
            selected.append(latest)
        return selected
    write = 0
    index = 0
    total = len(rows)
    while index < total:
        member_id = rows[index]["member"]
        end = index + 1
        while end < total and rows[end]["member"] == member_id:
            end += 1
        groups: dict[tuple[str, str], list[Any]] = {}
        for position in range(index, end):
            row = rows[position]
            base, step = split_step_name(row["name"])
            key = (row["run"], base)
            state = groups.get(key)
            if state is None:
                if step is None:
                    groups[key] = [False, None, {row["result"]}]
                else:
                    groups[key] = [True, step, {row["result"]}]
                continue
            if state[0]:
                if step is not None:
                    if step > state[1]:
                        state[1] = step
                        state[2] = {row["result"]}
                    elif step == state[1]:
                        state[2].add(row["result"])
            else:
                if step is None:
                    state[2].add(row["result"])
                else:
                    state[0] = True
                    state[1] = step
                    state[2] = {row["result"]}
        for position in range(index, end):
            row = rows[position]
            base, step = split_step_name(row["name"])
            state = groups.get((row["run"], base))
            if state is None or row["result"] not in state[2]:
                continue
            original = row["name"]
            row["name"] = base
            row["result_name"] = original
            if step is not None:
                row["step"] = step
            rows[write] = row
            write += 1
        del groups
        index = end
    del rows[write:]
    return rows


def _manifest_rows(member_id: str, result) -> dict[str, Any]:
    """The one six-scalar row builder shared by every value route."""
    return {
        "member": member_id,
        "run": result.run_id,
        "result": result.id,
        "name": result.name,
        "value": _json_value(result.value),
        "numeric": isinstance(result.value, (int, float))
        and not isinstance(result.value, bool)
        and math.isfinite(result.value),
    }


def _finalize_rows(
    rows: list[dict[str, Any]],
    latest: bool,
    metric: Optional[str] = None,
    run: Optional[str] = None,
) -> list[dict[str, Any]]:
    """One row seam: latest once on the full list, then the route filters."""
    if latest:
        rows = _latest_rows(rows)
    if metric is not None:
        rows = [row for row in rows if row["name"] == metric]
    if run is not None:
        rows = [row for row in rows if f"{row['member']}#{row['run']}" == run]
    return rows


def _streamed_manifests(root, members):
    """Yield one parsed manifest per resolved member, releasing each in turn."""
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    for item in members.values():
        source = None
        try:
            source, _digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError):
            source = None
            continue
        yield item, manifest
        del manifest, source, _digest


def _stream_rows(root, members) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item, manifest in _streamed_manifests(root, members):
        for result in manifest.results:
            rows.append(_manifest_rows(item.member.id, result))
        del manifest, item
    return rows


def value_rows(loaded: LoadedWorkspace, *, latest: bool = False) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for member_id, item in loaded.members.items():
        if item.manifest is None:
            continue
        for result in item.manifest.results:
            rows.append(_manifest_rows(member_id, result))
    return _finalize_rows(rows, latest)


def _compare_envelope(
    rows: list[dict[str, Any]],
    members: dict[str, Any],
    metric: str,
    latest: bool,
) -> dict[str, Any]:
    missing = 0
    nonnumeric = 0
    out = []
    for row in rows:
        if row["value"] is None:
            missing += 1
        elif not row["numeric"]:
            nonnumeric += 1
        out.append(row)
    pairs = []
    if len(out) <= 50:
        from .run_comparability import compare_paths

        for index, left in enumerate(out):
            for right in out[index + 1 :]:
                left_member = members.get(left["member"])
                right_member = members.get(right["member"])
                if left_member is None or right_member is None:
                    continue
                try:
                    outcome = compare_paths(
                        left_member.manifest_path,
                        right_member.manifest_path,
                        baseline_result_id=left["result"],
                        target_result_id=right["result"],
                    )
                except Exception:
                    status = "unavailable"
                else:
                    status = {0: "comparable", 1: "not-comparable"}.get(outcome.exit_code, "unavailable")
                pairs.append(
                    {
                        "baseline": {"member": left["member"], "result": left["result"]},
                        "target": {"member": right["member"], "result": right["result"]},
                        "conditions": status,
                    }
                )
    else:
        pairs = [{"conditions": "unavailable: too-many-pairs"}]
    return {
        "format": "rungraph-compare",
        "version": "0.1",
        "metric": metric,
        "latest": latest,
        "rows": out,
        "missing": missing,
        "non_numeric": nonnumeric,
        "comparability": pairs,
        "exit_code": 0,
    }


def compare_data(
    loaded: LoadedWorkspace,
    metric: str,
    run: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest, metric, run)
    return _compare_envelope(rows, loaded.members, metric, latest)


def _compare_streamed(
    root,
    members,
    metric: str,
    run: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric, run)
    return _compare_envelope(rows, members, metric, latest)


def _matrix_metrics(rows: list[dict[str, Any]]) -> list[str]:
    """The sorted distinct metric names across finalized matrix rows."""
    return sorted({row["name"] for row in rows})


def _matrix_cells(
    rows: list[dict[str, Any]],
    metrics: list[str],
    latest: bool,
    counts: dict[str, int],
):
    """Yield one matrix cell per sorted group and metric, updating counts.

    Groups are emitted in sorted ``(member, run)`` order and metrics in the
    given sorted order, with a cell for every missing combination. One group's
    rows are collected at a time from the retained row list. ``counts`` receives
    ``missing``, ``ambiguous`` and ``non_numeric`` increments matching the cell
    states. A single row whose value is null, boolean, string, structured or a
    non-finite float yields a ``non-numeric`` cell carrying that value; only an
    absent metric yields ``missing`` and only more than one row for a metric in
    the same group yields ``ambiguous``.
    """
    ordered = sorted(rows, key=lambda row: (row["member"], row["run"]))
    index = 0
    total = len(ordered)
    while index < total:
        member = ordered[index]["member"]
        run = ordered[index]["run"]
        values: dict[str, list[dict[str, Any]]] = {}
        while (
            index < total
            and ordered[index]["member"] == member
            and ordered[index]["run"] == run
        ):
            row = ordered[index]
            values.setdefault(row["name"], []).append(row)
            index += 1
        for metric in metrics:
            entries = values.get(metric)
            if entries is None:
                counts["missing"] += 1
                yield {
                    "member": member,
                    "run": run,
                    "metric": metric,
                    "state": "missing",
                }
            elif len(entries) > 1:
                counts["ambiguous"] += 1
                yield {
                    "member": member,
                    "run": run,
                    "metric": metric,
                    "state": "ambiguous",
                }
            else:
                row = entries[0]
                value = row["value"]
                numeric = (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and math.isfinite(value)
                )
                if not numeric:
                    counts["non_numeric"] += 1
                cell: dict[str, Any] = {
                    "member": member,
                    "run": run,
                    "metric": metric,
                    "state": "value" if numeric else "non-numeric",
                    "value": value,
                }
                if latest and row.get("step") is not None:
                    cell["step"] = row["step"]
                yield cell
        del values
    del ordered


def _matrix_envelope(rows: list[dict[str, Any]], latest: bool) -> dict[str, Any]:
    metrics = _matrix_metrics(rows)
    counts = {"missing": 0, "non_numeric": 0, "ambiguous": 0}
    cells = list(_matrix_cells(rows, metrics, latest, counts))
    return {
        "format": "rungraph-matrix",
        "version": "0.1",
        "metrics": metrics,
        "latest": latest,
        "cells": cells,
        "missing": counts["missing"],
        "non_numeric": counts["non_numeric"],
        "ambiguous": counts["ambiguous"],
        "exit_code": 0,
    }


def matrix_data(loaded: LoadedWorkspace, *, latest: bool = False) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest)
    return _matrix_envelope(rows, latest)


def _matrix_streamed(root, members, *, latest: bool = False) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest)
    return _matrix_envelope(rows, latest)


_WORKSPACE_MATRIX_ENCODER = json.JSONEncoder(
    ensure_ascii=True, allow_nan=True, indent=2, sort_keys=False
)


def _encode_workspace_matrix_json(value: Any) -> str:
    """The workspace matrix emitter's existing encoder flags, for scalars."""
    return _WORKSPACE_MATRIX_ENCODER.encode(value)


def _encode_workspace_matrix_json_chunks(value: Any):
    """Yield one cell's encoded chunks with the workspace matrix flags."""
    return _WORKSPACE_MATRIX_ENCODER.iterencode(value)


def _matrix_json_stream(
    root,
    members,
    *,
    latest: bool = False,
    out=None,
) -> int:
    """Stream the workspace matrix JSON envelope and return its exit code.

    All members are read and parsed in declaration order, finalized through the
    shared row seam, and reduced to the sorted metric universe before the first
    output byte. Cells stream one at a time from the shared cell generator; the
    header, cells array, counters and exit code are written through the shared
    incremental writer with the existing ``_print_json`` flags, and the writer
    flushes explicitly. Rows remain retained for the metric universe and cell
    generation.
    """
    from .run_inventory import _write_runs_json_document

    rows = _finalize_rows(_stream_rows(root, members), latest)
    metrics = _matrix_metrics(rows)
    counts = {"missing": 0, "non_numeric": 0, "ambiguous": 0}
    stream = sys.stdout if out is None else out
    _write_runs_json_document(
        stream,
        header=(
            ("format", "rungraph-matrix"),
            ("version", "0.1"),
            ("metrics", metrics),
            ("latest", latest),
        ),
        rows=_matrix_cells(rows, metrics, latest, counts),
        exit_code=0,
        encode=_encode_workspace_matrix_json,
        encode_chunks=_encode_workspace_matrix_json_chunks,
        array_key="cells",
        list_fields=("metrics",),
        trailing=lambda: (
            ("missing", counts["missing"]),
            ("non_numeric", counts["non_numeric"]),
            ("ambiguous", counts["ambiguous"]),
        ),
    )
    return 0


def _leaderboard_envelope(
    rows: list[dict[str, Any]],
    metric: str,
    direction: str,
    top: int,
    latest: bool,
) -> dict[str, Any]:
    eligible = [row for row in rows if row["numeric"]]
    eligible.sort(key=lambda row: row["value"], reverse=direction == "max")
    ranked = []
    rank = 0
    previous: Any = object()
    for index, row in enumerate(eligible, 1):
        if row["value"] != previous:
            rank = index
            previous = row["value"]
        if len(ranked) >= top:
            break
        ranked.append({**row, "rank": rank})
    return {
        "format": "rungraph-leaderboard",
        "version": "0.1",
        "metric": metric,
        "direction": direction,
        "latest": latest,
        "rows": ranked,
        "excluded": {"missing": sum(1 for row in rows if row["value"] is None), "non_numeric": sum(1 for row in rows if row["value"] is not None and not row["numeric"])},
        "conditions": "available",
        "exit_code": 0,
    }


def leaderboard_data(
    loaded: LoadedWorkspace,
    metric: str,
    direction: str,
    top: int = 10,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest, metric)
    return _leaderboard_envelope(rows, metric, direction, top, latest)


def _leaderboard_streamed(
    root,
    members,
    metric: str,
    direction: str,
    top: int = 10,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric)
    return _leaderboard_envelope(rows, metric, direction, top, latest)


def _projection(manifest: Manifest) -> list[dict[str, Any]]:
    items = [("project", manifest.project)]
    items += [("run", item) for item in manifest.runs]
    items += [("artifact", item) for item in manifest.artifacts]
    items += [("result", item) for item in manifest.results]
    items += [("evidence", item) for item in manifest.evidence]
    return [
        {"kind": kind, "id": obj.id, "data": obj.model_dump(mode="json")}
        for kind, obj in sorted(items, key=lambda item: (item[0], item[1].id))
    ]


def _by_key(items: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(item["kind"], item["id"]): item["data"] for item in items}


_NAN_TOKEN = itertools.count()


def _canonical_token_bytes(value: Any) -> bytes:
    """Canonical bytes for one model_dump(mode='json') value.

    Equal values produce equal bytes: bool, int and finite float normalize to
    exact reduced rationals; -0.0 normalizes to 0/1; dict keys sort by their
    canonical bytes so key order is ignored; list and tuple keep their own
    tags and order. The parser's shared ``math.nan`` object gets one fixed
    tag because Python's dict equality identity shortcut treats two parsed
    legacy NaN values as equal; any other NaN object is non-reflexive and gets
    a unique marker. Strings encode with surrogatepass so lone surrogates
    from JSON escapes stay distinct and do not raise UnicodeEncodeError.
    """
    if value is None:
        return b"N"
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        return b"R" + str(value).encode("ascii") + b"/1;"
    if isinstance(value, float):
        if math.isnan(value):
            if value is math.nan:
                return b"Zshared;"
            return b"Z" + str(next(_NAN_TOKEN)).encode("ascii") + b";"
        if math.isinf(value):
            return b"I+" if value > 0 else b"I-"
        numerator, denominator = value.as_integer_ratio()
        return (
            b"R"
            + str(numerator).encode("ascii")
            + b"/"
            + str(denominator).encode("ascii")
            + b";"
        )
    if isinstance(value, str):
        data = value.encode("utf-8", "surrogatepass")
        return b"S" + str(len(data)).encode("ascii") + b":" + data + b";"
    if isinstance(value, (bytes, bytearray)):
        data = bytes(value)
        return b"B" + str(len(data)).encode("ascii") + b":" + data + b";"
    if isinstance(value, list):
        parts = [b"L" + str(len(value)).encode("ascii") + b":"]
        parts.extend(_canonical_token_bytes(item) for item in value)
        parts.append(b"E")
        return b"".join(parts)
    if isinstance(value, tuple):
        parts = [b"T" + str(len(value)).encode("ascii") + b":"]
        parts.extend(_canonical_token_bytes(item) for item in value)
        parts.append(b"E")
        return b"".join(parts)
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            key_bytes = _canonical_token_bytes(key)
            value_bytes = _canonical_token_bytes(item)
            items.append((key_bytes, value_bytes))
        items.sort(key=lambda item: item[0])
        parts = [b"D" + str(len(items)).encode("ascii") + b":"]
        for key_bytes, value_bytes in items:
            parts.append(str(len(key_bytes)).encode("ascii") + b":" + key_bytes)
            parts.append(str(len(value_bytes)).encode("ascii") + b":" + value_bytes)
        parts.append(b"E")
        return b"".join(parts)
    raise TypeError(f"unsupported equality token value: {type(value).__name__}")


def _equality_token(value: Any) -> bytes:
    return hashlib.sha256(_canonical_token_bytes(value)).digest()


def _token_map(rows: list[dict[str, Any]]) -> dict[tuple[str, str], bytes]:
    tokens: dict[tuple[str, str], bytes] = {}
    for row in rows:
        tokens[(row["kind"], row["id"])] = _equality_token(row["data"])
    return tokens


class _TargetState:
    """Compact target state for the baseline report route."""

    __slots__ = ("schema_version", "exists", "tokens", "error")

    def __init__(self, schema_version, exists, tokens, error) -> None:
        self.schema_version = schema_version
        self.exists = exists
        self.tokens = tokens
        self.error = error


def _detach_exception(exc: Exception) -> Exception:
    """Drop traceback and chaining frames so no target model stays alive."""
    exc.__traceback__ = None
    exc.__context__ = None
    exc.__cause__ = None
    return exc


def _target_state(manifest) -> _TargetState:
    """Build one member's compact target state from its first parsed model."""
    if manifest is None:
        return _TargetState(None, False, {}, None)
    schema_version = manifest.schema_version
    try:
        tokens = _token_map(_projection(manifest))
    except Exception as exc:
        return _TargetState(schema_version, True, None, _detach_exception(exc))
    return _TargetState(schema_version, True, tokens, None)


def _model_target_states(loaded: LoadedWorkspace) -> dict[str, _TargetState]:
    """The full-model adapter for direct report_data/baseline_diff callers."""
    states: dict[str, _TargetState] = {}
    for member_id, item in loaded.members.items():
        states[member_id] = _target_state(item.manifest)
    return states


def _baseline_diff_core(
    document,
    views: dict[str, _MemberView],
    target_states: dict[str, _TargetState],
    baseline_root,
) -> dict[str, Any]:
    """One comparison body over compact target state and streamed baseline."""
    from pathlib import Path

    from . import workspace as _workspace_module
    from .workspace import WORKSPACE_FILENAME, WorkspaceError

    baseline_root = Path(baseline_root)
    # The baseline document is the second read; the core applies the cap,
    # decode, validate and resolve, and the lookup is at call time so the
    # measurement seam can wrap the module attribute.
    base_root = baseline_root
    base_doc, base_members = None, {}
    if (baseline_root / WORKSPACE_FILENAME).exists():
        try:
            base_root, _path, base_doc, base_members = (
                _workspace_module._load_workspace_core(baseline_root)
            )
        except WorkspaceError:
            base_doc, base_members = None, {}
    base_by_id = {member.id: member for member in (base_doc.members if base_doc else [])}
    base_by_path = {member.path: member for member in (base_doc.members if base_doc else [])}
    # The match plan is built in target order before any baseline member read.
    targets_for_base: dict[str, list[str]] = {}
    rows: dict[str, dict[str, Any]] = {}
    for member_id, view in views.items():
        baseline_member = base_by_id.get(member_id) or base_by_path.get(view.path)
        if baseline_member is None:
            rows[member_id] = {"id": member_id, "status": "added"}
            continue
        targets_for_base.setdefault(baseline_member.id, []).append(member_id)
    # One baseline member is read, parsed, projected and compared at a time,
    # in baseline declaration order. The target side is the compact token map
    # collected from the target's first parse.
    parsed: set[str] = set()
    for base_item, base_manifest in _streamed_manifests(base_root, base_members):
        base_id = base_item.member.id
        parsed.add(base_id)
        for member_id in targets_for_base.get(base_id, ()):
            view = views[member_id]
            state = target_states[member_id]
            baseline_member = base_by_id[base_id]
            status = "unchanged"
            if baseline_member.id != member_id:
                status = "re-keyed"
            elif baseline_member.path != view.path:
                status = "re-pathed"
            if state.error is not None:
                raise state.error
            before = _token_map(_projection(base_manifest))
            after = state.tokens
            rows[member_id] = {
                "id": member_id,
                "status": status,
                "schema_changed": base_manifest.schema_version
                != state.schema_version,
                "added": [key for key in after if key not in before],
                "removed": [key for key in before if key not in after],
                "changed": [
                    key for key in after if key in before and before[key] != after[key]
                ],
            }
            del before, after
        # The generator drops its own binding on the next request; the consumer
        # binding is dropped here so no baseline model survives the match.
        del base_manifest, base_item
    # A matched baseline member that never parsed is ``baseline-missing``.
    # A deferred target serialization exception is raised at the point the
    # delivered route projects that target here; successful target tokens were
    # already taken from the first parse and need no second projection.
    for base_id, target_ids in targets_for_base.items():
        if base_id in parsed:
            continue
        for member_id in target_ids:
            state = target_states[member_id]
            if state.error is not None:
                raise state.error
            rows[member_id] = {"id": member_id, "status": "baseline-missing"}
    members = [rows[member_id] for member_id in views]
    removed = [
        member.id for member in (base_doc.members if base_doc else []) if member.id not in views
    ]
    claims_before = {claim.id: claim.model_dump(mode="json") for claim in (base_doc.claims if base_doc else [])}
    claims_after = {claim.id: claim.model_dump(mode="json") for claim in document.claims}
    relationships_before = {
        item.id: item.model_dump(mode="json") for item in (base_doc.relationships if base_doc else [])
    }
    relationships_after = {
        item.id: item.model_dump(mode="json") for item in document.relationships
    }
    return {
        "members": members,
        "removed_members": removed,
        "claims": {
            "added": sorted(set(claims_after) - set(claims_before)),
            "removed": sorted(set(claims_before) - set(claims_after)),
            "changed": sorted(key for key in claims_after if key in claims_before and claims_after[key] != claims_before[key]),
        },
        "relationships": {
            "added": sorted(set(relationships_after) - set(relationships_before)),
            "removed": sorted(set(relationships_before) - set(relationships_after)),
            "changed": sorted(key for key in relationships_after if key in relationships_before and relationships_after[key] != relationships_before[key]),
        },
    }


def baseline_diff(loaded: LoadedWorkspace, baseline_root) -> dict[str, Any]:
    views = _model_views(loaded)
    return _baseline_diff_core(
        loaded.document, views, _model_target_states(loaded), baseline_root
    )


def _stats_envelope(
    rows: list[dict[str, Any]],
    metric: Optional[str],
    latest: bool,
) -> dict[str, Any]:
    from .metric_stats import stats_from_rows

    return {
        "format": "rungraph-stats",
        "version": "0.1",
        "metric": metric,
        "latest": latest,
        "metrics": stats_from_rows(rows),
        "exit_code": 0,
    }


def stats_data(
    loaded: LoadedWorkspace,
    metric: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    """Per-metric count and distribution statistics across workspace members.

    ``ambiguous`` counts a ``(member, run)`` pair that recorded the same metric
    more than once, because one aggregate cannot represent it. Distribution
    fields cover the numeric rows and are null when there are none. ``stddev``
    is the population standard deviation.
    """

    rows = _finalize_rows(value_rows(loaded), latest, metric)
    return _stats_envelope(rows, metric, latest)


def _stats_streamed(
    root,
    members,
    metric: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric)
    return _stats_envelope(rows, metric, latest)


def _runs_envelope(
    rows: list[dict[str, Any]],
    member: Optional[str],
    include_metadata: bool,
    include_summaries: bool,
) -> dict[str, Any]:
    return {
        "format": "rungraph-runs",
        "version": "0.1",
        "member": member,
        "metadata": include_metadata,
        "summaries": include_summaries,
        "runs": rows,
        "exit_code": 0,
    }


def runs_data(
    loaded: LoadedWorkspace,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> dict[str, Any]:
    """List recorded runs across members with their recorded settings.

    Metadata is opt-in: adapter note dictionaries can be large and are not part
    of the default inventory. Counts are per run and come from the loaded
    manifest snapshot, not from re-reading artifacts.
    """
    from .run_inventory import inventory_rows

    rows: list[dict[str, Any]] = []
    for member_id, item in loaded.members.items():
        if member is not None and member_id != member:
            continue
        if item.manifest is None:
            continue
        rows.extend(
            inventory_rows(
                item.manifest,
                member=member_id,
                include_metadata=include_metadata,
                include_summaries=include_summaries,
            )
        )
    rows.sort(key=lambda row: (row["member"], row["run"]))
    return _runs_envelope(rows, member, include_metadata, include_summaries)


def _runs_streamed(
    root,
    members,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> dict[str, Any]:
    from .run_inventory import inventory_rows

    rows: list[dict[str, Any]] = []
    for item, manifest in _streamed_manifests(root, members):
        if member is None or item.member.id == member:
            rows.extend(
                inventory_rows(
                    manifest,
                    member=item.member.id,
                    include_metadata=include_metadata,
                    include_summaries=include_summaries,
                )
            )
        del manifest, item
    rows.sort(key=lambda row: (row["member"], row["run"]))
    return _runs_envelope(rows, member, include_metadata, include_summaries)


_WORKSPACE_RUNS_ENCODER = json.JSONEncoder(
    ensure_ascii=True, allow_nan=True, indent=2, sort_keys=False
)


def _encode_workspace_runs_json(value: Any) -> str:
    """The workspace runs emitter's existing encoder flags, for header scalars."""
    return _WORKSPACE_RUNS_ENCODER.encode(value)


def _encode_workspace_runs_json_chunks(value: Any):
    """Yield one row's encoded chunks with the workspace encoder flags."""
    return _WORKSPACE_RUNS_ENCODER.iterencode(value)


def _runs_json_rows(
    root,
    members,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
):
    """Yield one member's run rows, in sorted member and run order.

    Members are read and parsed in sorted member-ID order, and each member's
    rows are sorted by run ID before emission. Each member's model, source
    bytes, rows and payload references are dropped before the next parse.
    """
    from .manifest import ManifestLoadError, parse_manifest_source
    from .run_inventory import inventory_rows
    from .workspace import read_member_manifest

    for member_id in sorted(members):
        item = members[member_id]
        source = None
        digest = None
        try:
            source, digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError):
            del source, digest, item
            continue
        if member is not None and member_id != member:
            del manifest, source, digest, item
            continue
        rows = inventory_rows(
            manifest,
            member=member_id,
            include_metadata=include_metadata,
            include_summaries=include_summaries,
        )
        del manifest, source, digest, item
        rows.sort(key=lambda row: row["run"])
        for row in rows:
            yield row
            del row
        del rows


def _runs_json_stream(
    root,
    members,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
    out=None,
) -> int:
    """Stream the workspace runs JSON envelope and return its exit code."""
    from .run_inventory import _write_runs_json_document

    stream = sys.stdout if out is None else out
    rows = _runs_json_rows(
        root,
        members,
        member,
        include_metadata=include_metadata,
        include_summaries=include_summaries,
    )
    _write_runs_json_document(
        stream,
        header=(
            ("format", "rungraph-runs"),
            ("version", "0.1"),
            ("member", member),
            ("metadata", include_metadata),
            ("summaries", include_summaries),
        ),
        rows=rows,
        exit_code=0,
        encode=_encode_workspace_runs_json,
        encode_chunks=_encode_workspace_runs_json_chunks,
        stream_large_strings=True,
    )
    return 0


_REPORT_TEXT_CLAIM = 200


def _report_text(value: object, limit: int = _REPORT_TEXT_CLAIM) -> str:
    if isinstance(value, (dict, list)):
        escaped = json.dumps(value, ensure_ascii=True)
    else:
        escaped = json.dumps(str(value), ensure_ascii=True)[1:-1]
    if len(escaped) > limit:
        escaped = escaped[:limit] + "..."
    return escaped


def _run_text_lines(
    row: dict[str, Any],
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> list[str]:
    """The workspace text lines for one run row, in the delivered format."""
    name = f" ({row['name']})" if row["name"] else ""
    lines = [
        f"  {row['member']} / {row['run']}{name}: "
        f"{row['counts']['artifacts']} artifacts, {row['counts']['results']} results"
    ]
    if row["params"]:
        lines.append(f"    params: {_report_text(row['params'], 240)}")
    if row["conditions"] is not None:
        lines.append(f"    conditions: {_report_text(row['conditions'], 240)}")
    if row["started_at"]:
        lines.append(f"    started: {_report_text(row['started_at'], 80)}")
    if include_metadata:
        lines.append(f"    metadata: {_report_text(row['metadata'], 240)}")
    if include_summaries and row.get("summaries"):
        lines.append(f"    summaries: {_report_text(row['summaries'], 240)}")
    return lines


def _runs_text_stream(
    root,
    members,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
    out=None,
) -> int:
    """Render workspace run text lines in one member pass, then write them.

    Members are read and parsed in declaration order. Each run row is rendered
    to its delivered text lines during its member pass, the row and payload
    references are released, and only the stable ``(member, run)`` sort key and
    rendered lines are retained until the sorted header and lines are written
    at the end.
    """
    from .run_inventory import inventory_rows

    stream = sys.stdout if out is None else out
    entries: list[tuple[tuple[str, str], list[str]]] = []
    for item, manifest in _streamed_manifests(root, members):
        if member is not None and item.member.id != member:
            del manifest, item
            continue
        member_id = item.member.id
        rows = inventory_rows(
            manifest,
            member=member_id,
            include_metadata=include_metadata,
            include_summaries=include_summaries,
        )
        del manifest, item
        for row in rows:
            lines = _run_text_lines(
                row,
                include_metadata=include_metadata,
                include_summaries=include_summaries,
            )
            entries.append(((row["member"], row["run"]), lines))
            del row
        del rows
    entries.sort(key=lambda entry: entry[0])
    stream.write(f"Runs ({len(entries)}):\n")
    for _key, lines in entries:
        for line in lines:
            stream.write(f"{line}\n")
    return 0
