"""Report impact reuses each state's closure across findings."""

from __future__ import annotations

import contextlib
import gc
import hashlib
import inspect
import io
import json
import weakref
from pathlib import Path

from runevidence import workspace_consumers
from runevidence.workspace import WORKSPACE_FILENAME, load_workspace
from runevidence.workspace_consumers import (
    _report_baseline_data,
    _report_data_core,
    report_data,
)
from runevidence.workspace_graph import (
    build_graph,
    claim_states,
    run_member_checks,
)
from runevidence.rungraph_cli import main as workspace_main

MANIFEST = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "p"},
    "runs": [{"id": "r"}],
    "artifacts": [
        {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
    ],
    "evidence": [
        {
            "id": "claim",
            "claim": "the data is intact",
            "supports": ["data"],
            "contradicts": [],
        }
    ],
}


def _make_workspace(root: Path, *, with_data: bool = False) -> Path:
    member = root / "a"
    member.mkdir(parents=True)
    manifest = json.loads(json.dumps(MANIFEST))
    if with_data:
        data = b"x"
        (member / "data.csv").write_bytes(data)
        manifest["artifacts"][0]["sha256"] = hashlib.sha256(data).hexdigest()
    (member / "runevidence.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    claims = [
        {
            "id": "w1",
            "claim": "a's claim holds",
            "supports": [{"member": "a", "id": "claim"}],
            "contradicts": [],
        }
    ]
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [{"id": "a", "path": "a"}],
        "claims": claims,
    }
    (root / WORKSPACE_FILENAME).write_text(
        json.dumps(document), encoding="utf-8"
    )
    return root


def _prepare(root: Path):
    loaded = load_workspace(root)
    graph = build_graph(loaded)
    checks = run_member_checks(loaded)
    states = claim_states(loaded, graph, checks["findings"])
    return loaded, graph, checks, states


def _run(args: list[str]) -> tuple[int, str]:
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = workspace_main(args)
    return code, stream.getvalue()


def test_repeated_findings_reuse_state_closures_and_preserve_order(
    tmp_path: Path, monkeypatch
):
    root = _make_workspace(tmp_path)
    loaded, graph, checks, states = _prepare(root)
    calls = {"count": 0}
    real_closure = workspace_consumers._claim_closure_core

    def counted(document, graph_arg, state):
        calls["count"] += 1
        return real_closure(document, graph_arg, state)

    monkeypatch.setattr(workspace_consumers, "_claim_closure_core", counted)
    data = report_data(loaded, graph, states, checks)
    assert calls["count"] == len(states) == 2
    assert data["impact"] == [
        {
            "member": "a",
            "subject": "data",
            "node": "artifact:a#data",
            "code": "missing-file",
            "claims": ["claim", "w1"],
        },
        {
            "member": "a",
            "subject": "claim",
            "node": "evidence:a#claim",
            "code": "claim-at-risk",
            "claims": ["w1"],
        },
    ]
    # A second report computes its closures again: no cross-report reuse.
    second = report_data(loaded, graph, states, checks)
    assert second["impact"] == data["impact"]
    assert calls["count"] == 4


def test_zero_work_report_makes_no_closure_calls(tmp_path: Path, monkeypatch):
    root = _make_workspace(tmp_path, with_data=True)
    loaded, graph, checks, states = _prepare(root)
    calls = {"count": 0}
    real_closure = workspace_consumers._claim_closure_core

    def counted(document, graph_arg, state):
        calls["count"] += 1
        return real_closure(document, graph_arg, state)

    monkeypatch.setattr(workspace_consumers, "_claim_closure_core", counted)
    data = report_data(loaded, graph, states, checks)
    assert data["impact"] == []
    assert calls["count"] == 0
    assert data["exit_code"] == 0


def test_closure_sets_are_released_and_do_not_escape(tmp_path: Path, monkeypatch):
    class TrackedSet(set):
        pass

    root = _make_workspace(tmp_path)
    loaded, graph, checks, states = _prepare(root)
    references = []
    real_closure = workspace_consumers._claim_closure_core

    def tracked(document, graph_arg, state):
        closure = TrackedSet(real_closure(document, graph_arg, state))
        references.append(weakref.ref(closure))
        return closure

    monkeypatch.setattr(workspace_consumers, "_claim_closure_core", tracked)
    data = report_data(loaded, graph, states, checks)
    assert len(references) == len(states)
    gc.collect()
    assert all(reference() is None for reference in references)

    def assert_no_sets(value):
        assert not isinstance(value, (set, frozenset))
        if isinstance(value, dict):
            for key, nested in value.items():
                assert_no_sets(key)
                assert_no_sets(nested)
        elif isinstance(value, list):
            for nested in value:
                assert_no_sets(nested)

    assert_no_sets(data)


def test_report_validate_and_markdown_share_impact_data(tmp_path: Path):
    root = _make_workspace(tmp_path)
    code, report_output = _run(["report", str(root), "--json"])
    assert code == 1
    report_payload = json.loads(report_output)
    assert [item["node"] for item in report_payload["impact"]] == [
        "artifact:a#data",
        "evidence:a#claim",
    ]
    assert report_payload["impact"][0]["claims"] == ["claim", "w1"]

    code, validate_output = _run(["validate", str(root), "--json"])
    assert code == 1
    validate_payload = json.loads(validate_output)
    assert validate_payload["impact"] == report_payload["impact"]
    code, validate_text = _run(["validate", str(root)])
    assert code == 1
    assert "FAIL: exit 1" in validate_text
    code, _strict_output = _run(["validate", str(root), "--strict"])
    assert code == 1

    loaded, graph, checks, states = _prepare(root)
    assert report_data(loaded, graph, states, checks)["impact"] == report_payload["impact"]

    code, report_text = _run(["report", str(root)])
    assert code == 1
    assert "artifact:a#data" in report_text
    assert "evidence:a#claim" in report_text
    assert "w1" in report_text

    code, markdown = _run(["report", str(root), "--markdown"])
    assert code == 1
    assert "artifact:a#data" in markdown
    assert "evidence:a#claim" in markdown
    assert "w1" in markdown


def test_report_and_baseline_helper_signatures_are_unchanged():
    report_params = list(inspect.signature(report_data).parameters.values())
    assert [param.name for param in report_params] == [
        "loaded",
        "graph",
        "states",
        "checks",
        "directory_artifacts",
        "baseline_root",
    ]
    assert report_params[4].kind is inspect.Parameter.KEYWORD_ONLY
    assert report_params[4].default is False
    assert report_params[5].kind is inspect.Parameter.KEYWORD_ONLY
    assert report_params[5].default is None

    baseline_params = list(
        inspect.signature(_report_baseline_data).parameters.values()
    )
    assert [param.name for param in baseline_params] == [
        "document",
        "views",
        "target_states",
        "graph",
        "states",
        "checks",
        "directory_artifacts",
        "baseline_root",
    ]
    assert baseline_params[6].kind is inspect.Parameter.KEYWORD_ONLY
    assert baseline_params[6].default is False
    assert baseline_params[7].kind is inspect.Parameter.KEYWORD_ONLY
    assert baseline_params[7].default is inspect.Parameter.empty

    assert list(inspect.signature(_report_data_core).parameters.values())[-1].name == "baseline"
