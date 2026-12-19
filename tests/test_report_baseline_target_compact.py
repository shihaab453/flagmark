"""Compact target state for report --baseline: token, parity and failure tests.

The design is ``docs/report-baseline-target-compact-rfc.md``. Default tests
pin the equality token semantics, duplicate IDs, deferred target serialization
failures, target/baseline read counters, one comparison body and direct
full-model adapters. An optional local-only base-source arm compares the head
CLI against merged main ``125949b2`` when
``RUNEVIDENCE_REPORT_TARGET_DIFF_BASE`` names a materialized base checkout.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import os
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import pytest

import runevidence.workspace_consumers as consumers_module
from runevidence.manifest import parse_manifest_source
from runevidence.models import Manifest
from runevidence.workspace import WORKSPACE_FILENAME, load_workspace
from runevidence.workspace_graph import build_graph, claim_states, run_member_checks

ROOT = Path(__file__).resolve().parents[1]
BASE_ENV = "RUNEVIDENCE_REPORT_TARGET_DIFF_BASE"
BASE_COMMIT = "125949b2651f3cd697a85fb05f6f9ef807c0507e"
CHILD = textwrap.dedent(
    """
    import sys
    import runevidence.rungraph_cli as cli_module
    raise SystemExit(cli_module.main(sys.argv[1:]))
    """
)
COUNT_CHILD = textwrap.dedent(
    """
    import json
    import os
    import sys
    from pathlib import Path

    import runevidence.manifest as manifest_module
    import runevidence.rungraph_cli as cli_module
    import runevidence.workspace as workspace_module
    import runevidence.workspace_consumers as consumers_module
    import runevidence.workspace_graph as graph_module

    counts = {
        "read": 0,
        "parse": 0,
        "documents": 0,
        "loads": 0,
        "projections": 0,
    }
    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source
    real_document = workspace_module._read_document
    real_load = workspace_module.load_workspace
    real_projection = consumers_module._projection

    def read(*args, **kwargs):
        counts["read"] += 1
        return real_read(*args, **kwargs)

    def parse(*args, **kwargs):
        counts["parse"] += 1
        return real_parse(*args, **kwargs)

    def document(*args, **kwargs):
        counts["documents"] += 1
        return real_document(*args, **kwargs)

    def load(*args, **kwargs):
        counts["loads"] += 1
        return real_load(*args, **kwargs)

    def projection(manifest):
        counts["projections"] += 1
        return real_projection(manifest)

    workspace_module.read_member_manifest = read
    graph_module.read_member_manifest = read
    manifest_module.parse_manifest_source = parse
    workspace_module._read_document = document
    workspace_module.load_workspace = load
    consumers_module._projection = projection
    code = cli_module.main(sys.argv[1:])
    Path(os.environ["RUNEVIDENCE_REPORT_TARGET_COUNTS"]).write_text(
        json.dumps({"code": code, "counts": counts}), encoding="utf-8"
    )
    raise SystemExit(code)
    """
)


# --- fixtures --------------------------------------------------------------


def _manifest_document(index: int, *, value: float = None, metadata: dict | None = None) -> dict:
    document = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r0", "name": "Run"}],
        "results": [
            {
                "id": f"loss-{index}",
                "run_id": "r0",
                "name": "R" if index % 2 else "loss",
                "value": float(index) if value is None else value,
            }
        ],
    }
    if metadata is not None:
        document["project"]["metadata"] = metadata
    return document


def _document_bytes(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _write_workspace(
    root: Path,
    entries: list[tuple[str, str]],
    documents: list[dict | bytes | str],
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    members = []
    for (member_id, relative), document in zip(entries, documents):
        folder = root / relative
        folder.mkdir(parents=True, exist_ok=True)
        if isinstance(document, dict):
            payload = _document_bytes(document)
        elif isinstance(document, str):
            payload = document.encode("utf-8")
        else:
            payload = document
        (folder / "runevidence.json").write_bytes(payload)
        members.append({"id": member_id, "path": relative})
    workspace = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": members,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(workspace))


def _pair_basic(
    root: Path,
    variant: str,
    *,
    target_value: float = None,
    baseline_value: float = None,
    target_metadata: dict | None = None,
    baseline_metadata: dict | None = None,
) -> None:
    entries = [(f"m{index}", f"m{index}") for index in range(4)]
    if variant == "identical":
        documents = [_manifest_document(index, value=target_value, metadata=target_metadata) for index in range(4)]
        baseline_docs = [_manifest_document(index, value=baseline_value, metadata=baseline_metadata) for index in range(4)]
    elif variant == "changed":
        documents = [_manifest_document(index) for index in range(4)]
        baseline_docs = [_manifest_document(index) for index in range(4)]
        baseline_docs[0]["results"][0]["value"] = 99.0
    elif variant == "re-keyed":
        documents = [_manifest_document(index) for index in range(4)]
        baseline_docs = [_manifest_document(index) for index in range(4)]
        entries_base = [("m0", "m0"), ("m1", "m1"), ("m2", "m2"), ("m3", "m3")]
        entries_base[0] = ("old0", "m0")
    elif variant == "re-pathed":
        documents = [_manifest_document(index) for index in range(4)]
        baseline_docs = [_manifest_document(index) for index in range(4)]
    elif variant == "baseline-missing":
        documents = [_manifest_document(index) for index in range(4)]
        baseline_docs = [_manifest_document(index) for index in range(4)]
    else:
        raise AssertionError(variant)
    _write_workspace(root, entries, documents)
    if variant == "re-keyed":
        base_entries = [("old0", "m0"), ("m1", "m1"), ("m2", "m2"), ("m3", "m3")]
    elif variant == "re-pathed":
        base_entries = [("m0", "other0"), ("m1", "m1"), ("m2", "m2"), ("m3", "m3")]
    else:
        base_entries = entries
    if variant == "baseline-missing":
        baseline_docs[1] = "{not json"
    _write_workspace(root / "baseline", base_entries, baseline_docs)


def _edge(root: Path, variant: str) -> None:
    base = root / "baseline"
    if variant == "added":
        _write_workspace(root, [("m0", "a")], [_manifest_document(0)])
        _write_workspace(base, [], [])
    elif variant == "removed":
        _write_workspace(root, [("m0", "a")], [_manifest_document(0)])
        _write_workspace(
            base,
            [(f"b{index}", f"b{index}") for index in range(4)],
            [_manifest_document(index) for index in range(4)],
        )
    elif variant == "target-invalid":
        _write_workspace(root, [("m0", "a")], ["{not json"])
        _write_workspace(base, [("m0", "a")], [_manifest_document(2)])
    elif variant == "two-to-one":
        _write_workspace(
            root,
            [("m0", "a"), ("x0", "b")],
            [_manifest_document(0), _manifest_document(1)],
        )
        _write_workspace(base, [("m0", "b")], [_manifest_document(0)])
    elif variant == "format-only":
        _write_workspace(
            root,
            [("m0", "a")],
            [_manifest_document(0, metadata={"b": 1, "a": True})],
        )
        _write_workspace(
            base,
            [("m0", "a")],
            [_manifest_document(0, metadata={"a": 1, "b": 1.0})],
        )
    elif variant == "metadata-change":
        _write_workspace(root, [("m0", "a")], [_manifest_document(0, metadata={"a": 1})])
        _write_workspace(base, [("m0", "a")], [_manifest_document(0, metadata={"a": 2})])
    elif variant == "document-error":
        _write_workspace(root, [("m0", "a")], [_manifest_document(0)])
        base.mkdir()
        (base / WORKSPACE_FILENAME).write_bytes(b"{not json")
    elif variant == "absent":
        _write_workspace(root, [("m0", "a")], [_manifest_document(0)])
    elif variant == "four-object":
        document = _manifest_document(0)
        document["evidence"] = [
            {"id": "e0", "claim": "loss is low", "supports": ["loss-0", "r0"]}
        ]
        _write_workspace(root, [("m0", "a")], [document])
        _write_workspace(base, [("m0", "a")], [document])
    else:
        raise AssertionError(variant)


def _deep_metadata(depth: int = 300) -> dict:
    nested = {"x": 1}
    for _ in range(depth):
        nested = {"n": nested}
    return nested


def _deep_document() -> dict:
    return _manifest_document(0, metadata=_deep_metadata())


def _deep_pair(root: Path, variant: str) -> None:
    base = root / "baseline"
    if variant == "added":
        _write_workspace(root, [("m0", "a")], [_deep_document()])
        _write_workspace(base, [], [])
    elif variant == "absent":
        _write_workspace(root, [("m0", "a")], [_deep_document()])
    elif variant == "matched":
        _write_workspace(root, [("m0", "a")], [_deep_document()])
        _write_workspace(base, [("m0", "a")], [_deep_document()])
    elif variant == "reversed":
        _write_workspace(
            root,
            [("m0", "a"), ("m1", "b")],
            [_deep_document(), _manifest_document(1)],
        )
        _write_workspace(
            base,
            [("m1", "b"), ("m0", "a")],
            [_manifest_document(1), _deep_document()],
        )
    elif variant == "missing":
        _write_workspace(root, [("m0", "a")], [_deep_document()])
        _write_workspace(base, [("m0", "a")], ["{not json"])
    else:
        raise AssertionError(variant)


def _duplicate_document(second_value: float) -> dict:
    document = _manifest_document(0)
    document["results"] = [
        {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
        {"id": "dupe", "run_id": "r0", "name": "b", "value": second_value},
    ]
    return document


def _duplicate_fixture(root: Path) -> None:
    _write_workspace(root, [("m0", "a")], [_duplicate_document(2.0)])
    _write_workspace(root / "baseline", [("m0", "a")], [_duplicate_document(2.0)])


def _nan_fixture(root: Path) -> None:
    document = _manifest_document(0, value=float("nan"))
    _write_workspace(root, [("m0", "a")], [document])
    _write_workspace(root / "baseline", [("m0", "a")], [_manifest_document(0, value=float("nan"))])


def _surrogate_fixture(root: Path, variant: str) -> None:
    if variant == "same":
        target_metadata = {"s": "\ud800"}
        baseline_metadata = {"s": "\ud800"}
    elif variant == "change":
        target_metadata = {"s": "\ud800"}
        baseline_metadata = {"s": "\ud801"}
    else:
        raise AssertionError(variant)
    _write_workspace(
        root,
        [("m0", "a")],
        [_manifest_document(0, metadata=target_metadata)],
    )
    _write_workspace(
        root / "baseline",
        [("m0", "a")],
        [_manifest_document(0, metadata=baseline_metadata)],
    )


# --- child runners ---------------------------------------------------------


def _environment(source_root: Path) -> dict[str, str]:
    existing = os.environ.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(source_root / "tests"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
    ]
    if existing:
        parts.append(existing)
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def _invoke(arguments: list[str], source_root: Path = ROOT):
    return subprocess.run(
        [sys.executable, "-c", CHILD, *arguments],
        cwd=str(source_root),
        env=_environment(source_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def _count_invoke(arguments: list[str], count_path: Path):
    environment = _environment(ROOT)
    environment["RUNEVIDENCE_REPORT_TARGET_COUNTS"] = str(count_path)
    completed = subprocess.run(
        [sys.executable, "-c", COUNT_CHILD, *arguments],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    counts = json.loads(count_path.read_text(encoding="utf-8"))
    return completed, counts


@pytest.fixture(scope="session")
def base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm is optional locally")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    if (root / ".git").exists():
        resolved = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        assert resolved.returncode == 0, resolved.stderr
        assert resolved.stdout.strip() == BASE_COMMIT, resolved.stdout
    else:
        assert (root / "src" / "runevidence" / "rungraph_cli.py").is_file()
    return root.resolve()


# --- equality token --------------------------------------------------------


def test_token_equality_follows_python_dump_equality():
    token = consumers_module._equality_token
    assert token(True) == token(1) == token(1.0)
    assert token(False) == token(0) == token(0.0) == token(-0.0)
    assert token(2**53 + 1) != token(float(2**53))
    assert token({"a": 1, "b": 2}) == token({"b": 2, "a": 1})
    assert token([1, 2]) != token([2, 1])
    assert token({"nested": [{"x": 1.0}]}) == token({"nested": [{"x": True}]})
    assert token(None) != token(0)
    assert token("1") != token(1)
    nan = float("nan")
    assert token(nan) != token(nan)
    assert math.isnan(nan)


def test_target_state_uses_actual_manifest_dump_semantics():
    def state_for(value):
        document = _manifest_document(0, value=value)
        manifest = Manifest.model_validate(document)
        dumped = manifest.results[0].model_dump(mode="json")["value"]
        state = consumers_module._target_state(manifest)
        assert state.error is None
        return state.tokens[("result", "loss-0")], dumped

    equal, _ = state_for(1.0)
    assert state_for(1)[0] == equal
    assert state_for(True)[0] == equal
    zero, _ = state_for(0.0)
    assert state_for(-0.0)[0] == zero
    exact, _ = state_for(2**53 + 1)
    rounded, _ = state_for(float(2**53))
    assert exact != rounded
    nan_one, dumped_one = state_for(float("nan"))
    nan_two, dumped_two = state_for(float("nan"))
    if dumped_one is None and dumped_two is None:
        assert nan_one == nan_two
    else:
        assert nan_one != nan_two


def test_token_map_keeps_first_key_position_and_last_value():
    rows = [
        {"kind": "result", "id": "dupe", "data": {"value": 1}},
        {"kind": "result", "id": "dupe", "data": {"value": 2}},
        {"kind": "project", "id": "p", "data": {"id": "p"}},
    ]
    tokens = consumers_module._token_map(rows)
    assert list(tokens) == [("result", "dupe"), ("project", "p")]
    assert tokens[("result", "dupe")] == consumers_module._equality_token({"value": 2})


def test_token_tags_separate_tuples_from_lists_and_surrogates():
    token = consumers_module._equality_token
    assert token((1,)) != token([1])
    assert token((1, 2)) == token((1, 2))
    assert token("\ud800") != token("\ud801")
    assert token({"\ud800": 1}) == token({"\ud800": 1})


def test_shared_parser_nan_token_and_parsed_source_parity(tmp_path: Path):
    root = tmp_path / "fixture"
    _nan_fixture(root)
    result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    payload = json.loads(result.stdout)
    member = payload["baseline"]["members"][0]
    assert member["status"] == "unchanged"
    assert member["changed"] == member["added"] == member["removed"] == []
    source = (root / "a" / "runevidence.json").read_bytes()
    parsed = parse_manifest_source(root / "a" / "runevidence.json", source)
    dumped = parsed.manifest.results[0].model_dump(mode="json")["value"]
    assert math.isnan(dumped)
    assert dumped is math.nan
    token = consumers_module._equality_token(dumped)
    assert token == consumers_module._equality_token(math.nan)
    assert token != consumers_module._equality_token(float("nan"))


def test_lone_surrogate_metadata_parity(tmp_path: Path):
    for variant in ("same", "change"):
        root = tmp_path / variant / "fixture"
        _surrogate_fixture(root, variant)
        result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
        assert result.returncode == 0, (variant, result.stderr)
        assert result.stderr == b""
        payload = json.loads(result.stdout)
        member = payload["baseline"]["members"][0]
        assert member["status"] == "unchanged", variant
        if variant == "same":
            assert member["changed"] == []
        else:
            assert member["changed"] == [["project", "p"]], variant


def _nested_document(depth: int, kind: str) -> dict:
    node: object = {"x": 1}
    if kind == "dict":
        for _ in range(depth):
            node = {"n": node}
    else:
        for _ in range(depth):
            node = [node]
    return _manifest_document(0, metadata={"n": node})


def test_canonicalizer_handles_deepest_dump_depth():
    for kind in ("dict", "list"):
        low, high, best = 1, 300, 0
        while low <= high:
            middle = (low + high) // 2
            try:
                manifest = Manifest.model_validate(_nested_document(middle, kind))
                consumers_module._projection(manifest)
            except ValueError:
                high = middle - 1
            else:
                best = middle
                low = middle + 1
        assert best >= 100, (kind, best)
        manifest = Manifest.model_validate(_nested_document(best, kind))
        state = consumers_module._target_state(manifest)
        assert state.error is None, (kind, best, state.error)
        assert state.tokens
        with pytest.raises(ValueError):
            deeper = Manifest.model_validate(_nested_document(best + 1, kind))
            consumers_module._projection(deeper)


class _DummyPath:
    pass


def _parsed_for_equality(document: dict):
    import tempfile

    data = json.dumps(document, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return parse_manifest_source(Path("member.json"), data).manifest


def test_token_equality_matches_dict_equality_over_parsed_manifests():
    values = (
        1, 1.0, True, 0.0, -0.0, 2**53, 2**53 + 1, float("nan"),
    )
    metadata_cases = (
        {"a": 1, "b": True},
        {"b": 1.0, "a": 1},
        {"a": [1, 2]},
        {"a": [2, 1]},
        {"s": "\ud800"},
        {"s": "\ud801"},
    )
    documents = []
    for value in values:
        for metadata in metadata_cases:
            document = _manifest_document(0, value=value, metadata=metadata)
            documents.append(document)
    parsed = [_parsed_for_equality(document) for document in documents]
    snapshots = []
    for manifest in parsed:
        rows = consumers_module._projection(manifest)
        snapshots.append({(row["kind"], row["id"]): row["data"] for row in rows})
    token = consumers_module._equality_token
    for left in snapshots:
        for right in snapshots:
            for key in left.keys() | right.keys():
                equal = left.get(key) == right.get(key)
                same_token = token(left.get(key)) == token(right.get(key))
                assert equal == same_token, (left.get(key), right.get(key))


# --- deferred target failure and parity -----------------------------------


def test_added_and_absent_deep_targets_do_not_raise(tmp_path: Path):
    for variant in ("added", "absent"):
        root = tmp_path / variant / "fixture"
        _deep_pair(root, variant)
        result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
        assert result.returncode == 0, (variant, result.stderr)
        assert result.stderr == b"", variant
        payload = json.loads(result.stdout)
        status = payload["baseline"]["members"][0]["status"]
        assert status == "added", variant


@pytest.mark.parametrize("variant", ["matched", "reversed", "missing"])
def test_matched_deep_target_raises_at_comparison_point(tmp_path: Path, variant: str):
    root = tmp_path / variant / "fixture"
    _deep_pair(root, variant)
    result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
    assert result.returncode == 1
    assert result.stdout == b""
    lines = result.stderr.decode("utf-8").splitlines()
    assert lines[-1].startswith("ValueError:")
    assert "depth exceeded" in lines[-1]
    assert b"rungraph-error" not in result.stderr


def test_target_state_detaches_exception_traceback():
    manifest = Manifest.model_validate(_deep_document())
    state = consumers_module._target_state(manifest)
    assert state.exists is True
    assert state.tokens is None
    assert state.error is not None
    assert state.error.__traceback__ is None
    assert state.error.__context__ is None
    assert state.error.__cause__ is None


def test_duplicate_ids_match_between_cli_and_direct_adapter(tmp_path: Path):
    root = tmp_path / "fixture"
    _duplicate_fixture(root)
    result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
    assert result.returncode == 1, result.stderr
    assert result.stderr == b""
    payload = json.loads(result.stdout)
    member = payload["baseline"]["members"][0]
    assert member["status"] == "unchanged"
    assert member["added"] == member["removed"] == member["changed"] == []
    loaded = load_workspace(root)
    direct = consumers_module.baseline_diff(loaded, root / "baseline")
    assert direct == payload["baseline"]


# --- read/parse/projection counters and adapters ---------------------------


def test_counters_and_no_full_model_target_load(tmp_path: Path):
    root = tmp_path / "fixture"
    _pair_basic(root, "identical")
    completed, result = _count_invoke(
        ["report", str(root), "--json", "--baseline", str(root / "baseline")],
        tmp_path / "counts.json",
    )
    assert completed.returncode == 0, completed.stderr
    counts = result["counts"]
    assert counts == {
        "read": 12,
        "parse": 12,
        "documents": 2,
        "loads": 0,
        "projections": 8,
    }


def test_direct_report_data_adapter_matches_compact_cli(tmp_path: Path):
    root = tmp_path / "fixture"
    _pair_basic(root, "re-keyed")
    result = _invoke(["report", str(root), "--json", "--baseline", str(root / "baseline")])
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    loaded = load_workspace(root)
    graph = build_graph(loaded)
    checks = run_member_checks(loaded)
    states = claim_states(loaded, graph, checks["findings"], checks.get("failed", frozenset()))
    direct = consumers_module.report_data(
        loaded,
        graph,
        states,
        checks,
        baseline_root=root / "baseline",
    )
    assert direct == payload
    assert list(inspect.signature(consumers_module.report_data).parameters) == [
        "loaded",
        "graph",
        "states",
        "checks",
        "directory_artifacts",
        "baseline_root",
    ]
    assert list(inspect.signature(consumers_module.baseline_diff).parameters) == [
        "loaded",
        "baseline_root",
    ]


def test_nonbaseline_report_does_not_collect_target_state(tmp_path: Path):
    root = tmp_path / "fixture"
    _pair_basic(root, "identical")
    completed, result = _count_invoke(
        ["report", str(root), "--json"],
        tmp_path / "counts.json",
    )
    assert completed.returncode == 0, completed.stderr
    assert result["counts"]["projections"] == 0
    assert result["counts"]["loads"] == 0




GOLDEN = (
    ("basic-identical", lambda r: _pair_basic(r, "identical"), ["--json"], 0, 1880, "58bf11f771089a9d72905c40267e288fe1579cd60375a51799f9c2e898435971"),
    ("basic-text", lambda r: _pair_basic(r, "identical"), [], 0, 293, "48879ca52cc43f5f65344d5de941ef7bf2c88075bc8a4a250d0e5a2b304fa797"),
    ("basic-markdown", lambda r: _pair_basic(r, "identical"), ["--markdown"], 0, 472, "96aac5ed1e5b138c91d0985b245f85ec9caa3dbf8b34de86e6d9c2293eeb293e"),
    ("basic-strict", lambda r: _pair_basic(r, "identical"), ["--json", "--strict"], 0, 1880, "58bf11f771089a9d72905c40267e288fe1579cd60375a51799f9c2e898435971"),
    ("edge-added", lambda r: _edge(r, "added"), ["--json"], 0, 683, "089a04ced02215b1d7f63f1bad404f974f58951f75c432996e58a57e9de55f59"),
    ("edge-four-object", lambda r: _edge(r, "four-object"), ["--json"], 0, 945, "7b3c1c1a09cd5a8eb7e011c8f327d2de19257206869c27f0781b59d10826ab8c"),
    ("duplicate", _duplicate_fixture, ["--json"], 1, 1007, "7518345f684f909ea8d6d885174c1af9edcacb86dc700cf435c5a2e8fbb88784"),
)


def _lf(data: bytes, windows: bool | None = None) -> bytes:
    if windows is None:
        windows = os.name == "nt"
    if windows:
        return data.replace(b"\r\n", b"\n")
    assert b"\r" not in data, "POSIX output must not contain CR"
    return data


@pytest.mark.parametrize(
    "name,builder,options,expected_code,expected_bytes,expected_sha",
    GOLDEN,
    ids=[item[0] for item in GOLDEN],
)
def test_report_baseline_golden_bytes_and_sha(
    tmp_path: Path, name: str, builder, options: list[str], expected_code: int, expected_bytes: int, expected_sha: str
):
    root = tmp_path / "fixture"
    builder(root)
    result = _invoke(["report", str(root), *options, "--baseline", str(root / "baseline")])
    assert result.returncode == expected_code, (name, result.stderr)
    assert result.stderr == b"", (name, result.stderr)
    output = _lf(result.stdout)
    if name == "basic-text":
        output = output.replace(str(root / "baseline").encode(), b"<baseline>")
    assert len(output) == expected_bytes, name
    assert hashlib.sha256(output).hexdigest() == expected_sha, name


# --- optional base differential -------------------------------------------



RAW_CASES = (
    ("basic-identical", lambda r: _pair_basic(r, "identical"), ["--json"]),
    ("basic-changed", lambda r: _pair_basic(r, "changed"), ["--json"]),
    ("basic-re-keyed", lambda r: _pair_basic(r, "re-keyed"), ["--json"]),
    ("basic-re-pathed", lambda r: _pair_basic(r, "re-pathed"), ["--json"]),
    ("basic-baseline-missing", lambda r: _pair_basic(r, "baseline-missing"), ["--json"]),
    ("basic-text", lambda r: _pair_basic(r, "identical"), []),
    ("basic-markdown", lambda r: _pair_basic(r, "identical"), ["--markdown"]),
    ("basic-strict", lambda r: _pair_basic(r, "identical"), ["--json", "--strict"]),
    ("basic-dir-on", lambda r: _pair_basic(r, "identical"), ["--json", "--directory-artifacts"]),
    ("edge-added", lambda r: _edge(r, "added"), ["--json"]),
    ("edge-removed", lambda r: _edge(r, "removed"), ["--json"]),
    ("edge-target-invalid", lambda r: _edge(r, "target-invalid"), ["--json"]),
    ("edge-two-to-one", lambda r: _edge(r, "two-to-one"), ["--json"]),
    ("edge-format-only", lambda r: _edge(r, "format-only"), ["--json"]),
    ("edge-metadata-change", lambda r: _edge(r, "metadata-change"), ["--json"]),
    ("edge-document-error", lambda r: _edge(r, "document-error"), ["--json"]),
    ("edge-absent", lambda r: _edge(r, "absent"), ["--json"]),
    ("edge-four-object", lambda r: _edge(r, "four-object"), ["--json"]),
    ("duplicate", _duplicate_fixture, ["--json"]),
    ("nan", _nan_fixture, ["--json"]),
    ("surrogate-same", lambda r: _surrogate_fixture(r, "same"), ["--json"]),
    ("surrogate-change", lambda r: _surrogate_fixture(r, "change"), ["--json"]),
    ("deep-added", lambda r: _deep_pair(r, "added"), ["--json"]),
    ("deep-absent", lambda r: _deep_pair(r, "absent"), ["--json"]),
)


@pytest.mark.parametrize(
    "name,builder,options",
    RAW_CASES,
    ids=[item[0] for item in RAW_CASES],
)
def test_raw_report_baseline_matches_base_125949b2(
    tmp_path: Path, base_root: Path, name: str, builder, options: list[str]
):
    root = tmp_path / "fixture"
    builder(root)
    arguments = ["report", str(root), *options, "--baseline", str(root / "baseline")]
    head = _invoke(arguments)
    base = _invoke(arguments, source_root=base_root)
    assert head.returncode == base.returncode, (name, head.stderr, base.stderr)
    assert head.stdout == base.stdout, name
    assert head.stderr == base.stderr, name


@pytest.mark.parametrize("variant", ["matched", "reversed", "missing"])
def test_failure_order_matches_base_observable_outcome(
    tmp_path: Path, base_root: Path, variant: str
):
    root = tmp_path / variant / "fixture"
    _deep_pair(root, variant)
    arguments = ["report", str(root), "--json", "--baseline", str(root / "baseline")]
    head = _invoke(arguments)
    base = _invoke(arguments, source_root=base_root)
    assert head.returncode == base.returncode == 1
    assert head.stdout == base.stdout == b""
    assert head.stderr.decode("utf-8").splitlines()[-1] == base.stderr.decode("utf-8").splitlines()[-1]
    assert b"rungraph-error" not in head.stderr
