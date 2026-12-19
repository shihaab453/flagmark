"""Bounded JSON-prefix rendering for single-manifest runs text output."""

from __future__ import annotations

import json
import random

import pytest

from runevidence.cli import main
from runevidence.run_inventory import _shown, _shown_prefix, format_runs


def _random_value(rng: random.Random, depth: int = 0):
    if depth > 3 or rng.random() < 0.35:
        choice = rng.randrange(6)
        if choice == 0:
            return None
        if choice == 1:
            return rng.choice([True, False])
        if choice == 2:
            return rng.randint(-(10**9), 10**9)
        if choice == 3:
            return rng.choice([-1.5, 0.0, 1e-9, 123456.789, -0.0])
        if choice == 4:
            return rng.choice(["", "a", "é☃\n\"\\", "\U0001F600", "x" * 500])
        return rng.choice(["x" * 239, "x" * 240, "x" * 241, "y" * 4096])
    if rng.random() < 0.5:
        return [_random_value(rng, depth + 1) for _ in range(rng.randrange(0, 5))]
    keys = ["a", "é", "k" * 250, 0, 1.5, True, None]
    return {
        rng.choice(keys): _random_value(rng, depth + 1)
        for _ in range(rng.randrange(0, 4))
    }


def test_shown_prefix_matches_json_dumps_prefix_across_limits():
    rng = random.Random(20261219)
    values = [
        None,
        True,
        False,
        0,
        -5,
        1.5,
        -0.0,
        "",
        "abc",
        "é☃\n\"\\\U0001F600",
        "\ud800",
        "a\ud800é\udfff" * 200,
        [],
        {},
        [1, 2, 3],
        {"a": 1, "b": [True, None, "x"]},
        {"k" * 300: "v" * 500},
        {1: "a", 1.5: "b", True: "c", None: "d"},
        tuple([1, "x"]),
        {"nested": {"l": ["x" * 400, {"y": "é" * 300}]}},
    ]
    values.extend(_random_value(rng) for _ in range(150))
    directed = list(values[:-150])
    for value in directed:
        full = _shown(value)
        for limit in range(len(full) + 3):
            assert _shown_prefix(value, limit) == full[:limit]
    for value in values[-150:]:
        full = _shown(value)
        for limit in (0, 1, 2, 10, 80, 239, 240, 241, len(full)):
            assert _shown_prefix(value, limit) == full[:limit]


def test_shown_prefix_keeps_full_json_safety_validation():
    cases = [
        {"long": "x" * 5000, "bad": float("nan")},
        {"rows": ["x" * 5000, float("inf")]},
        {"rows": ["x" * 5000, float("-inf")]},
        {"ok": 1, "bad": object()},
        {object(): "bad"},
        {float("nan"): "bad"},
        {"long": "x" * 5000, "huge": 10**4300},
        {10**4300: "bad"},
    ]
    for value in cases:
        with pytest.raises(Exception) as full_error:
            _shown(value)
        with pytest.raises(Exception) as prefix_error:
            _shown_prefix(value, 1)
        assert type(prefix_error.value) is type(full_error.value)
        assert str(prefix_error.value) == str(full_error.value)

    cycle: list = []
    cycle.append(cycle)
    with pytest.raises(ValueError, match="Circular reference detected"):
        _shown_prefix(cycle, 10)


def _reference_format(data: dict) -> str:
    lines = [f"Manifest: {_shown(data['manifest'])}", f"Runs ({len(data['runs'])}):"]
    for row in data["runs"]:
        name = f" ({row['name']})" if row["name"] else ""
        lines.append(
            f"  {row['run']}{name}: {row['counts']['artifacts']} artifacts, "
            f"{row['counts']['results']} results"
        )
        if row["params"]:
            lines.append(f"    params: {_shown(row['params'])[:240]}")
        if row["conditions"] is not None:
            lines.append(f"    conditions: {_shown(row['conditions'])[:240]}")
        if row["started_at"]:
            lines.append(f"    started: {_shown(row['started_at'])[:80]}")
        if data["metadata"]:
            lines.append(f"    metadata: {_shown(row['metadata'])[:240]}")
        if data.get("summaries") and row.get("summaries"):
            lines.append(f"    summaries: {_shown(row['summaries'])[:240]}")
    return "\n".join(lines)


def test_format_runs_large_and_small_values_match_whole_document_reference():
    large_dict = {"note": "x" * 5000}
    large_list = {"rows": ["y" * 5000, "é☃\n" * 400]}
    for metadata in (large_dict, large_list, {"small": "z"}, {}, None):
        data = {
            "format": "runevidence-runs-v1",
            "version": "0.1",
            "manifest": "runevidence.json",
            "metadata": True,
            "summaries": True,
            "runs": [
                {
                    "member": "",
                    "run": "r1",
                    "name": "Run",
                    "started_at": "2026-12-19T00:00:00+00:00",
                    "params": {"lr": 0.1, "long": "p" * 5000},
                    "conditions": {"split": "test", "list": ["q" * 5000]},
                    "counts": {"artifacts": 0, "results": 1},
                    "metadata": metadata,
                    "summaries": {"sacred": {"status": "COMPLETED", "blob": "s" * 5000}},
                }
            ],
            "exit_code": 0,
        }
        assert format_runs(data) == _reference_format(data)
        assert len(format_runs(data).encode("utf-8")) < 2000


def _nested(depth: int):
    value: object = "leaf"
    for _ in range(depth):
        value = [value]
    return value


def test_shown_prefix_deep_nesting_matches_base_json_dumps():
    for depth in (1000, 1200, 3000):
        value = _nested(depth)
        try:
            full = _shown(value)
        except RecursionError as error:
            for limit in (0, 1, 80, 240):
                with pytest.raises(RecursionError) as raised:
                    _shown_prefix(value, limit)
                assert str(raised.value) == str(error)
            continue
        for limit in (0, 1, 80, 240, len(full)):
            assert _shown_prefix(value, limit) == full[:limit]


def test_format_runs_deep_metadata_and_started_at_and_no_runs(tmp_path, capsys):
    for depth in (1000, 1200, 3000):
        metadata = _nested(depth)
        data = {
            "format": "runevidence-runs-v1",
            "version": "0.1",
            "manifest": "runevidence.json",
            "metadata": True,
            "summaries": False,
            "runs": [
                {
                    "member": "",
                    "run": "r1",
                    "name": "Deep",
                    "started_at": "2026-12-19T00:00:00+00:00\n\t" + "é" * 100,
                    "params": {"lr": 0.1},
                    "conditions": {"split": "test"},
                    "counts": {"artifacts": 0, "results": 0},
                    "metadata": metadata,
                    "summaries": None,
                }
            ],
            "exit_code": 0,
        }
        try:
            expected = _reference_format(data)
        except RecursionError as error:
            with pytest.raises(RecursionError) as raised:
                format_runs(data)
            assert str(raised.value) == str(error)
        else:
            assert format_runs(data) == expected

    no_runs = {
        "format": "runevidence-runs-v1",
        "version": "0.1",
        "manifest": "runevidence.json",
        "metadata": True,
        "summaries": False,
        "runs": [],
        "exit_code": 0,
    }
    assert format_runs(no_runs) == _reference_format(no_runs)
    assert format_runs(no_runs) == 'Manifest: "runevidence.json"\nRuns (0):'

    for depth in (1000, 1200, 3000):
        metadata_json = "[" * depth + '"leaf"' + "]" * depth
        manifest_text = (
            '{"schema_version":"0.2","project":{"id":"p","name":"p"},"runs":['
            '{"id":"r1","name":"Deep","metadata":{"deep":'
            + metadata_json
            + '}}],"artifacts":[],"results":[]}'
        )
        root = tmp_path / f"deep-{depth}"
        root.mkdir()
        (root / "runevidence.json").write_text(manifest_text, encoding="utf-8")
        try:
            json.loads(manifest_text)
        except RecursionError:
            capsys.readouterr()
            assert main(["runs", str(root), "--metadata"]) == 2
            captured = capsys.readouterr()
            output = captured.out + captured.err
            assert "manifest-unreadable" in output
            assert "INVALID: manifest could not be checked (exit 2)" in output
            continue
        expected_data = {
            "format": "runevidence-runs-v1",
            "version": "0.1",
            "manifest": str(root / "runevidence.json"),
            "metadata": True,
            "summaries": False,
            "runs": [
                {
                    "member": "",
                    "run": "r1",
                    "name": "Deep",
                    "started_at": "",
                    "params": None,
                    "conditions": None,
                    "counts": {"artifacts": 0, "results": 0},
                    "metadata": {"deep": _nested(depth)},
                    "summaries": None,
                }
            ],
            "exit_code": 0,
        }
        try:
            expected_output = _reference_format(expected_data)
        except RecursionError as error:
            capsys.readouterr()
            with pytest.raises(RecursionError) as raised:
                main(["runs", str(root), "--metadata"])
            assert str(raised.value) == str(error)
            continue
        capsys.readouterr()
        assert main(["runs", str(root), "--metadata"]) == 0
        assert capsys.readouterr().out == expected_output + "\n"
