"""Compact graph and claim-view retention for single-pass ``graph --detail``.

The design is ``docs/graph-detail-compact-state-rfc.md``. The default suite
pins the slotted shared graph records, the compact claim-view selection and
golden raw output bytes. An optional local-only base-source arm compares the
head CLI against ``f7c58915`` when ``RUNEVIDENCE_GRAPH_COMPACT_DIFF_BASE``
names a materialized base checkout; CI does not set that variable and the
default ``c699c12`` differential plus golden values remain the delivery proof.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import subprocess
import sys
import textwrap
import types
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

import runevidence.workspace_consumers as consumers_module
import runevidence.workspace_graph as graph_module
from runevidence.workspace import WORKSPACE_FILENAME, _load_workspace_core
from runevidence.workspace_graph import Edge, Graph, Node

ROOT = Path(__file__).resolve().parents[1]
BASE_ENV = "RUNEVIDENCE_GRAPH_COMPACT_DIFF_BASE"
BASE_COMMIT = "f7c589156f57cc800a6859453e46701d31c75efd"
CHILD = textwrap.dedent(
    """
    import sys

    import runevidence.rungraph_cli as cli_module

    raise SystemExit(cli_module.main(sys.argv[1:]))
    """
)


def _lf(data: bytes, windows: bool | None = None) -> bytes:
    """Normalize Windows text-layer CRLF; reject raw CR on POSIX."""
    if windows is None:
        windows = os.name == "nt"
    if windows:
        return data.replace(b"\r\n", b"\n")
    assert b"\r" not in data, "POSIX output must not contain CR"
    return data


# --- fixtures --------------------------------------------------------------


def _manifest_document(index: int) -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r0", "name": "Run"}],
        "results": [
            {
                "id": f"loss-{index}",
                "run_id": "r0",
                "name": "loss",
                "value": float(index),
            }
        ],
    }


def _document_bytes(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def _write_workspace(
    root: Path,
    entries: list[dict],
    documents: list[dict | bytes | str],
    *,
    claims: list[dict] | None = None,
    relationships: list[dict] | None = None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    members = []
    for entry, document in zip(entries, documents):
        folder = root / entry["path"]
        folder.mkdir(parents=True, exist_ok=True)
        if isinstance(document, dict):
            payload = _document_bytes(document)
        elif isinstance(document, str):
            payload = document.encode("utf-8")
        else:
            payload = document
        (folder / "runevidence.json").write_bytes(payload)
        members.append({"id": entry["id"], "path": entry["path"]})
    workspace: dict = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": members,
    }
    if claims is not None:
        workspace["claims"] = claims
    if relationships is not None:
        workspace["relationships"] = relationships
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(workspace))


def _linear_entries(count: int) -> list[dict]:
    return [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(count)
    ]


def _basic(root: Path) -> None:
    _write_workspace(
        root,
        _linear_entries(6),
        [_manifest_document(index) for index in range(6)],
    )


def _claims_rich(root: Path) -> None:
    entries = _linear_entries(4)
    documents: list = [
        _manifest_document(0),
        "{not json",
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r0", "name": "Run"}],
            "results": [
                {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
                {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
            ],
        },
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "results": [],
        },
    ]
    claims = [
        {
            "id": "c1",
            "claim": "chain one",
            "supports": [
                {"member": "m00000", "id": "loss-0"},
                {"member": "m00000", "id": "r0"},
                {"member": "m00001", "id": "x"},
                {"member": "m00002", "id": "dupe"},
                {"member": "ghost", "id": "x"},
                {"claim": "c2"},
            ],
            "contradicts": [{"claim": "c3"}, {"member": "m00000", "id": "r0"}],
        },
        {"id": "c2", "claim": "chain two", "supports": [{"claim": "c1"}]},
        {"id": "c3", "claim": "unknown", "supports": [{"claim": "nope"}]},
        {
            "id": "c4",
            "claim": "empty member",
            "supports": [{"member": "m00003", "id": "x"}],
        },
    ]
    relationships = [
        {
            "id": "rel1",
            "type": "derived_from",
            "source": {"claim": "c1"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
        {
            "id": "rel2",
            "type": "derived_from",
            "source": {"member": "m00001", "id": "x"},
            "target": {"claim": "c2"},
        },
        {
            "id": "rel3",
            "type": "derived_from",
            "source": {"member": "m00002", "id": "dupe"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
        {
            "id": "rel4",
            "type": "derived_from",
            "source": {"member": "ghost", "id": "x"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
    ]
    _write_workspace(root, entries, documents, claims=claims, relationships=relationships)


def _failed_duplicate(root: Path) -> None:
    entries = _linear_entries(5)
    documents: list = [
        _manifest_document(0),
        "{not json",
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r0", "name": "Run"}],
            "results": [
                {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
                {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
            ],
        },
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "results": [],
        },
        _manifest_document(4),
    ]
    _write_workspace(root, entries, documents)


def _retention_fixture(root: Path) -> None:
    """Claim-only, unreferenced, failed, duplicate, source-only and target-only.

    m00000 is readable and named only by a claim; m00001 is unreferenced;
    m00002 fails parse and is named by a claim; m00003 is ambiguous and named
    by a claim; m00004 is readable and named only by ``relationship.source``;
    m00005 is readable and named only by ``relationship.target``.
    """
    entries = _linear_entries(6)
    documents: list = [
        _manifest_document(0),
        _manifest_document(1),
        "{not json",
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r0", "name": "Run"}],
            "results": [
                {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
                {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
            ],
        },
        _manifest_document(4),
        _manifest_document(5),
    ]
    claims = [
        {
            "id": "c1",
            "claim": "one",
            "supports": [
                {"member": "m00000", "id": "loss-0"},
                {"member": "m00002", "id": "x"},
            ],
            "contradicts": [{"member": "m00003", "id": "dupe"}],
        },
        {"id": "c2", "claim": "two", "supports": [{"claim": "c1"}]},
    ]
    relationships = [
        {
            "id": "rel1",
            "type": "derived_from",
            "source": {"member": "m00004", "id": "loss-4"},
            "target": {"claim": "c1"},
        },
        {
            "id": "rel2",
            "type": "derived_from",
            "source": {"claim": "c1"},
            "target": {"member": "m00005", "id": "loss-5"},
        },
        {
            "id": "rel3",
            "type": "derived_from",
            "source": {"claim": "c1"},
            "target": {"claim": "c2"},
        },
    ]
    _write_workspace(
        root, entries, documents, claims=claims, relationships=relationships
    )


# --- child invocation ------------------------------------------------------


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
        timeout=180,
        check=False,
    )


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


# --- shared records and view selection -------------------------------------


def test_the_shared_graph_records_keep_fields_and_drop_instance_dicts():
    expected = {
        Node: ["id", "kind", "member", "local", "status", "label"],
        Edge: ["source", "target", "relation", "origin"],
        Graph: [
            "nodes",
            "edges",
            "context",
            "cycles",
            "unresolved",
            "invalid_edges",
            "ambiguous_members",
        ],
    }
    for cls, fields in expected.items():
        assert cls.__slots__ == tuple(fields)
        assert "__dict__" not in cls.__dict__
        assert [field.name for field in cls.__dataclass_fields__.values()] == fields
        instance = cls(*(["x"] * len(fields))) if cls is not Graph else cls()
        assert not hasattr(instance, "__dict__")


def test_shared_records_keep_frozen_defaults_mutability_and_outgoing():
    node = Node("member:m", "member", "m", None)
    assert (node.status, node.label) == ("recorded", "")
    with pytest.raises(FrozenInstanceError):
        node.status = "unresolved"
    edge = Edge("a", "b", "supports", "inline")
    with pytest.raises(FrozenInstanceError):
        edge.origin = "workspace"
    graph = Graph()
    fresh = Graph()
    assert graph.nodes == {}
    assert graph.edges == []
    assert graph.context == []
    assert graph.cycles == []
    assert graph.unresolved == []
    assert graph.invalid_edges == []
    assert graph.ambiguous_members == set()
    for field in (
        "nodes",
        "edges",
        "context",
        "cycles",
        "unresolved",
        "invalid_edges",
        "ambiguous_members",
    ):
        assert getattr(graph, field) is not getattr(fresh, field), field
    graph.nodes[node.id] = node
    graph.edges.append(edge)
    graph.cycles.append(["a", "b"])
    assert graph.cycles == [["a", "b"]]
    assert graph.outgoing() == {"a": [edge]}


def test_the_detail_claim_view_has_only_readable_and_objects_slots():
    view = consumers_module._DetailClaimView(True, (("x", "result"),))
    assert consumers_module._DetailClaimView.__slots__ == ("readable", "objects")
    assert not hasattr(view, "__dict__")
    assert view.readable is True
    assert view.objects == (("x", "result"),)
    with pytest.raises(AttributeError):
        view.member_id = "m00000"


def test_claim_view_keeps_objects_only_for_readable_referenced_members():
    reference = (("p", "project"), ("loss", "result"))
    readable = types.SimpleNamespace(
        member_id="m00000",
        readable=True,
        duplicates=frozenset(),
        objects=reference,
    )
    kept = consumers_module._claim_view(readable, {"m00000"})
    assert kept.readable is True
    assert kept.objects is reference

    for view, referenced in (
        (readable, set()),
        (
            types.SimpleNamespace(
                member_id="m00000",
                readable=True,
                duplicates=frozenset({"dupe"}),
                objects=reference,
            ),
            {"m00000"},
        ),
        (
            types.SimpleNamespace(
                member_id="m00000",
                readable=None,
                duplicates=frozenset(),
                objects=(),
            ),
            {"m00000"},
        ),
    ):
        compact = consumers_module._claim_view(view, referenced)
        assert compact.readable is view.readable
        assert compact.objects == ()


def test_referenced_member_ids_collects_claim_and_relationship_refs(tmp_path: Path):
    root = tmp_path / "fixture"
    _retention_fixture(root)
    _root, _path, document, _members = _load_workspace_core(root)
    assert consumers_module._referenced_member_ids(document) == {
        "m00000",
        "m00002",
        "m00003",
        "m00004",
        "m00005",
    }


def test_the_detail_body_passes_compact_views_to_the_claim_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "fixture"
    _retention_fixture(root)
    _root, _path, document, members = _load_workspace_core(root)
    captured = {}
    real = consumers_module._build_claim_block

    def wrapped(graph, document_arg, views):
        captured["types"] = {key: type(value) for key, value in views.items()}
        captured["readable"] = {
            key: value.readable for key, value in views.items()
        }
        captured["objects"] = {key: value.objects for key, value in views.items()}
        return real(graph, document_arg, views)

    monkeypatch.setattr(consumers_module, "_build_claim_block", wrapped)
    output = []

    class Sink:
        def write(self, text: str) -> None:
            output.append(text)

    graph = consumers_module._graph_detail_body(root, document, members, Sink())
    assert captured["types"] == {
        "m00000": consumers_module._DetailClaimView,
        "m00001": consumers_module._DetailClaimView,
        "m00002": consumers_module._DetailClaimView,
        "m00003": consumers_module._DetailClaimView,
        "m00004": consumers_module._DetailClaimView,
        "m00005": consumers_module._DetailClaimView,
    }
    assert captured["readable"] == {
        "m00000": True,
        "m00001": True,
        "m00002": None,
        "m00003": True,
        "m00004": True,
        "m00005": True,
    }
    assert captured["objects"]["m00000"]
    assert captured["objects"]["m00001"] == ()
    assert captured["objects"]["m00002"] == ()
    assert captured["objects"]["m00003"] == ()
    assert captured["objects"]["m00004"]
    assert captured["objects"]["m00005"]
    assert "claim:study#c1" in graph.nodes
    assert any(key.startswith("unresolved:m00002#") for key in graph.nodes)
    assert any(key.startswith("unresolved:m00003#") for key in graph.nodes)
    assert not any(key.startswith("unresolved:m00004#") for key in graph.nodes)
    assert not any(key.startswith("unresolved:m00005#") for key in graph.nodes)
    assert output


def test_structural_pins_for_compact_view_retention():
    source = textwrap.dedent(inspect.getsource(consumers_module._graph_detail_body))
    tree = ast.parse(source)
    stores = []
    for item in ast.walk(tree):
        if isinstance(item, ast.Assign):
            for target in item.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "views"
                ):
                    stores.append(item.value)
    assert len(stores) == 1
    store = stores[0]
    assert isinstance(store, ast.Call)
    assert isinstance(store.func, ast.Name)
    assert store.func.id == "_claim_view"
    assert [ast.unparse(argument) for argument in store.args] == [
        "view",
        "referenced",
    ]

    graph_source = Path(graph_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(graph_source)
    readers = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in {
            "_build_claim_block",
            "_claim_ref",
            "_claim_ref_target",
        }:
            attributes = set()
            for item in ast.walk(node):
                if (
                    isinstance(item, ast.Attribute)
                    and isinstance(item.value, ast.Subscript)
                    and isinstance(item.value.value, ast.Name)
                    and item.value.value.id == "views"
                ):
                    attributes.add(item.attr)
            readers[node.name] = attributes
    assert readers == {
        "_build_claim_block": set(),
        "_claim_ref": set(),
        "_claim_ref_target": {"readable", "objects"},
    }


# --- golden output and optional base differential --------------------------


GOLDEN = (
    ("basic6", _basic, ["--detail"], 0, 9_842, "7bddf47d525854755bece552c5f4b892e8a6f5e460dbd76c347492e9d205639f"),
    (
        "claims-rich",
        _claims_rich,
        ["--detail"],
        0,
        8_091,
        "4a66abbe75088e63f61cdf2c9577708e4b7c4d66aefed29958c0b72f7b19658e",
    ),
    (
        "claims-fail",
        _claims_rich,
        ["--detail", "--fail-on-unresolved"],
        1,
        8_091,
        "108437aaaf1b3fba1aeb3689559a7deaf417de1832471d935bd307ebbbd7b0c9",
    ),
    (
        "failed-duplicate",
        _failed_duplicate,
        ["--detail"],
        0,
        4_250,
        "ee79f09a8055a418a47f7c019aaa64d06987851593964d81dcc2ee9f8d3de979",
    ),
)


@pytest.mark.parametrize(
    "name,builder,options,expected_code,expected_bytes,expected_sha",
    GOLDEN,
    ids=[item[0] for item in GOLDEN],
)
def test_detail_golden_bytes_and_sha_match(
    tmp_path: Path,
    name: str,
    builder,
    options: list[str],
    expected_code: int,
    expected_bytes: int,
    expected_sha: str,
):
    root = tmp_path / "fixture"
    builder(root)
    result = _invoke(["graph", str(root), *options])
    assert result.returncode == expected_code, (name, result.stderr)
    assert result.stderr == b"", (name, result.stderr)
    output = _lf(result.stdout)
    assert len(output) == expected_bytes, name
    assert hashlib.sha256(output).hexdigest() == expected_sha, name


RAW_CASES = (
    ("basic-detail", _basic, ["--detail"]),
    ("basic-dot-detail", _basic, ["--format", "dot", "--detail"]),
    ("basic-json", _basic, []),
    ("claims-detail", _claims_rich, ["--detail"]),
    ("claims-fail", _claims_rich, ["--detail", "--fail-on-unresolved"]),
    ("claims-dot", _claims_rich, ["--format", "dot"]),
    ("failed-duplicate-detail", _failed_duplicate, ["--detail"]),
    ("failed-duplicate-dot", _failed_duplicate, ["--format", "dot"]),
)


@pytest.mark.parametrize(
    "name,builder,options",
    RAW_CASES,
    ids=[item[0] for item in RAW_CASES],
)
def test_graph_raw_bytes_match_base_f7c58915(
    tmp_path: Path, base_root: Path, name: str, builder, options: list[str]
):
    root = tmp_path / "fixture"
    builder(root)
    arguments = ["graph", str(root), *options]
    head = _invoke(arguments)
    base = _invoke(arguments, source_root=base_root)
    assert head.returncode == base.returncode, (name, head.stderr, base.stderr)
    assert head.stdout == base.stdout, name
    assert head.stderr == base.stderr, name
