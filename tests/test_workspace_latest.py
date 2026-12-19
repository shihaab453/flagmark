"""Latest-step metric selection for workspace comparison surfaces."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import pytest

from runevidence.flagmark_cli import main as flagmark_main
from runevidence.metric_steps import split_step_name
from runevidence.rungraph_cli import main
from runevidence.workspace import load_workspace
from runevidence.workspace_consumers import (
    _latest_rows,
    compare_data,
    leaderboard_data,
    matrix_data,
    stats_data,
)


def manifest(results: list[tuple[str, float]]) -> dict:
    return {
        "schema_version": "0.11",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r"}],
        "results": [
            {"id": f"res-{index}", "run_id": "r", "name": name, "value": value}
            for index, (name, value) in enumerate(results)
        ],
    }


def make_root(root: Path) -> Path:
    left = root / "a"
    left.mkdir(parents=True)
    (left / "runevidence.json").write_text(
        json.dumps(
            manifest(
                [
                    ("loss @ 5", 0.9),
                    ("loss @ 10", 0.5),
                    ("accuracy @ 3", 0.7),
                ]
            )
        ),
        encoding="utf-8",
    )
    right = root / "b"
    right.mkdir()
    (right / "runevidence.json").write_text(
        json.dumps(manifest([("loss @ 20", 0.4), ("accuracy @ 3", 0.8)])),
        encoding="utf-8",
    )
    assert main(["init", str(root), "--id", "study", "--name", "Study"]) == 0
    return root


def test_latest_selects_the_highest_step_per_run(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(["compare", str(root), "--metric", "loss"]) == 0
    exact = json.loads(capsys.readouterr().out)
    assert exact["rows"] == []

    assert main(["compare", str(root), "--metric", "loss", "--latest"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert {row["value"] for row in data["rows"]} == {0.5, 0.4}
    assert {row["step"] for row in data["rows"]} == {10, 20}
    assert {row["name"] for row in data["rows"]} == {"loss"}


def test_latest_matrix_uses_base_names_and_steps(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(["matrix", str(root), "--latest"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert data["metrics"] == ["accuracy", "loss"]
    losses = [cell for cell in data["cells"] if cell["metric"] == "loss"]
    assert {cell["value"] for cell in losses} == {0.4, 0.5}
    assert {cell["step"] for cell in losses} == {10, 20}


def test_latest_leaderboard_ranks_the_selected_values(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(
        ["leaderboard", str(root), "--metric", "loss", "--direction", "min", "--latest"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert [row["value"] for row in data["rows"]] == [0.4, 0.5]


STEP_EIGHT = 0.1111111119389534
INITIAL = "loss @ 9 [events.out.tfevents.initial] #c3ae4771e129faa9"
RESUMED = "loss @ 9 [events.out.tfevents.resumed] #0ed3f16731039a1d"


def spanning_manifest() -> dict:
    results = [
        ("loss @ 0", 0.9),
        ("loss @ 1", 0.8),
        ("loss @ 2", 0.7),
        ("loss @ 3", 0.6),
        ("loss @ 4", 0.5),
        ("loss @ 5", 0.4),
        ("loss @ 6", 0.3),
        ("loss @ 7", 0.2),
        ("loss @ 8", STEP_EIGHT),
        (INITIAL, 0.1),
        (RESUMED, 0.05),
    ]
    return manifest(results)


def make_spanning_root(root: Path) -> Path:
    for member in ("a", "b"):
        directory = root / member
        directory.mkdir(parents=True)
        (directory / "runevidence.json").write_text(
            json.dumps(spanning_manifest()), encoding="utf-8"
        )
    assert main(["init", str(root), "--id", "study", "--name", "Study"]) == 0
    return root


def test_latest_reads_spanning_file_names_in_workspace_stats_and_compare(
    tmp_path: Path, capsys
):
    root = make_spanning_root(tmp_path)
    capsys.readouterr()

    assert main(["stats", str(root), "--metric", "loss", "--latest", "--json"]) == 0
    stats = json.loads(capsys.readouterr().out)
    entry = stats["metrics"][0]
    assert entry["name"] == "loss"
    assert entry["rows"] == 4
    assert entry["ambiguous"] == 2
    assert entry["min"] == pytest.approx(0.05)
    assert entry["max"] == pytest.approx(0.1)
    assert entry["min"] != pytest.approx(STEP_EIGHT)

    assert main(["compare", str(root), "--metric", "loss", "--latest", "--json"]) == 0
    compared = json.loads(capsys.readouterr().out)
    assert {row["name"] for row in compared["rows"]} == {"loss"}
    assert {row["step"] for row in compared["rows"]} == {9}
    assert sorted(row["value"] for row in compared["rows"]) == pytest.approx(
        [0.05, 0.05, 0.1, 0.1]
    )

    assert main(["matrix", str(root), "--latest", "--json"]) == 0
    matrix = json.loads(capsys.readouterr().out)
    assert matrix["metrics"] == ["loss"]
    assert matrix["ambiguous"] == 2
    loss_cells = [cell for cell in matrix["cells"] if cell["metric"] == "loss"]
    assert all(cell["state"] == "ambiguous" for cell in loss_cells)
    assert "0.111111" not in json.dumps(matrix)


def _reference_latest_rows(rows: list[dict]) -> list[dict]:
    """In-test copy of the pre-grouping latest algorithm for parity checks."""
    grouped: dict[tuple[str, str, str], list[tuple[int | None, dict]]] = {}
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
    selected: list[dict] = []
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


def _latest_row(
    member,
    run: str,
    result: str,
    name: str,
    value=1.0,
    numeric: bool = True,
) -> dict:
    return {
        "member": member,
        "run": run,
        "result": result,
        "name": name,
        "value": value,
        "numeric": numeric,
    }


def _latest_json(rows: list[dict]) -> bytes:
    return json.dumps(
        rows, ensure_ascii=False, allow_nan=True, separators=(",", ":")
    ).encode("utf-8")


def test_latest_rows_match_reference_selection_and_key_order():
    cases = [
        [],
        [
            _latest_row("m00000", "run-a", "r1", "loss @ 5", 0.9),
            _latest_row("m00000", "run-a", "r2", "loss @ 10", 0.5),
            _latest_row("m00000", "run-a", "r3", "loss @ 10", 0.4),
            _latest_row("m00000", "run-a", "r4", "accuracy", 0.7),
            _latest_row("m00000", "run-a", "r5", "lr @ 0", 0.1),
            _latest_row("m00000", "run-a", "r6", "loss", 9.0),
            _latest_row("m00000", "run-b", "r7", "score @ -2", 0.2),
            _latest_row(
                "m00000",
                "run-b",
                "r8",
                "n\u00e4me @ 1 [events.out.tfevents.x] #abcd1234",
                None,
                False,
            ),
            _latest_row("m00001", "run-a", "r9", "accuracy", 2.0),
            _latest_row("m00001", "run-a", "r10", "accuracy @ 3", 3.0),
        ],
        [
            _latest_row("m1", "r", "dup", "loss @ 1", 1.0),
            _latest_row("m1", "r", "dup", "loss @ 2", 2.0),
            _latest_row("m1", "r", "dup", "loss", 0.5),
            _latest_row("m1", "r", "other", "loss @ 2", 3.0),
        ],
        [
            _latest_row("m2", "r", "a", "loss @ 1", 1.0),
            _latest_row("m1", "r", "b", "loss @ 5", 5.0),
            _latest_row("m2", "r", "c", "loss @ 3", 3.0),
            _latest_row("m1", "r", "d", "loss", 9.0),
        ],
        [
            _latest_row(None, "r", "a", "loss @ 1", 1.0),
            _latest_row("m1", "r", "b", "loss @ 2", 2.0),
            _latest_row(None, "r", "c", "loss @ 4", 4.0),
            _latest_row(None, "r", "d", "loss", 0.5),
        ],
    ]
    for rows in cases:
        head = _latest_rows(copy.deepcopy(rows))
        reference = _reference_latest_rows(copy.deepcopy(rows))
        assert _latest_json(head) == _latest_json(reference)

    rng = random.Random(20261219)
    members = ["m-a", "m-b", None]
    runs = ["run-a", "run-b"]
    results = ["r1", "r2", "r3"]
    names = ["loss", "loss @ 0", "loss @ 1", "loss @ 2", "loss @ 2", "accuracy"]
    for _ in range(100):
        count = rng.randrange(0, 14)
        if rng.random() < 0.5:
            member_choices = [rng.choice(members) for _ in range(count)]
            member_choices.sort(key=lambda value: (value is not None, value or ""))
        else:
            member_choices = [rng.choice(members) for _ in range(count)]
        rows = [
            _latest_row(
                member_choices[index],
                rng.choice(runs),
                rng.choice(results),
                rng.choice(names),
                rng.choice([None, 0.0, 1.5, -2.0, "note", True]),
                rng.choice([True, False]),
            )
            for index in range(count)
        ]
        head = _latest_rows(copy.deepcopy(rows))
        reference = _reference_latest_rows(copy.deepcopy(rows))
        assert _latest_json(head) == _latest_json(reference)


def test_latest_routes_leave_manifest_models_unchanged_and_repeat(tmp_path: Path):
    root = make_root(tmp_path)
    loaded = load_workspace(root)
    before = {
        member_id: [
            (result.id, result.name, result.value)
            for result in item.manifest.results
        ]
        for member_id, item in loaded.members.items()
        if item.manifest is not None
    }
    outputs = []
    for _ in range(2):
        outputs.append(
            (
                matrix_data(loaded, latest=True),
                compare_data(loaded, "loss", latest=True),
                leaderboard_data(loaded, "loss", "min", latest=True),
                stats_data(loaded, "loss", latest=True),
            )
        )
        after = {
            member_id: [
                (result.id, result.name, result.value)
                for result in item.manifest.results
            ]
            for member_id, item in loaded.members.items()
            if item.manifest is not None
        }
        assert after == before
    assert outputs[0] == outputs[1]
    matrix = outputs[0][0]
    assert matrix["latest"] is True
    assert matrix["metrics"] == ["accuracy", "loss"]
    assert {row["step"] for row in outputs[0][1]["rows"]} == {10, 20}
    assert [row["value"] for row in outputs[0][2]["rows"]] == [0.4, 0.5]
    assert outputs[0][3]["metrics"][0]["name"] == "loss"


def test_latest_matrix_cli_flagmark_and_public_outputs_match(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()
    public = matrix_data(load_workspace(root), latest=True)
    for extra in (("--json",), ("--text",)):
        assert main(["matrix", str(root), "--latest", *extra]) == 0
        cli = capsys.readouterr().out
        assert flagmark_main(["workspace", "matrix", str(root), "--latest", *extra]) == 0
        flagmark = capsys.readouterr().out
        assert cli == flagmark
        if extra == ("--json",):
            assert json.loads(cli) == public
        else:
            assert cli.startswith("Metrics: accuracy, loss")
            assert "loss: 0.4 (step 20)" in cli
