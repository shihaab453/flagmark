"""The workspace document is not adapter evidence.

``rungraph init`` writes ``rungraph.json`` beside the manifest, inside the
folder an adapter discovers. ``is_own_file`` still names only the manifest
surface, so a manifest that already records the workspace document keeps its
authority and ``validate`` stays fail-closed. ``is_workspace_file`` and
``is_excluded_at_discovery`` add the root workspace document and its backups
to discovery, while a nested file of the same name remains ordinary data.
Directory hashing keeps refusing only the manifest names.
"""

from __future__ import annotations

import json
import os

import pytest

from runevidence.adapters.generic import GenericAdapter
from runevidence.cli import main
from runevidence.directory_hashing import DirectoryRecordError, check_member_path
from runevidence.models import (
    backup_generation,
    is_excluded_at_discovery,
    is_own_file,
    is_workspace_file,
)

MANIFEST = "runevidence.json"
WORKSPACE = "rungraph.json"


@pytest.mark.parametrize(
    ("rel", "workspace"),
    [
        (WORKSPACE, True),
        (WORKSPACE + ".bak", True),
        (WORKSPACE + ".bak.2", True),
        (WORKSPACE + ".bak.17", True),
        (WORKSPACE + ".bak.0", False),
        (WORKSPACE + ".bak.02", False),
        (WORKSPACE + ".bak.x", False),
        (WORKSPACE + "2", False),
        ("sub/" + WORKSPACE, False),
        ("sub/" + WORKSPACE + ".bak", False),
        (MANIFEST, False),
        (MANIFEST + ".bak", False),
    ],
)
def test_workspace_names_are_root_only(rel, workspace):
    assert is_workspace_file(rel) is workspace
    assert is_excluded_at_discovery(rel) is (workspace or is_own_file(rel))


def test_the_manifest_surface_stays_on_is_own_file():
    for rel in (MANIFEST, MANIFEST + ".bak", MANIFEST + ".bak.2"):
        assert is_own_file(rel)
        assert is_excluded_at_discovery(rel)
        assert not is_workspace_file(rel)
    for rel in (WORKSPACE, WORKSPACE + ".bak", WORKSPACE + ".bak.2"):
        assert not is_own_file(rel)
        assert is_excluded_at_discovery(rel)


def test_directory_hashing_still_protects_only_the_manifest_names():
    for name in (MANIFEST, MANIFEST.upper(), MANIFEST + ".bak", MANIFEST + ".bak.12"):
        with pytest.raises(DirectoryRecordError) as excinfo:
            check_member_path(name)
        assert excinfo.value.reason == "protected-name"
    for name in (WORKSPACE, WORKSPACE + ".bak", "sub/" + WORKSPACE):
        assert check_member_path(name) == name.encode("ascii")


@pytest.mark.parametrize(
    "rel",
    [
        WORKSPACE + "\n",
        WORKSPACE + ".bak\n",
        WORKSPACE + ".bak.2\n",
        MANIFEST + ".bak\n",
    ],
)
def test_a_trailing_newline_is_not_part_of_a_root_name(rel):
    assert is_workspace_file(rel) is False
    assert is_own_file(rel) is False
    assert is_excluded_at_discovery(rel) is False
    assert backup_generation(rel) is None


@pytest.mark.skipif(
    os.name == "nt", reason="Windows forbids control characters in file names"
)
def test_generic_records_files_whose_names_end_in_a_newline(tmp_path):
    root = tmp_path / "experiment"
    root.mkdir()
    (root / "data.csv").write_text("loss\n0.5\n", encoding="utf-8")
    names = (WORKSPACE + "\n", WORKSPACE + ".bak\n", MANIFEST + ".bak\n")
    for name in names:
        (root / name).write_text("literal\n", encoding="utf-8")

    adapter = GenericAdapter()
    discovery = adapter.discover(root)
    assert set(discovery.files) == {"data.csv", *names}

    manifest = adapter.extract(root, discovery, project_id="p", project_name="P")
    assert {artifact.path for artifact in manifest.artifacts} == set(discovery.files)


def test_generic_init_and_inspect_omit_the_workspace_document(tmp_path, capsys):
    root = tmp_path / "experiment"
    (root / "sub").mkdir(parents=True)
    (root / "data.csv").write_text("loss\n0.5\n", encoding="utf-8")
    (root / WORKSPACE).write_text('{"format": "rungraph-workspace"}\n', encoding="utf-8")
    (root / (WORKSPACE + ".bak")).write_text('{"generation": 1}\n', encoding="utf-8")
    # Not a backup generation, so it is ordinary data.
    (root / (WORKSPACE + ".bak.0")).write_text("zero\n", encoding="utf-8")
    # A nested file with the workspace name is ordinary data too.
    (root / "sub" / WORKSPACE).write_text('{"nested": true}\n', encoding="utf-8")

    assert main(["init", str(root)]) == 0
    capsys.readouterr()

    document = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert [artifact["path"] for artifact in document["artifacts"]] == [
        "data.csv",
        WORKSPACE + ".bak.0",
        "sub/" + WORKSPACE,
    ]

    assert main(["inspect", str(root)]) == 0
    out = capsys.readouterr().out
    assert f"not in the manifest: {WORKSPACE!r}" not in out
    assert f"not in the manifest: {WORKSPACE + '.bak'!r}" not in out
    assert f"not in the manifest: {'sub/' + WORKSPACE!r}" not in out

    # The workspace document is not recorded, so rewriting it cannot fail
    # validation of the evidence manifest.
    (root / WORKSPACE).write_text(
        '{"format": "rungraph-workspace", "members": []}\n', encoding="utf-8"
    )
    assert main(["validate", str(root), "--strict"]) == 0
