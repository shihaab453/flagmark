"""Member-manifest size cap for discover and init (Direction B)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tracemalloc
from pathlib import Path

import pytest

from runevidence import locator_profiles, manifest as manifest_module
from runevidence import workspace as workspace_module
from runevidence.findings import Code, Severity
from runevidence.manifest import ManifestLoadError, load_manifest
from runevidence.rungraph_cli import main as workspace_main

CORE = b'{"schema_version":"0.1","project":{"id":"p","name":"p"}}'
TOO_LARGE = "manifest 'runevidence.json' is too large"


def _write_padded(path: Path, size: int, core: bytes = CORE) -> None:
    assert size >= len(core)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(core + b" " * (size - len(core)))


def _write_core(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(CORE)


def _set_caps(monkeypatch, cap: int) -> None:
    monkeypatch.setattr(workspace_module, "MAX_FILE_BYTES", cap)
    monkeypatch.setattr(locator_profiles, "MAX_FILE_BYTES", cap)


def _run(cli, args: list[str]) -> tuple[int, str]:
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = cli(args)
    return code, stream.getvalue()


def _too_large_finding(error: ManifestLoadError) -> None:
    assert len(error.findings) == 1
    finding = error.findings[0]
    assert finding.code is Code.manifest_unreadable
    assert finding.severity is Severity.error


def test_bounded_load_boundary_raw_bytes_and_resolved_name(tmp_path: Path):
    path = tmp_path / "runevidence.json"
    _write_padded(path, 256)
    loaded = load_manifest(path, max_bytes=256)
    assert loaded.source_bytes == path.read_bytes()

    _write_padded(path, 257)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(path, max_bytes=256)
    _too_large_finding(error.value)
    finding = error.value.findings[0]
    assert finding.message == TOO_LARGE
    assert finding.path == str(path.resolve())
    assert str(error.value) == TOO_LARGE

    custom = tmp_path / "custom.json"
    _write_padded(custom, 257)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(custom, max_bytes=256)
    assert error.value.findings[0].message == "manifest 'custom.json' is too large"

    target = tmp_path / "target-name.json"
    _write_padded(target, 257)
    link = tmp_path / "linked.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(link, max_bytes=256)
    assert error.value.findings[0].message == "manifest 'target-name.json' is too large"

    invalid_over = tmp_path / "invalid-over.json"
    invalid_over.write_bytes(b"\xff" * 257)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(invalid_over, max_bytes=256)
    assert error.value.findings[0].message == "manifest 'invalid-over.json' is too large"

    bom_over = tmp_path / "bom-over.json"
    bom_over.write_bytes(b"\xef\xbb\xbf" + b" " * 254)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(bom_over, max_bytes=256)
    assert error.value.findings[0].message == "manifest 'bom-over.json' is too large"

    invalid_under = tmp_path / "invalid-under.json"
    invalid_under.write_bytes(b"{" + b" " * 199)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(invalid_under, max_bytes=256)
    assert "Could not read manifest as UTF-8 JSON" in str(error.value)
    assert "too large" not in str(error.value)

    bom_under = tmp_path / "bom-under.json"
    bom_under.write_bytes(b"\xef\xbb\xbf" + b" " * 100)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(bom_under, max_bytes=256)
    assert "Unexpected UTF-8 BOM" in str(error.value)
    assert "too large" not in str(error.value)


class _CountingHandle:
    def __init__(self, handle, *, first_limit: int | None = None):
        self._handle = handle
        self._first_limit = first_limit
        self.reads: list[int] = []
        self.total = 0
        self._first = True

    def read(self, size: int = -1) -> bytes:
        self.reads.append(size)
        if self._first_limit is not None and self._first:
            self._first = False
            size = min(size, self._first_limit)
        data = self._handle.read(size)
        self.total += len(data)
        return data

    def __enter__(self):
        self._handle.__enter__()
        return self

    def __exit__(self, *args):
        return self._handle.__exit__(*args)


def test_bounded_read_stops_at_cap_plus_one_and_growth(tmp_path: Path, monkeypatch):
    target = tmp_path / "runevidence.json"
    target.write_bytes(CORE + b" " * (1_000 - len(CORE)))
    original_open = Path.open
    handles: list[_CountingHandle] = []

    def fake_open(path, *args, **kwargs):
        handle = original_open(path, *args, **kwargs)
        if Path(path) == target:
            wrapped = _CountingHandle(handle)
            handles.append(wrapped)
            return wrapped
        return handle

    monkeypatch.setattr(Path, "open", fake_open)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(target, max_bytes=100)
    assert str(error.value) == TOO_LARGE
    assert handles[0].total == 101
    assert max(handles[0].reads) <= 101

    handles.clear()
    monkeypatch.setattr(
        Path,
        "open",
        lambda path, *args, **kwargs: _CountingHandle(
            original_open(path, *args, **kwargs), first_limit=64
        )
        if Path(path) == target
        else original_open(path, *args, **kwargs),
    )
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(target, max_bytes=100)
    assert str(error.value) == TOO_LARGE

    small = tmp_path / "small.json"
    small.write_bytes(CORE)
    handles.clear()
    monkeypatch.setattr(
        Path,
        "open",
        lambda path, *args, **kwargs: _CountingHandle(original_open(path, *args, **kwargs))
        if Path(path) == small
        else original_open(path, *args, **kwargs),
    )
    loaded = load_manifest(small, max_bytes=256)
    assert loaded.source_bytes == CORE


def test_accepted_bounded_read_peak_matches_unbounded(tmp_path: Path):
    path = tmp_path / "runevidence.json"
    _write_padded(path, 2 * 1024 * 1024)

    def peak(max_bytes: int | None) -> int:
        tracemalloc.start()
        try:
            load_manifest(path, max_bytes=max_bytes)
            _current, highest = tracemalloc.get_traced_memory()
            return highest
        finally:
            tracemalloc.stop()

    plain = peak(None)
    bounded = peak(len(path.read_bytes()) + 1)
    assert bounded <= plain * 1.25, (plain, bounded)
    assert bounded - plain < 512 * 1024, (plain, bounded)


def _single_member(root: Path, size: int) -> Path:
    member = root / "member"
    _write_padded(member / "runevidence.json", size)
    return root


def _clean(root: Path) -> None:
    for name in ("rungraph.json", "rungraph.json.bak"):
        path = root / name
        if path.exists():
            path.unlink()


def _routes(root: Path):
    return [
        ["discover", str(root)],
        ["discover", "--json", str(root)],
        ["discover", "--check", str(root)],
        ["discover", "--check", "--json", str(root)],
        ["init", str(root)],
        ["init", "--json", str(root)],
        ["init", "--dry-run", str(root)],
        ["init", "--force", str(root)],
    ]


def test_small_cap_discover_and_init_boundary_routes(tmp_path: Path, monkeypatch):
    cap = 256
    root = _single_member(tmp_path / "accepted", cap)
    baseline = []
    for args in _routes(root):
        _clean(root)
        code, output = _run(workspace_main, args)
        doc = (root / "rungraph.json").read_bytes() if (root / "rungraph.json").exists() else None
        baseline.append((args, code, output.replace(str(root), "<root>"), doc))
    _clean(root)

    _set_caps(monkeypatch, cap)
    capped = []
    for args in _routes(root):
        _clean(root)
        code, output = _run(workspace_main, args)
        doc = (root / "rungraph.json").read_bytes() if (root / "rungraph.json").exists() else None
        capped.append((args, code, output.replace(str(root), "<root>"), doc))
    assert capped == baseline

    over = _single_member(tmp_path / "refused", cap + 1)
    _clean(over)
    base_force_code, base_force_out = _run(
        workspace_main, ["init", "--force", str(over)]
    )
    base_force_doc = (over / "rungraph.json").read_bytes()
    assert base_force_code == 0
    _clean(over)
    _set_caps(monkeypatch, cap)
    for args in _routes(over):
        _clean(over)
        code, output = _run(workspace_main, args)
        if args[0] == "init" and "--force" in args:
            assert code == 0, (args, output)
            assert output == base_force_out
            assert (over / "rungraph.json").read_bytes() == base_force_doc
            continue
        assert code == 2, (args, output)
        _clean(over)
        if "--json" in args and args[0] == "discover":
            payload = json.loads(output)
            assert payload["members"][0]["loads"] is False
            assert payload["members"][0]["schema_version"] is None
            assert payload["members"][0]["error"] == TOO_LARGE
            assert payload["errors"] == [f"member: {TOO_LARGE}"]
            assert payload["exit_code"] == 2
        elif "--json" in args and args[0] == "init":
            payload = json.loads(output)
            assert payload["format"] == "rungraph-error"
            assert payload["error"]["code"] == "discovery"
            assert TOO_LARGE in payload["error"]["message"]
            assert not (over / "rungraph.json").exists()
        else:
            assert "is too large" in output


def test_small_cap_nested_order_and_second_check_site(tmp_path: Path, monkeypatch):
    cap = 256
    root = tmp_path / "nested"
    _write_core(root / "runevidence.json")
    _write_padded(root / "child" / "runevidence.json", cap + 1)
    _set_caps(monkeypatch, cap)
    code, output = _run(workspace_main, ["discover", "--json", str(root)])
    assert code == 2
    payload = json.loads(output)
    assert payload["errors"] == [
        f"child: {TOO_LARGE}",
        "nested manifest: 'child' is inside '.'",
    ]
    member = next(item for item in payload["members"] if item["path"] == "child")
    assert member["loads"] is False and member["schema_version"] is None
    assert member["error"] == TOO_LARGE

    second = tmp_path / "second"
    _write_padded(second / "member" / "runevidence.json", 200)
    monkeypatch.setattr(workspace_module, "MAX_FILE_BYTES", 300)
    monkeypatch.setattr(locator_profiles, "MAX_FILE_BYTES", 100)
    code, output = _run(workspace_main, ["discover", "--check", "--json", str(second)])
    assert code == 0, output
    payload = json.loads(output)
    assert payload["members"][0]["loads"] is True
    assert payload["members"][0]["check"] is None


def test_small_cap_leaves_direct_routes_unchanged(tmp_path: Path, monkeypatch):
    _set_caps(monkeypatch, 256)
    root = tmp_path / "direct"
    _write_padded(root / "runevidence.json", 257)
    loaded = load_manifest(root / "runevidence.json")
    assert loaded.source_bytes == (root / "runevidence.json").read_bytes()

    from runevidence.cli import main as file_main

    code, output = _run(file_main, ["validate", str(root), "--json"])
    assert code == 0, output
    assert json.loads(output)["ok"] is True


def test_bounded_load_preserves_path_error_and_symlink_parity(tmp_path: Path, monkeypatch):
    target = tmp_path / "target.json"
    _write_padded(target, 100)
    link = tmp_path / "link.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    unlimited = load_manifest(link)
    bounded = load_manifest(link, max_bytes=256)
    assert bounded.path == unlimited.path == target.resolve()
    assert bounded.source_bytes == unlimited.source_bytes

    loop_a = tmp_path / "loop-a.json"
    loop_b = tmp_path / "loop-b.json"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    loop_unlimited = None
    loop_bounded = None
    try:
        load_manifest(loop_a)
    except ManifestLoadError as error:
        loop_unlimited = str(error)
    try:
        load_manifest(loop_a, max_bytes=256)
    except ManifestLoadError as error:
        loop_bounded = str(error)
    assert loop_unlimited is not None
    assert loop_bounded == loop_unlimited

    missing = tmp_path / "missing.json"
    missing_unlimited = None
    missing_bounded = None
    try:
        load_manifest(missing)
    except ManifestLoadError as error:
        missing_unlimited = str(error)
    try:
        load_manifest(missing, max_bytes=256)
    except ManifestLoadError as error:
        missing_bounded = str(error)
    assert missing_unlimited == missing_bounded

    nonregular = tmp_path / "nonregular"
    (nonregular / "runevidence.json").mkdir(parents=True)
    regular_unlimited = None
    regular_bounded = None
    try:
        load_manifest(nonregular)
    except ManifestLoadError as error:
        regular_unlimited = str(error)
    try:
        load_manifest(nonregular, max_bytes=256)
    except ManifestLoadError as error:
        regular_bounded = str(error)
    assert regular_unlimited == regular_bounded

    def denied_open(self, *args, **kwargs):
        if self == target:
            raise PermissionError(13, "synthetic denial", str(target))
        return original_open(self, *args, **kwargs)

    original_open = Path.open
    monkeypatch.setattr(Path, "open", denied_open)
    with pytest.raises(ManifestLoadError) as error:
        load_manifest(target, max_bytes=256)
    assert "Could not read manifest as UTF-8 JSON" in str(error.value)


def test_small_cap_duplicate_and_nested_error_order(tmp_path: Path, monkeypatch):
    if not hasattr(os, "link"):
        pytest.skip("hardlinks unavailable")
    cap = 256
    root = tmp_path / "order"
    _write_core(root / "a" / "runevidence.json")
    _write_padded(root / "a" / "child" / "runevidence.json", cap + 1)
    (root / "b").mkdir(parents=True)
    try:
        os.link(
            root / "a" / "runevidence.json",
            root / "b" / "runevidence.json",
        )
    except OSError:
        pytest.skip("hardlinks unavailable")
    _set_caps(monkeypatch, cap)
    code, output = _run(workspace_main, ["discover", "--json", str(root)])
    assert code == 2
    errors = json.loads(output)["errors"]
    assert errors[0] == f"a/child: {TOO_LARGE}"
    assert errors[1].startswith("duplicate manifest:")
    assert errors[2] == "nested manifest: 'a/child' is inside 'a'"


def test_small_cap_preserves_rescan_and_direct_validate_redaction(tmp_path: Path, monkeypatch):
    from runevidence.cli import main as file_main

    assert workspace_module.MAX_FILE_BYTES == locator_profiles.MAX_FILE_BYTES
    assert locator_profiles.MAX_FILE_BYTES == 50 * 1024 * 1024
    from runevidence import cli as cli_module

    assert cli_module.RESCAN_MAX_MANIFEST_BYTES == 64 * 1024 * 1024

    _set_caps(monkeypatch, 256)
    root = tmp_path / "redacted"
    _write_padded(root / "runevidence.json", 257)
    code, output = _run(
        file_main, ["validate", str(root), "--json", "--redact-manifest-path"]
    )
    assert code == 0, output
    assert json.loads(output)["ok"] is True


def test_committed_manifest_fixtures_are_within_cap():
    repo = Path(__file__).resolve().parents[1]
    limit = 50 * 1024 * 1024
    checked = 0
    for path in repo.rglob("runevidence.json"):
        parts = set(path.parts)
        if {".git", ".venv", "__pycache__", ".pytest_cache"} & parts:
            continue
        checked += 1
        assert path.stat().st_size <= limit, path
    assert checked >= 0


def test_small_cap_symlink_over_cap_member_uses_resolved_name(
    tmp_path: Path, monkeypatch
):
    cap = 256
    root = tmp_path / "linked"
    member = root / "member"
    target = member / "target-name.json"
    _write_padded(target, cap + 1)
    try:
        (member / "runevidence.json").symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    _set_caps(monkeypatch, cap)
    code, output = _run(workspace_main, ["discover", "--json", str(root)])
    assert code == 2
    payload = json.loads(output)
    assert payload["members"][0]["error"] == "manifest 'target-name.json' is too large"
    assert payload["errors"] == [
        "member: manifest 'target-name.json' is too large"
    ]
