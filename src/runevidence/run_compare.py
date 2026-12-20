"""Read-only comparison of recorded parameters and result values for two runs.

This module does not check referenced artifact bytes, manifest authority or result
locators. Comparisons are purely between values recorded in one manifest. A
non-finite recorded number is compared by its manifest token (NaN equals NaN) and
rendered as that token in text and as a strict JSON null in ``--json``, with the
token kept beside it so null is never confused with a recorded null. One nested
inside a structured value has no compact display, so it is refused with the run,
the field and the nested path.
"""

from __future__ import annotations

import json
import math
from fractions import Fraction
from typing import Any

from .invocation_text import cli_command
from .findings import display_recorded_name
from .histogram_display import value_display, value_to_json
from .metric_steps import latest_names, split_step_name
from .models import Manifest


class ComparisonError(ValueError):
    """An ambiguous or unsupported recorded comparison, never a file error."""


def _run(manifest: Manifest, identifier: str):
    matches = [r for r in manifest.runs if r.id == identifier]
    if len(matches) != 1:
        kind = "not found" if not matches else "ambiguous (duplicate run IDs)"
        raise ComparisonError(f"run {identifier!r} {kind}")
    return matches[0]


def _results(
    manifest: Manifest, run_id: str, *, latest: bool = False
) -> tuple[dict[str, Any], set[str]]:
    result_map: dict[str, Any] = {}
    text_names: set[str] = set()
    results = [r for r in manifest.results if r.run_id == run_id]
    if latest:
        keep = latest_names(r.name for r in results)
        results = [r for r in results if r.name in keep]
    for r in results:
        name = split_step_name(r.name)[0] if latest else r.name
        if name in result_map:
            qualifier = "latest " if latest else ""
            raise ComparisonError(
                f"run {run_id!r} has multiple {qualifier}results named {name!r}; "
                "refusing ambiguous comparison"
            )
        result_map[name] = value_to_json(r.value)
        if getattr(getattr(r, "locator", None), "kind", None) == "tensorboard-string":
            text_names.add(name)
    return result_map, text_names


def _numeric(v: object) -> bool:
    return type(v) in (int, float)


def _nonfinite(value: Any) -> str | None:
    """Return the manifest token spelling of a non-finite float, else None."""
    if type(value) is not float or math.isfinite(value):
        return None
    if math.isnan(value):
        return "NaN"
    return "Infinity" if value > 0 else "-Infinity"


def _json_safe(value: Any) -> tuple[Any, str | None]:
    """Return a strict-JSON value and its non-finite spelling, if any.

    A non-finite recorded number has no strict JSON spelling. It renders as
    ``null``, as ``run details`` already does, and the spelling is kept beside
    it so a null cell is never mistaken for a recorded null.
    """
    kind = _nonfinite(value)
    if kind is None:
        return value, None
    return None, kind


def _nested_nonfinite(value: Any, pointer: str = "") -> str | None:
    """Return the pointer to a non-finite float nested inside a container.

    A top-level non-finite number is handled by ``_json_safe``; this walk only
    looks below the top level, where no display or comparison rule exists.
    """
    if isinstance(value, list):
        for index, item in enumerate(value):
            path = f"{pointer}/{index}"
            if _nonfinite(item) is not None:
                return path
            found = _nested_nonfinite(item, path)
            if found is not None:
                return found
    elif isinstance(value, dict):
        for key, item in value.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            path = f"{pointer}/{token}"
            if _nonfinite(item) is not None:
                return path
            found = _nested_nonfinite(item, path)
            if found is not None:
                return found
    return None


def _refuse_nested_nonfinite(values: dict[str, Any], run_id: str, kind: str) -> None:
    """Refuse a non-finite number hidden inside a structured recorded value.

    It has no strict JSON spelling and no compact cell, and ``matrix`` cannot
    read run parameters or the same nested result shape, so the refusal names
    the run, the recorded field and the nested path rather than pointing at a
    route that would fail.
    """
    for name, value in values.items():
        path = _nested_nonfinite(value)
        if path is not None:
            raise ComparisonError(
                f"run {run_id!r} {kind} {name!r} holds a non-finite number at "
                f"{display_recorded_name(path)}, which has no strict JSON "
                f"spelling; inspect the run's recorded {kind}s"
            )


def _same(a: object, b: object) -> bool:
    """Preserve nested JSON type distinctions, especially bool versus number."""
    if _numeric(a) and _numeric(b):
        # Two identical non-finite spellings are the same recorded value; NaN
        # would otherwise report an unchanged cell as changed. This matches the
        # manifest comparators, which already treat NaN as equal to NaN.
        a_kind, b_kind = _nonfinite(a), _nonfinite(b)
        if a_kind is not None or b_kind is not None:
            return a_kind == b_kind
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _delta(base: int | float, target: int | float) -> int | float | None:
    """Return a representable difference, never a spurious zero from lossy casts.

    Integers are exact. Fractions preserve the exact values of finite floats,
    including the distinction between 2**53+1 and float(2**53).
    Omit an unrepresentable floating result rather than emitting infinity/zero.
    """
    if type(base) is int and type(target) is int:
        return target - base
    if any(type(v) is float and not math.isfinite(v) for v in (base, target)):
        return None
    difference = Fraction(target) - Fraction(base)
    try:
        rounded = float(difference)
    except OverflowError:
        return None
    if not math.isfinite(rounded) or (rounded == 0.0 and difference != 0):
        return None
    # Preserve the JSON numeric type of the existing public output: only two
    # integer operands produce an integer delta. Any float operand yields a
    # float delta, including exact integral and near-cancellation differences.
    return rounded


def _kind(value: Any) -> str | None:
    return value.get("kind") if isinstance(value, dict) else None


def _structured_flag(row: dict[str, Any], side: str, value: Any, *, allow: bool) -> None:
    if not allow:
        return
    kind = _kind(value)
    if kind in ("histogram", "tf2-histogram", "image", "audio", "tensor"):
        row[f"{side}_{kind}"] = True


def _items(
    base: dict[str, Any],
    target: dict[str, Any],
    *,
    numeric_deltas: bool,
    base_text: set[str] | frozenset[str] = frozenset(),
    target_text: set[str] | frozenset[str] = frozenset(),
    allow_histograms: bool = False,
) -> list[dict[str, Any]]:
    items = []
    for name in sorted(base.keys() | target.keys()):
        if name not in base:
            shown, kind = _json_safe(target[name])
            row = {"name": name, "target": shown, "status": "target_only"}
            if kind is not None:
                row["target_nonfinite"] = kind
            if name in target_text:
                row["target_text"] = True
            _structured_flag(row, "target", target[name], allow=allow_histograms)
            items.append(row)
            continue
        if name not in target:
            shown, kind = _json_safe(base[name])
            row = {"name": name, "baseline": shown, "status": "baseline_only"}
            if kind is not None:
                row["baseline_nonfinite"] = kind
            if name in base_text:
                row["baseline_text"] = True
            _structured_flag(row, "baseline", base[name], allow=allow_histograms)
            items.append(row)
            continue
        b, t = base[name], target[name]
        shown_b, kind_b = _json_safe(b)
        shown_t, kind_t = _json_safe(t)
        row: dict[str, Any] = {
            "name": name,
            "baseline": shown_b,
            "target": shown_t,
            "status": "same" if _same(b, t) else "changed",
        }
        if kind_b is not None:
            row["baseline_nonfinite"] = kind_b
        if kind_t is not None:
            row["target_nonfinite"] = kind_t
        if name in base_text:
            row["baseline_text"] = True
        if name in target_text:
            row["target_text"] = True
        _structured_flag(row, "baseline", b, allow=allow_histograms)
        _structured_flag(row, "target", t, allow=allow_histograms)
        if numeric_deltas and _numeric(b) and _numeric(t):
            delta = _delta(b, t)
            if delta is not None:
                row["delta"] = delta
        items.append(row)
    return items


def compare_runs(
    manifest: Manifest,
    baseline_id: str,
    target_id: str,
    *,
    manifest_path: str,
    latest: bool = False,
) -> dict[str, Any]:
    """Compare recorded values only. Never open artifact paths or run checks."""
    if baseline_id == target_id:
        raise ComparisonError("baseline and target must be different run IDs")
    b = _run(manifest, baseline_id)
    t = _run(manifest, target_id)
    _refuse_nested_nonfinite(b.params, baseline_id, "parameter")
    _refuse_nested_nonfinite(t.params, target_id, "parameter")
    parameters = _items(b.params, t.params, numeric_deltas=False)
    baseline_results, baseline_text = _results(manifest, baseline_id, latest=latest)
    target_results, target_text = _results(manifest, target_id, latest=latest)
    _refuse_nested_nonfinite(baseline_results, baseline_id, "result")
    _refuse_nested_nonfinite(target_results, target_id, "result")
    results = _items(
        baseline_results,
        target_results,
        numeric_deltas=True,
        base_text=baseline_text,
        target_text=target_text,
        allow_histograms=True,
    )
    data = {
        "manifest": manifest_path,
        "baseline": {"id": b.id, "name": b.name},
        "target": {"id": t.id, "name": t.name},
        "latest": latest,
        "parameters": parameters,
        "results": results,
        "summary": {
            "parameters_changed": sum(row["status"] != "same" for row in parameters),
            "results_changed": sum(row["status"] != "same" for row in results),
            "results_baseline_only": sum(row["status"] == "baseline_only" for row in results),
            "results_target_only": sum(row["status"] == "target_only" for row in results),
        },
        "note": "Recorded manifest values only. Artifact contents and result locators were not revalidated.",
    }
    try:
        json.dumps(data, allow_nan=False)
    except (ValueError, TypeError, OverflowError) as exc:
        # The scan above names every nested non-finite number, so this is a
        # backstop for a shape neither scan expects. It names the run pair and
        # promises no route, because no route renders such a value.
        raise ComparisonError(
            f"comparison of run {b.id!r} with run {t.id!r} contains a recorded "
            "value with no strict JSON spelling"
        ) from exc
    return data


def _visible(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True)


def _display_value(
    value: Any, *, text: bool, histogram: bool = False
) -> str:
    if histogram:
        shown = value_display(value)
        if shown is not None:
            return shown
    if text and isinstance(value, str) and len(value) > 120:
        return json.dumps(value[:120], ensure_ascii=True, allow_nan=False) + "..."
    return _visible(value)


def _side_flag(row: dict[str, Any], side: str) -> bool:
    return any(
        row.get(f"{side}_{kind}")
        for kind in ("histogram", "tf2-histogram", "image", "audio", "tensor")
    )


def _side_text(row: dict[str, Any], side: str) -> str:
    """Render one side, using the recorded spelling of a non-finite value."""
    kind = row.get(f"{side}_nonfinite")
    if kind is not None:
        return kind
    return _display_value(
        row[side],
        text=row.get(f"{side}_text", False),
        histogram=_side_flag(row, side),
    )


def format_comparison(data: dict[str, Any]) -> str:
    """Deterministic, terminal-safe readable comparison."""
    # Unlike run IDs, a user-controlled filesystem path can contain newlines.
    manifest_path = data["manifest"]
    shown_path = manifest_path if manifest_path.isprintable() else _visible(manifest_path)
    lines = [
        f"Manifest: {shown_path}",
        f"Baseline: {data['baseline']['id']} ({_visible(data['baseline']['name'])})",
        f"Target: {data['target']['id']} ({_visible(data['target']['name'])})",
        "Recorded values only, not validated against artifact files.",
    ]
    for field, heading in (("parameters", "Parameters"), ("results", "Results")):
        items = data[field]
        lines.append(f"\n{heading} ({len(items)}):")
        for row in items:
            name = _visible(row["name"])
            status = row["status"]
            if status == "baseline_only":
                msg = f"baseline only {_side_text(row, 'baseline')}"
            elif status == "target_only":
                msg = f"target only {_side_text(row, 'target')}"
            else:
                msg = (
                    f"{_side_text(row, 'baseline')}"
                    " -> "
                    f"{_side_text(row, 'target')}"
                    f" [{status}]"
                )
                if "delta" in row:
                    delta = row["delta"]
                    readable_delta = f"{delta:+.12g}" if isinstance(delta, float) else f"{delta:+d}"
                    msg += f" (target minus baseline: {readable_delta})"
            lines.append(f"  {name}: {msg}")
    lines.append(
        "\nNo artifact files were opened or checked. Run '"
        f"{cli_command('runevidence', 'validate')}' separately before trusting recorded values."
    )
    return "\n".join(lines)
