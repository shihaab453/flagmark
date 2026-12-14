"""Run-comparison correctness around mixed precision and nested JSON values."""

import json
from pathlib import Path

import pytest

from runevidence.cli import main
from runevidence.manifest import dump_manifest
from runevidence.models import Manifest, Project, Result, Run
from runevidence.run_compare import ComparisonError, compare_runs, format_comparison


def _manifest(*, results=None, base_params=None, target_params=None):
    return Manifest(
        project=Project(id="demo", name="Demo"),
        runs=[Run(id="baseline", params=base_params or {}),
              Run(id="target", params=target_params or {})],
        results=results or [],
    )


def test_mixed_float_int_precision_does_not_invent_zero_delta(tmp_path, capsys):
    manifest = _manifest(results=[
        Result(id="b", run_id="baseline", name="score", value=2**53 + 1),
        Result(id="t", run_id="target", name="score", value=float(2**53)),
    ])
    root = tmp_path / "experiment"
    root.mkdir()
    (root / "runevidence.json").write_text(dump_manifest(manifest), encoding="utf-8")
    rc = main(["compare", str(root), "--base", "baseline", "--target", "target", "--json"])
    captured = capsys.readouterr()
    assert rc == 0 and not captured.err
    row = json.loads(captured.out)["results"][0]
    assert row["status"] == "changed"
    assert row["delta"] == -1  # previously emitted misleading 0.0


def test_nested_boolean_vs_integer_is_a_change():
    manifest = _manifest(base_params={"nested": {"flag": True, "items": [1, False]}},
                         target_params={"nested": {"flag": 1, "items": [1, 0]}})
    data = compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    assert data["parameters"][0]["status"] == "changed"
    assert data["summary"]["parameters_changed"] == 1


def test_finite_float_subtraction_overflow_omits_delta():
    manifest = _manifest(results=[
        Result(id="b", run_id="baseline", name="score", value=-1e308),
        Result(id="t", run_id="target", name="score", value=1e308),
    ])
    data = compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    assert data["results"][0]["status"] == "changed"
    assert "delta" not in data["results"][0]
    json.dumps(data, allow_nan=False)


def test_manifest_path_control_characters_cannot_spoof_lines():
    data = compare_runs(_manifest(), "baseline", "target",
                        manifest_path="synthetic\nERROR forged/runevidence.json")
    rendered = format_comparison(data)
    assert "synthetic\\nERROR forged" in rendered
    assert "\nERROR forged" not in rendered


def test_large_integer_integer_delta_remains_exact():
    manifest = _manifest(results=[
        Result(id="b", run_id="baseline", name="count", value=2**60 + 1),
        Result(id="t", run_id="target", name="count", value=2**60 + 3),
    ])
    data = compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    assert data["results"][0]["delta"] == 2


def test_identical_nonfinite_tokens_are_same_and_json_safe():
    manifest = _manifest(results=[
        Result(id="b", run_id="baseline", name="loss", value=float("nan")),
        Result(id="t", run_id="target", name="loss", value=float("nan")),
        Result(id="ib", run_id="baseline", name="limit", value=float("inf")),
        Result(id="it", run_id="target", name="limit", value=float("-inf")),
    ])
    data = compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    json.dumps(data, allow_nan=False)
    rows = {row["name"]: row for row in data["results"]}
    assert rows["loss"]["status"] == "same"
    assert rows["loss"]["baseline"] is None and rows["loss"]["target"] is None
    assert rows["loss"]["baseline_nonfinite"] == rows["loss"]["target_nonfinite"] == "NaN"
    assert rows["limit"]["status"] == "changed"
    assert rows["limit"]["baseline_nonfinite"] == "Infinity"
    assert rows["limit"]["target_nonfinite"] == "-Infinity"


def test_text_renders_nonfinite_baseline_only_same_and_changed():
    """Every status renders its token in plain text, not just target_only."""
    manifest = _manifest(results=[
        Result(id="sb", run_id="baseline", name="only_base", value=float("nan")),
        Result(id="st", run_id="target", name="only_target", value=float("inf")),
        Result(id="nb", run_id="baseline", name="same_loss", value=float("nan")),
        Result(id="nt", run_id="target", name="same_loss", value=float("nan")),
        Result(id="cb", run_id="baseline", name="changed_loss", value=float("inf")),
        Result(id="ct", run_id="target", name="changed_loss", value=float("-inf")),
    ])
    rendered = format_comparison(
        compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    )
    assert '"only_base": baseline only NaN' in rendered
    assert '"only_target": target only Infinity' in rendered
    assert '"same_loss": NaN -> NaN [same]' in rendered
    assert '"changed_loss": Infinity -> -Infinity [changed]' in rendered


def test_nested_nonfinite_refusal_names_the_run_field_and_path():
    """The refusal must locate the value, not point at a route that fails.

    ``matrix`` reads neither run parameters nor the same nested result shape,
    so a hint to it would be a false promise for the one reachable case.
    """
    manifest = _manifest(
        base_params={"nested": {"loss": float("nan"), "ok": 1.0}},
        target_params={"nested": {"loss": 0.5, "ok": 1.0}},
    )
    with pytest.raises(ComparisonError) as caught:
        compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    assert str(caught.value) == (
        "run 'baseline' parameter 'nested' holds a non-finite number at /loss, "
        "which has no strict JSON spelling; inspect the run's recorded parameters"
    )


def test_nested_nonfinite_refusal_escapes_a_control_key():
    """A nested key carrying controls must not forge a line in the refusal."""
    manifest = _manifest(
        base_params={"nested": {"bad\nkey\x1b[31m": float("nan")}},
        target_params={"nested": {"k": 0.5}},
    )
    with pytest.raises(ComparisonError) as caught:
        compare_runs(manifest, "baseline", "target", manifest_path="synthetic")
    message = str(caught.value)
    assert "\x1b" not in message
    assert "\n" not in message
    assert 'at "/bad\\nkey\\u001b[31m"' in message
