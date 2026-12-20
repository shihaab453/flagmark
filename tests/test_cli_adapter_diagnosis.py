"""Opt-in read-only adapter diagnosis: fixtures, redaction and compatibility."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

import runevidence.adapters as adapters_package
from runevidence.adapters import diagnosis
from runevidence.adapters.generic import GenericAdapter
from runevidence.cli import main
from runevidence.flagmark_cli import main as flagmark_main

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
EXAMPLE_EXPERIMENT = REPO / "examples" / "generic-experiment"

MARKER_HELPER = """
import os
from pathlib import Path


def _mark(name: str) -> None:
    directory = os.environ.get("Q23_MARKER_DIR")
    if directory:
        path = Path(directory) / name
        path.write_text("loaded", encoding="utf-8")
"""

HEALTHY_SOURCE = """
from runevidence.adapters import GenericAdapter


class Adapter(GenericAdapter):
    name = "{name}"
    description = "Healthy fixture adapter"
"""

ERROR_SOURCE = MARKER_HELPER + """
_mark("error.marker")
raise RuntimeError(
    os.environ.get(
        "Q23_CANARY",
        "CANARY_SECRET_9f /tmp/private/secret-file.txt RuntimeError",
    )
)
"""

SYSTEM_EXIT_SOURCE = MARKER_HELPER + """
import sys

_mark("systemexit.marker")
print("CANARY_SYSEXIT_STDOUT")
sys.stderr.write("CANARY_SYSEXIT_STDERR\\n")
raise SystemExit("CANARY_SYSEXIT_SECRET")
"""

STREAM_SOURCE = MARKER_HELPER + """
import os
import sys
import warnings

_mark("stream.marker")
assert sys.stdout.isatty() is False
assert sys.stderr.isatty() is False
assert sys.stdout.encoding
assert sys.stderr.encoding
print("CANARY_STREAM_STDOUT")
sys.stderr.write("CANARY_STREAM_STDERR\\n")
warnings.warn("CANARY_STREAM_WARNING")
sys.stdout.buffer.write(b"CANARY_STREAM_BYTES\\n")
os.write(sys.stdout.fileno(), b"CANARY_STREAM_FILENO\\n")
os.write(sys.stderr.fileno(), b"CANARY_STREAM_FILENO_ERR\\n")
sys.stdout.flush()
sys.stderr.flush()

from runevidence.adapters import GenericAdapter


class Adapter(GenericAdapter):
    name = "streamfixture"
    description = "Stream fixture adapter"
"""

SPY_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("spy_import.marker")


class Adapter(GenericAdapter):
    name = "spyfixture"
    description = "Spy fixture adapter"
    supports_tag_filters = False
    supports_rescan_merge = False

    def discover(self, root):
        raise AssertionError("discover must not be called")

    def extract(self, *args, **kwargs):
        raise AssertionError("extract must not be called")

    def claims_summary(self, *args, **kwargs):
        raise AssertionError("claims_summary must not be called")

    def read_summary(self, *args, **kwargs):
        raise AssertionError("read_summary must not be called")

    def schema_for_flags(self, **flags):
        raise AssertionError("schema_for_flags must not be called")

    def _tag_inventory(self, *args, **kwargs):
        raise AssertionError("_tag_inventory must not be called")
"""

WRONG_SOURCE = """
class NotAdapter:
    name = "wrong"


not_a_class = 42
"""

CLASS_RAISE_SOURCE = """
class Object:
    @property
    def __class__(self):
        raise RuntimeError("CANARY_CLASSCHECK_SECRET /private/secret.txt")


ObjectInstance = Object()
"""

CONFLICT_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("generic_loaded.marker")


class Adapter(GenericAdapter):
    name = "generic"
    description = "Conflicting fixture adapter"
"""

DUP_FIRST_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("dup_first.marker")


class Adapter(GenericAdapter):
    name = "dupfixture"
    description = "First duplicate fixture adapter"
"""

DUP_SECOND_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("dup_second.marker")


class Adapter(GenericAdapter):
    name = "dupfixture"
    description = "Second duplicate fixture adapter"
"""

ORDER_FAIL_SOURCE = MARKER_HELPER + """
_mark("order_fail.marker")
raise RuntimeError("CANARY_ORDER_FAIL /private/order-path")
"""

ORDER_HEALTHY_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("order_healthy.marker")


class Adapter(GenericAdapter):
    name = "orderfixture"
    description = "Healthy later same-name adapter"
"""

ORDER_INVALID_SOURCE = MARKER_HELPER + """
_mark("order_invalid.marker")


class NotAdapter:
    name = "orderfixture"
"""

ORDER_INVALID_HEALTHY_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("order_invalid_healthy.marker")


class Adapter(GenericAdapter):
    name = "orderinvalidfixture"
    description = "Healthy later invalid-name adapter"
"""

UNSAFE_HEALTHY_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("unsafe_healthy.marker")


class Adapter(GenericAdapter):
    name = "unsafehealthy"
    description = "Unsafe name healthy fixture adapter"
"""

UNSAFE_SECOND_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("unsafe_second.marker")


class Adapter(GenericAdapter):
    name = "unsafehealthy"
    description = "Unsafe name duplicate fixture adapter"
"""

UNSAFE_BROKEN_SOURCE = MARKER_HELPER + """
_mark("unsafe_broken.marker")
raise RuntimeError("CANARY_UNSAFE_BROKEN /private/unsafe-path")
"""

SHAPE_SOURCE = """
from runevidence.adapters import GenericAdapter


class Adapter(GenericAdapter):
    name = "positiveextras"
    description = "Shape fixture adapter"


class Outer:
    class Inner(GenericAdapter):
        name = "positivedotted"
        description = "Dotted fixture adapter"
"""

UNICODE_SHAPE_SOURCE = """
from runevidence.adapters import GenericAdapter


class Adaptador(GenericAdapter):
    name = "positiveunicode"
    description = "Unicode fixture adapter"
"""

INJECT_FIRST_SOURCE = MARKER_HELPER + """
import sys
import types

_mark("inject_first.marker")
sys.modules.setdefault("q23_injected_dep", types.ModuleType("q23_injected_dep"))

from runevidence.adapters import GenericAdapter


class Adapter(GenericAdapter):
    name = "injectfirst"
    description = "Import order first fixture adapter"
"""

INJECT_SECOND_SOURCE = MARKER_HELPER + """
_mark("inject_second.marker")
import q23_injected_dep  # noqa: F401

from runevidence.adapters import GenericAdapter


class Adapter(GenericAdapter):
    name = "injectsecond"
    description = "Import order second fixture adapter"
"""

CAP_SOURCE = MARKER_HELPER + """
from runevidence.adapters import GenericAdapter

_mark("cap_loaded.marker")


class Adapter(GenericAdapter):
    name = "capfixture"
    description = "Cap fixture adapter"
"""

LAUNCHER_SOURCE = r'''
import importlib.machinery
import os
import runpy
import site
import sys
import sysconfig


def _site_paths():
    roots = set()
    try:
        for path in list(site.getsitepackages()) + [site.getusersitepackages()]:
            if path:
                roots.add(os.path.abspath(path))
    except Exception:
        pass
    paths = sysconfig.get_paths()
    for key in ("purelib", "platlib"):
        value = paths.get(key)
        if value:
            roots.add(os.path.abspath(value))
    return roots


class _HostDepsFinder:
    def __init__(self, paths):
        self.paths = [path for path in paths if path]

    def find_spec(self, fullname, path=None, target=None):
        if path is not None:
            return None
        return importlib.machinery.PathFinder.find_spec(fullname, self.paths, target)


def main():
    mode = sys.argv[1]
    cli_args = sys.argv[2:]
    fixture_dirs = [
        path for path in os.environ.get("Q23_FIXTURE_DIRS", "").split(os.pathsep)
        if path
    ]
    repo_src = os.environ["Q23_REPO_SRC"]
    original = list(sys.path)
    site_roots = {os.path.normcase(root) for root in _site_paths()}

    def is_site(path):
        if not path:
            return False
        absolute = os.path.normcase(os.path.abspath(path))
        lowered = path.lower()
        return (
            absolute in site_roots
            or "site-packages" in lowered
            or "dist-packages" in lowered
        )

    kept = [
        path for path in original
        if path
        and not is_site(path)
        and path != repo_src
        and path not in fixture_dirs
    ]
    host_paths = [path for path in original if path and path not in kept]
    sys.path[:] = [*fixture_dirs, repo_src, *kept]
    sys.meta_path.append(_HostDepsFinder(host_paths))

    if mode == "legacy":
        from runevidence.cli import main as legacy_main

        rc = legacy_main(cli_args)
    elif mode == "flagmark":
        from runevidence.flagmark_cli import main as flagmark_main

        rc = flagmark_main(["experiment", *cli_args])
    elif mode == "python-m":
        sys.argv = ["runevidence", *cli_args]
        try:
            runpy.run_module("runevidence", run_name="__main__")
        except SystemExit as exc:
            code = exc.code
            if code is None:
                rc = 0
            elif isinstance(code, int):
                rc = code
            else:
                rc = 1
        else:
            rc = 0
    else:
        raise SystemExit(f"unknown launcher mode: {mode}")
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
'''


@pytest.fixture(scope="module")
def launcher(tmp_path_factory):
    root = tmp_path_factory.mktemp("q23-launcher")
    path = root / "launcher.py"
    path.write_text(LAUNCHER_SOURCE, encoding="utf-8", newline="\n")
    return path


def write_dist(
    root: Path,
    *,
    site: int = 0,
    dist_name: str,
    version: str = "0.0.1",
    entry_points: list[tuple[str, str]] | None = None,
    modules: dict[str, str] | None = None,
    metadata_name: str | None = None,
    metadata_version: str | None = None,
    raw_metadata: bytes | None = None,
) -> Path:
    site_dir = root / f"site{site}"
    site_dir.mkdir(parents=True, exist_ok=True)
    dist_info = site_dir / f"{dist_name.replace('-', '_')}-{version}.dist-info"
    dist_info.mkdir(parents=True, exist_ok=True)
    if raw_metadata is not None:
        (dist_info / "METADATA").write_bytes(raw_metadata)
    else:
        name = dist_name if metadata_name is None else metadata_name
        ver = version if metadata_version is None else metadata_version
        (dist_info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {ver}\n",
            encoding="utf-8",
            newline="\n",
        )
    (dist_info / "WHEEL").write_text(
        "Wheel-Version: 1.0\nGenerator: q23-fixture\nRoot-Is-Purelib: true\n"
        "Tag: py3-none-any\n",
        encoding="utf-8",
        newline="\n",
    )
    if entry_points is not None:
        lines = ["[runevidence.adapters]"]
        lines.extend(f"{name} = {value}" for name, value in entry_points)
        lines.append("")
        (dist_info / "entry_points.txt").write_text(
            "\n".join(lines), encoding="utf-8", newline="\n"
        )
    for relative, source in (modules or {}).items():
        target = site_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8", newline="\n")
    return site_dir


def fixture_dirs(root: Path) -> list[Path]:
    return [root / f"site{index}" for index in range(8) if (root / f"site{index}").is_dir()]


def run_cli(
    launcher: Path,
    root: Path,
    args: list[str],
    *,
    mode: str = "legacy",
    marker_dir: Path | None = None,
    cwd: Path | None = None,
    canary: str | None = None,
) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    env["Q23_REPO_SRC"] = str(SRC)
    env["Q23_FIXTURE_DIRS"] = os.pathsep.join(str(path) for path in fixture_dirs(root))
    if marker_dir is not None:
        marker_dir.mkdir(parents=True, exist_ok=True)
        env["Q23_MARKER_DIR"] = str(marker_dir)
    if canary is not None:
        env["Q23_CANARY"] = canary
    return subprocess.run(
        [sys.executable, str(launcher), mode, *args],
        cwd=str(cwd if cwd is not None else root),
        env=env,
        capture_output=True,
        check=False,
        timeout=60,
    )


def parse_json(result: subprocess.CompletedProcess[bytes]) -> dict:
    return json.loads(result.stdout.decode("utf-8"))


def normalize_newlines(text: str) -> str:
    """Normalize platform line endings without changing the text content."""
    return text.replace("\r\n", "\n")


def normalize_newline_bytes(data: bytes) -> bytes:
    """Normalize platform line endings in captured bytes."""
    return data.replace(b"\r\n", b"\n")


def build_healthy_and_broken(root: Path) -> None:
    write_dist(
        root,
        dist_name="q23-fixture-healthy",
        entry_points=[("healthyfixture", "healthy_fixture:Adapter")],
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="healthyfixture")},
    )
    write_dist(
        root,
        dist_name="q23-fixture-broken",
        entry_points=[("brokenfixture", "broken_fixture:Adapter")],
        modules={"broken_fixture.py": "import q23_missing_dependency_9f\n"},
    )


def build_matrix(root: Path) -> None:
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-healthy",
        entry_points=[("healthyfixture", "healthy_fixture:Adapter")],
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="healthyfixture")},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-broken",
        entry_points=[("brokenfixture", "broken_fixture:Adapter")],
        modules={"broken_fixture.py": "import q23_missing_dependency_9f\n"},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-ownmissing",
        entry_points=[("ownmissingfixture", "q23_missing_own_module:Adapter")],
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-error",
        entry_points=[("errorfixture", "error_fixture_hidden:Adapter")],
        modules={"error_fixture_hidden.py": ERROR_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-malformed",
        entry_points=[
            ("malformedfixture", "bad value:Adapter"),
            ("emptyvalue", ""),
        ],
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-invalid",
        entry_points=[
            ("wrongfixture", "wrong_fixture:NotAdapter"),
            ("nonclassfixture", "wrong_fixture:not_a_class"),
        ],
        modules={"wrong_fixture.py": WRONG_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-conflict",
        entry_points=[("generic", "conflict_fixture:Adapter")],
        modules={"conflict_fixture.py": CONFLICT_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-dup-alpha",
        entry_points=[("dupfixture", "dup_first:Adapter")],
        modules={"dup_first.py": DUP_FIRST_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-matrix-dup-beta",
        entry_points=[("dupfixture", "dup_second:Adapter")],
        modules={"dup_second.py": DUP_SECOND_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-order-fail-alpha",
        entry_points=[("orderfixture", "order_fail:Adapter")],
        modules={"order_fail.py": ORDER_FAIL_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-matrix-order-beta",
        entry_points=[("orderfixture", "order_healthy:Adapter")],
        modules={"order_healthy.py": ORDER_HEALTHY_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-order-invalid-alpha",
        entry_points=[("orderinvalidfixture", "order_invalid:Adapter")],
        modules={"order_invalid.py": ORDER_INVALID_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-matrix-order-invalid-beta",
        entry_points=[("orderinvalidfixture", "order_invalid_healthy:Adapter")],
        modules={"order_invalid_healthy.py": ORDER_INVALID_HEALTHY_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-unsafe-healthy",
        entry_points=[("unsafe name/path", "unsafe_healthy:Adapter")],
        modules={"unsafe_healthy.py": UNSAFE_HEALTHY_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-matrix-unsafe-dup",
        entry_points=[("unsafe name/path", "unsafe_second:Adapter")],
        modules={"unsafe_second.py": UNSAFE_SECOND_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-unsafe-broken",
        entry_points=[("broken unsafe/path", "unsafe_broken:Adapter")],
        modules={"unsafe_broken.py": UNSAFE_BROKEN_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-badmeta",
        entry_points=[("badmetafixture", "healthy_fixture:Adapter")],
        metadata_name="CANARY_DIST_9f/private/secret",
        metadata_version="0.0.1 CANARY_VERSION_9f/private/secret",
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="badmetafixture")},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-shapes",
        entry_points=[
            ("positivedotted", "shape_fixture:Outer.Inner"),
            ("positiveextras", "shape_fixture : Adapter [extra]"),
        ],
        modules={"shape_fixture.py": SHAPE_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-matrix-unicode",
        entry_points=[("positiveunicode", "módulo_fixture:Adaptador")],
        modules={"módulo_fixture.py": UNICODE_SHAPE_SOURCE},
    )


class _FixtureAdapter(GenericAdapter):
    name = "fixture"
    description = "In-process fixture adapter"


class _FakeEntryPoint:
    def __init__(
        self,
        name: str | None = "fixture",
        value: object = "fixture:Adapter",
        *,
        dist: object = None,
        loaded: object = _FixtureAdapter,
        error: BaseException | None = None,
        name_error: bool = False,
        on_load=None,
    ) -> None:
        self._name = name
        self.value = value
        self._dist = dist
        self._loaded = loaded
        self._error = error
        self._name_error = name_error
        self._on_load = on_load
        self.load_calls = 0

    @property
    def name(self):
        if self._name_error:
            raise RuntimeError("CANARY_FAKE_NAME /private/secret")
        return self._name

    @property
    def dist(self):
        if isinstance(self._dist, BaseException):
            raise self._dist
        return self._dist

    def load(self):
        self.load_calls += 1
        if self._on_load is not None:
            self._on_load()
        if self._error is not None:
            raise self._error
        return self._loaded


class _RaisingMetadata:
    @property
    def name(self):
        raise RuntimeError("CANARY_META_NAME /private/secret")

    @property
    def version(self):
        raise RuntimeError("CANARY_META_VERSION /private/secret")


def _install_fake_entry_points(monkeypatch, entries: list[object]) -> None:
    monkeypatch.setattr(diagnosis, "entry_points", lambda **kwargs: entries)


def test_diagnosis_basic_text_json_and_redaction(launcher, tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    build_healthy_and_broken(root)
    markers = tmp_path / "markers"

    text_result = run_cli(launcher, root, ["adapters", "--diagnose"], marker_dir=markers)
    assert text_result.returncode == 1
    assert text_result.stderr == b""
    assert normalize_newlines(text_result.stdout.decode("utf-8")) == (
        "Adapter diagnosis (runevidence.adapters)\n"
        "NAME  STATUS  ORIGIN\n"
        "brokenfixture  missing-dependency  package q23-fixture-broken 0.0.1\n"
        "generic  healthy  built-in\n"
        "healthyfixture  healthy  package q23-fixture-healthy 0.0.1\n"
        "Summary: healthy=2 problems=1 absent=0 total=3\n"
        "Next steps:\n"
        "missing-dependency: Reinstall the exact-pinned adapter package and its "
        "dependencies in this Python environment; do not rely on --no-deps.\n"
    )

    json_result = run_cli(
        launcher, root, ["adapters", "--diagnose", "--json"], marker_dir=markers
    )
    assert json_result.returncode == 1
    assert json_result.stderr == b""
    document = parse_json(json_result)
    assert list(document) == [
        "format",
        "version",
        "entry_point_group",
        "requested_adapter",
        "adapters",
        "summary",
        "exit_code",
    ]
    assert document["format"] == "runevidence-adapters-diagnosis-v1"
    assert document["version"] == "0.1"
    assert document["entry_point_group"] == "runevidence.adapters"
    assert document["requested_adapter"] is None
    assert document["exit_code"] == 1
    assert document["summary"] == {
        "healthy": 2,
        "problems": 1,
        "absent": 0,
        "total": 3,
    }
    for record in document["adapters"]:
        assert list(record) == ["name", "kind", "status", "distribution", "version"]
    assert [record["name"] for record in document["adapters"]] == [
        "brokenfixture",
        "generic",
        "healthyfixture",
    ]


def test_full_matrix_statuses_redaction_markers_and_default_isolation(launcher, tmp_path):
    root = tmp_path / "matrix"
    root.mkdir()
    build_matrix(root)
    markers = tmp_path / "markers"
    canary = f"CANARY_SECRET_9f {tmp_path / 'private' / 'secret-file.txt'}"
    result = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=markers,
        canary=canary,
    )
    assert result.returncode == 1
    assert result.stderr == b""
    combined = result.stdout + result.stderr
    for forbidden in (
        b"CANARY_SECRET_9f",
        b"CANARY_DIST_9f",
        b"CANARY_VERSION_9f",
        b"CANARY_UNSAFE_BROKEN",
        b"CANARY_ERROR",
        b"/private/secret-file.txt",
        b"error_fixture_hidden",
        b"wrong_fixture",
        b"shape_fixture",
        b"bad value:Adapter",
        "módulo_fixture".encode("utf-8"),
        b"RuntimeError",
        str(tmp_path).encode("utf-8"),
    ):
        assert forbidden not in combined
    document = parse_json(result)
    rows = document["adapters"]
    assert [list(row) for row in rows] == [
        ["name", "kind", "status", "distribution", "version"]
    ] * len(rows)
    assert document["summary"]["total"] == len(rows) == 23
    assert document["summary"] == {
        "healthy": 10,
        "problems": 13,
        "absent": 0,
        "total": 23,
    }
    by_status: dict[str, list[dict]] = {}
    for row in rows:
        by_status.setdefault(row["status"], []).append(row)
    assert {row["name"] for row in by_status["missing-dependency"]} == {
        "brokenfixture",
        "ownmissingfixture",
    }
    assert by_status["import-failed"][0]["name"] == "errorfixture"
    assert {row["name"] for row in by_status["malformed-entry-point"]} == {
        "malformedfixture",
        "emptyvalue",
    }
    assert {row["name"] for row in by_status["invalid-adapter"]} == {
        "wrongfixture",
        "nonclassfixture",
    }
    assert {row["name"] for row in by_status["built-in-conflict"]} == {"generic"}
    assert {row["name"] for row in by_status["duplicate-name"]} == {
        "dupfixture",
        None,
    }
    assert [row["distribution"] for row in by_status["duplicate-name"]] == [
        "q23-matrix-dup-beta",
        "q23-matrix-unsafe-dup",
    ]
    assert {row["name"] for row in by_status["healthy"]} == {
        "generic",
        "healthyfixture",
        "dupfixture",
        "badmetafixture",
        "positivedotted",
        "positiveextras",
        "positiveunicode",
        "orderfixture",
        "orderinvalidfixture",
        None,
    }
    assert by_status["healthy"][-1]["name"] is None
    badmeta = next(row for row in rows if row["name"] == "badmetafixture")
    assert badmeta["distribution"] is None and badmeta["version"] is None
    for row in rows:
        if row["name"] is None:
            assert row["kind"] == "entry-point"
    assert rows == sorted(
        rows,
        key=lambda row: (
            (row["name"] is None, row["name"] or ""),
            row["kind"],
            row["status"],
            (row["distribution"] is None, row["distribution"] or ""),
            (row["version"] is None, row["version"] or ""),
        ),
    )
    assert (markers / "dup_first.marker").is_file()
    assert not (markers / "dup_second.marker").exists()
    assert (markers / "order_fail.marker").is_file()
    assert (markers / "order_healthy.marker").is_file()
    assert (markers / "order_invalid.marker").is_file()
    assert (markers / "order_invalid_healthy.marker").is_file()
    assert (markers / "unsafe_healthy.marker").is_file()
    assert not (markers / "unsafe_second.marker").exists()
    assert (markers / "unsafe_broken.marker").is_file()
    assert not (markers / "generic_loaded.marker").exists()

    text = run_cli(
        launcher, root, ["adapters", "--diagnose"], marker_dir=tmp_path / "markers2"
    )
    assert text.returncode == 1
    assert text.stderr == b""
    text_output = text.stdout.decode("utf-8")
    lines = text_output.splitlines()
    assert lines[:2] == [
        "Adapter diagnosis (runevidence.adapters)",
        "NAME  STATUS  ORIGIN",
    ]
    assert len(lines[2 : 2 + len(rows)]) == len(rows)
    for row, line in zip(rows, lines[2 : 2 + len(rows)]):
        display = "<invalid-name>" if row["name"] is None else row["name"]
        if row["kind"] == "built-in":
            origin = "built-in"
        elif row["kind"] == "absent":
            origin = "not installed"
        elif row["distribution"] is not None and row["version"] is not None:
            origin = f"package {row['distribution']} {row['version']}"
        else:
            origin = "installed entry point"
        assert line == f"{display}  {row['status']}  {origin}"
    assert lines[2 + len(rows)] == (
        "Summary: healthy=10 problems=13 absent=0 total=23"
    )
    assert lines[3 + len(rows)] == "Next steps:"
    expected_steps = [
        f"{row['status']}: {diagnosis.RECOVERY[row['status']]}"
        for row in rows
        if row["status"] in diagnosis.PROBLEM_STATUSES
        or row["status"] == "absent"
    ]
    assert lines[4 + len(rows):] == expected_steps
    assert "<invalid-name>  healthy  package q23-matrix-unsafe-healthy 0.0.1" in text_output
    assert "<invalid-name>  duplicate-name  package q23-matrix-unsafe-dup 0.0.1" in text_output
    assert "<invalid-name>  import-failed  package q23-matrix-unsafe-broken 0.0.1" in text_output
    assert "badmetafixture  healthy  installed entry point" in text_output
    for forbidden in (
        "CANARY_SECRET_9f",
        "CANARY_DIST_9f",
        "CANARY_UNSAFE_BROKEN",
        "/private/secret-file.txt",
        "error_fixture_hidden",
        "RuntimeError",
    ):
        assert forbidden not in text_output

    default = run_cli(
        launcher,
        root,
        ["adapters", "--json"],
        marker_dir=tmp_path / "markers_default",
    )
    assert default.returncode == 0
    assert default.stderr == b""
    default_document = parse_json(default)
    active = {row["name"] for row in default_document["adapters"]}
    assert active == {
        "generic",
        "healthyfixture",
        "dupfixture",
        "badmetafixture",
        "positivedotted",
        "positiveextras",
        "positiveunicode",
        "orderfixture",
        "orderinvalidfixture",
        "unsafe name/path",
    }


def test_text_and_json_match_summary_for_no_plugins(launcher, tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    text = run_cli(launcher, root, ["adapters", "--diagnose"])
    assert text.returncode == 0
    assert text.stderr == b""
    assert normalize_newlines(text.stdout.decode("utf-8")) == (
        "Adapter diagnosis (runevidence.adapters)\n"
        "NAME  STATUS  ORIGIN\n"
        "generic  healthy  built-in\n"
        "Summary: healthy=1 problems=0 absent=0 total=1\n"
    )
    data = parse_json(run_cli(launcher, root, ["adapters", "--diagnose", "--json"]))
    assert data["summary"] == {"healthy": 1, "problems": 0, "absent": 0, "total": 1}
    assert data["adapters"] == [
        {
            "name": "generic",
            "kind": "built-in",
            "status": "healthy",
            "distribution": None,
            "version": None,
        }
    ]


def test_default_adapters_bytes_identical_across_states(launcher, tmp_path):
    missing = tmp_path / "missing"
    missing.mkdir()
    healthy = tmp_path / "healthy"
    healthy.mkdir()
    write_dist(
        healthy,
        dist_name="q23-fixture-healthy",
        entry_points=[("healthyfixture", "healthy_fixture:Adapter")],
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="healthyfixture")},
    )
    both = tmp_path / "both"
    both.mkdir()
    build_healthy_and_broken(both)

    for args in (["adapters"], ["adapters", "--json"]):
        missing_result = run_cli(launcher, missing, args)
        healthy_result = run_cli(launcher, healthy, args)
        both_result = run_cli(launcher, both, args)
        assert missing_result.returncode == healthy_result.returncode == both_result.returncode == 0
        assert missing_result.stderr == healthy_result.stderr == both_result.stderr == b""
        assert healthy_result.stdout == both_result.stdout
        if "--json" in args:
            missing_names = [row["name"] for row in parse_json(missing_result)["adapters"]]
            both_names = [row["name"] for row in parse_json(both_result)["adapters"]]
            assert missing_names == ["generic"]
            assert both_names == ["generic", "healthyfixture"]
        else:
            assert b"generic" in missing_result.stdout
            assert b"healthyfixture" in both_result.stdout
            assert b"brokenfixture" not in both_result.stdout

    broken = tmp_path / "broken"
    broken.mkdir()
    write_dist(
        broken,
        dist_name="q23-fixture-broken",
        entry_points=[("brokenfixture", "broken_fixture:Adapter")],
        modules={"broken_fixture.py": "import q23_missing_dependency_9f\n"},
    )
    for args in (["adapters"], ["adapters", "--json"]):
        assert run_cli(launcher, broken, args).stdout == run_cli(launcher, missing, args).stdout


def test_diagnose_required_precedence_and_fixed_errors(capsys, monkeypatch):
    expected_text = {
        "diagnose-required": "ERROR: --adapter requires --diagnose",
        "invalid-adapter-name": "ERROR: invalid adapter name",
        "too-many-entry-points": "ERROR: too many adapter entry points (limit 256)",
        "entry-point-enumeration-failed": "ERROR: could not enumerate adapter entry points",
    }
    # diagnose-required wins over invalid-adapter-name, even with --json.
    for argv in (
        ["adapters", "--adapter", "/tmp/private/CANARY_NAME --json"],
        ["adapters", "--adapter", "a" * 81],
    ):
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert normalize_newlines(captured.err) == expected_text["diagnose-required"] + "\n"
    assert main(["adapters", "--adapter", "/tmp/private/CANARY", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    document = json.loads(captured.out)
    assert list(document) == ["format", "version", "error", "exit_code"]
    assert document == {
        "format": "runevidence-adapters-diagnosis-v1",
        "version": "0.1",
        "error": "diagnose-required",
        "exit_code": 2,
    }
    assert "CANARY" not in captured.out

    for bad_name in ("/tmp/private/CANARY", "bad name", "a" * 81, ""):
        assert main(["adapters", "--diagnose", "--adapter", bad_name]) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert normalize_newlines(captured.err) == expected_text["invalid-adapter-name"] + "\n"
        assert main(["adapters", "--diagnose", "--adapter", bad_name, "--json"]) == 2
        captured = capsys.readouterr()
        assert captured.err == ""
        assert json.loads(captured.out) == {
            "format": "runevidence-adapters-diagnosis-v1",
            "version": "0.1",
            "error": "invalid-adapter-name",
            "exit_code": 2,
        }
        assert "CANARY" not in captured.out

    entries = [_FakeEntryPoint(on_load=lambda: (_ for _ in ()).throw(AssertionError("loaded")))] * 257
    _install_fake_entry_points(monkeypatch, entries)
    assert main(["adapters", "--diagnose"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert normalize_newlines(captured.err) == expected_text["too-many-entry-points"] + "\n"
    assert main(["adapters", "--diagnose", "--adapter", "missing", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "format": "runevidence-adapters-diagnosis-v1",
        "version": "0.1",
        "error": "too-many-entry-points",
        "exit_code": 2,
    }

    def explode(**kwargs):
        raise RuntimeError("CANARY_ENUM /tmp/private/secret")

    monkeypatch.setattr(diagnosis, "entry_points", explode)
    assert main(["adapters", "--diagnose"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert normalize_newlines(captured.err) == expected_text["entry-point-enumeration-failed"] + "\n"
    assert "CANARY_ENUM" not in captured.err
    assert main(["adapters", "--diagnose", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "format": "runevidence-adapters-diagnosis-v1",
        "version": "0.1",
        "error": "entry-point-enumeration-failed",
        "exit_code": 2,
    }
    assert "CANARY_ENUM" not in captured.out
    assert flagmark_main(["experiment", "adapters", "--diagnose"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert normalize_newlines(captured.err) == expected_text["entry-point-enumeration-failed"] + "\n"


def test_over_cap_fixture_rejects_before_filtering_or_loading(launcher, tmp_path):
    root = tmp_path / "cap"
    root.mkdir()
    entry_points = [(f"cap{index:03d}", "cap_fixture:Adapter") for index in range(257)]
    write_dist(
        root,
        dist_name="q23-cap-fixture",
        entry_points=entry_points,
        modules={"cap_fixture.py": CAP_SOURCE},
    )
    for args in (
        ["adapters", "--diagnose"],
        ["adapters", "--diagnose", "--adapter", "cap000"],
        ["adapters", "--diagnose", "--adapter", "missing"],
    ):
        markers = tmp_path / f"markers-{'-'.join(args[2:]) or 'full'}"
        result = run_cli(launcher, root, args, marker_dir=markers)
        assert result.returncode == 2
        assert result.stdout == b""
        assert normalize_newline_bytes(result.stderr) == (
            b"ERROR: too many adapter entry points (limit 256)\n"
        )
        assert not (markers / "cap_loaded.marker").exists()
    result = run_cli(
        launcher, root, ["adapters", "--diagnose", "--adapter", "cap000", "--json"]
    )
    assert result.returncode == 2
    assert result.stderr == b""
    assert json.loads(result.stdout) == {
        "format": "runevidence-adapters-diagnosis-v1",
        "version": "0.1",
        "error": "too-many-entry-points",
        "exit_code": 2,
    }


def test_selected_adapter_queries_and_import_order(launcher, tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    build_healthy_and_broken(root)

    healthy = run_cli(
        launcher, root, ["adapters", "--diagnose", "--adapter", "healthyfixture", "--json"]
    )
    assert healthy.returncode == 0
    healthy_doc = parse_json(healthy)
    assert healthy_doc["requested_adapter"] == "healthyfixture"
    assert [row["name"] for row in healthy_doc["adapters"]] == ["healthyfixture"]
    assert healthy_doc["summary"] == {
        "healthy": 1,
        "problems": 0,
        "absent": 0,
        "total": 1,
    }

    broken = run_cli(
        launcher, root, ["adapters", "--diagnose", "--adapter", "brokenfixture", "--json"]
    )
    assert broken.returncode == 1
    assert parse_json(broken)["adapters"][0]["status"] == "missing-dependency"

    generic = run_cli(
        launcher, root, ["adapters", "--diagnose", "--adapter", "generic", "--json"]
    )
    assert generic.returncode == 0
    generic_doc = parse_json(generic)
    assert [(row["name"], row["kind"]) for row in generic_doc["adapters"]] == [
        ("generic", "built-in")
    ]

    absent = run_cli(
        launcher, root, ["adapters", "--diagnose", "--adapter", "neverinstalled"]
    )
    assert absent.returncode == 1
    assert absent.stderr == b""
    assert absent.stdout.decode("utf-8").splitlines() == [
        "Adapter diagnosis (runevidence.adapters)",
        "NAME  STATUS  ORIGIN",
        "neverinstalled  absent  not installed",
        "Summary: healthy=0 problems=0 absent=1 total=1",
        "Next steps:",
        "absent: Check the spelling, install the exact-pinned adapter package in "
        "the same interpreter, or choose another installed adapter.",
    ]

    # Querying one adapter leaves unrelated entries unloaded and shows import order.
    order_root = tmp_path / "order"
    order_root.mkdir()
    write_dist(
        order_root,
        site=0,
        dist_name="q23-inject-first",
        entry_points=[("injectfirst", "inject_first:Adapter")],
        modules={"inject_first.py": INJECT_FIRST_SOURCE},
    )
    write_dist(
        order_root,
        site=1,
        dist_name="q23-inject-second",
        entry_points=[("injectsecond", "inject_second:Adapter")],
        modules={"inject_second.py": INJECT_SECOND_SOURCE},
    )
    full_markers = tmp_path / "order-full"
    full = run_cli(
        launcher,
        order_root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=full_markers,
    )
    assert full.returncode == 0
    assert (full_markers / "inject_first.marker").is_file()
    assert (full_markers / "inject_second.marker").is_file()
    assert {row["name"] for row in parse_json(full)["adapters"]} == {
        "generic",
        "injectfirst",
        "injectsecond",
    }
    scoped_markers = tmp_path / "order-scoped"
    scoped = run_cli(
        launcher,
        order_root,
        ["adapters", "--diagnose", "--adapter", "injectsecond", "--json"],
        marker_dir=scoped_markers,
    )
    assert scoped.returncode == 1
    assert not (scoped_markers / "inject_first.marker").exists()
    assert (scoped_markers / "inject_second.marker").is_file()
    scoped_doc = parse_json(scoped)
    assert scoped_doc["adapters"][0]["name"] == "injectsecond"
    assert scoped_doc["adapters"][0]["status"] == "missing-dependency"


def test_builtin_conflict_and_duplicate_scoped_queries(launcher, tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    build_matrix(root)
    markers = tmp_path / "markers"

    conflict = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--adapter", "generic", "--json"],
        marker_dir=markers,
    )
    assert conflict.returncode == 1
    assert not (markers / "generic_loaded.marker").exists()
    rows = parse_json(conflict)["adapters"]
    assert [(row["name"], row["kind"], row["status"]) for row in rows] == [
        ("generic", "built-in", "healthy"),
        ("generic", "entry-point", "built-in-conflict"),
    ]

    duplicate = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--adapter", "dupfixture", "--json"],
        marker_dir=markers,
    )
    assert duplicate.returncode == 1
    dup_rows = parse_json(duplicate)["adapters"]
    assert sorted((row["status"], row["distribution"]) for row in dup_rows) == [
        ("duplicate-name", "q23-matrix-dup-beta"),
        ("healthy", "q23-matrix-dup-alpha"),
    ]
    assert (markers / "dup_first.marker").is_file()
    assert not (markers / "dup_second.marker").exists()

    order = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--adapter", "orderfixture", "--json"],
        marker_dir=markers,
    )
    assert order.returncode == 1
    assert sorted(row["status"] for row in parse_json(order)["adapters"]) == [
        "healthy",
        "import-failed",
    ]

    unsafe = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--adapter", "unsafe name/path", "--json"],
        marker_dir=tmp_path / "fresh-markers",
    )
    assert unsafe.returncode == 2
    assert unsafe.stderr == b""
    assert json.loads(unsafe.stdout)["error"] == "invalid-adapter-name"
    assert not (tmp_path / "fresh-markers" / "unsafe_healthy.marker").exists()


def test_unsafe_names_load_and_reserve_per_registry(launcher, tmp_path):
    root = tmp_path / "unsafe"
    root.mkdir()
    write_dist(
        root,
        site=0,
        dist_name="q23-unsafe-first",
        entry_points=[("unsafe name/path", "unsafe_healthy:Adapter")],
        modules={"unsafe_healthy.py": UNSAFE_HEALTHY_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-unsafe-second",
        entry_points=[("unsafe name/path", "unsafe_second:Adapter")],
        modules={"unsafe_second.py": UNSAFE_SECOND_SOURCE},
    )
    write_dist(
        root,
        site=0,
        dist_name="q23-unsafe-broken",
        entry_points=[("broken unsafe/path", "unsafe_broken:Adapter")],
        modules={"unsafe_broken.py": UNSAFE_BROKEN_SOURCE},
    )
    markers = tmp_path / "markers"
    result = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=markers,
        canary="CANARY_UNSAFE_CANARY /private/secret",
    )
    assert result.returncode == 1
    doc = parse_json(result)
    rows = doc["adapters"]
    assert all(row["name"] is None for row in rows if row["kind"] == "entry-point")
    assert sorted((row["status"], row["distribution"]) for row in rows if row["kind"] == "entry-point") == [
        ("duplicate-name", "q23-unsafe-second"),
        ("healthy", "q23-unsafe-first"),
        ("import-failed", "q23-unsafe-broken"),
    ]
    assert (markers / "unsafe_healthy.marker").is_file()
    assert not (markers / "unsafe_second.marker").exists()
    assert (markers / "unsafe_broken.marker").is_file()
    assert b"CANARY_UNSAFE_CANARY" not in result.stdout + result.stderr

    default = run_cli(
        launcher, root, ["adapters", "--json"], marker_dir=tmp_path / "default-markers"
    )
    assert default.returncode == 0
    active = {row["name"] for row in parse_json(default)["adapters"]}
    assert active == {"generic", "unsafe name/path"}

    text = run_cli(launcher, root, ["adapters", "--diagnose"])
    assert text.returncode == 1
    assert "<invalid-name>  healthy  package q23-unsafe-first 0.0.1" in text.stdout.decode("utf-8")
    assert "<invalid-name>  duplicate-name  package q23-unsafe-second 0.0.1" in text.stdout.decode("utf-8")
    assert "<invalid-name>  import-failed  package q23-unsafe-broken 0.0.1" in text.stdout.decode("utf-8")


def test_system_exit_and_stream_redirection_and_later_entry(launcher, tmp_path):
    root = tmp_path / "stream"
    root.mkdir()
    write_dist(
        root,
        site=0,
        dist_name="q23-systemexit",
        entry_points=[("systemexitfixture", "systemexit_fixture:Adapter")],
        modules={"systemexit_fixture.py": SYSTEM_EXIT_SOURCE},
    )
    write_dist(
        root,
        site=1,
        dist_name="q23-later",
        entry_points=[("laterfixture", "healthy_fixture:Adapter")],
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="laterfixture")},
    )
    markers = tmp_path / "markers"
    result = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=markers,
    )
    assert result.returncode == 1
    assert result.stderr == b""
    assert b"CANARY_SYSEXIT" not in result.stdout + result.stderr
    assert b"Traceback" not in result.stdout + result.stderr
    doc = parse_json(result)
    rows = {row["name"]: row for row in doc["adapters"]}
    assert rows["systemexitfixture"]["status"] == "import-failed"
    assert rows["laterfixture"]["status"] == "healthy"
    assert rows["generic"]["status"] == "healthy"
    assert doc["summary"] == {"healthy": 2, "problems": 1, "absent": 0, "total": 3}
    assert (markers / "systemexit.marker").is_file()

    text = run_cli(launcher, root, ["adapters", "--diagnose"], marker_dir=markers)
    assert text.returncode == 1
    assert text.stderr == b""
    assert b"CANARY_SYSEXIT" not in text.stdout + text.stderr
    assert b"import-failed" in text.stdout

    stream_root = tmp_path / "streamonly"
    stream_root.mkdir()
    write_dist(
        stream_root,
        dist_name="q23-stream",
        entry_points=[("streamfixture", "stream_fixture:Adapter")],
        modules={"stream_fixture.py": STREAM_SOURCE},
    )
    stream_markers = tmp_path / "stream-markers"
    stream = run_cli(
        launcher,
        stream_root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=stream_markers,
    )
    assert stream.returncode == 0
    assert stream.stderr == b""
    assert b"CANARY_STREAM" not in stream.stdout + stream.stderr
    assert (stream_markers / "stream.marker").is_file()
    stream_doc = parse_json(stream)
    assert {row["name"]: row["status"] for row in stream_doc["adapters"]} == {
        "generic": "healthy",
        "streamfixture": "healthy",
    }


def test_stream_sink_contract_and_restoration_without_suppressing_base_exceptions(capsys, monkeypatch):
    sink = diagnosis._DiscardTextStream()
    assert sink.encoding == "utf-8"
    assert sink.isatty() is False
    assert sink.writable() is True
    assert sink.readable() is False
    assert sink.seekable() is False
    assert sink.write("CANARY_TEXT" * 1000) == len("CANARY_TEXT" * 1000)
    assert sink.write(123) == 0
    sink.writelines(["CANARY_LINE\n", 5])
    assert sink.flush() is None
    assert sink.buffer.write(b"CANARY_BYTES") == len(b"CANARY_BYTES")
    assert sink.buffer.write("not bytes") == 0
    assert sink._written <= diagnosis._MAX_DISCARD_CHARS
    assert "CANARY_TEXT" not in repr(sink.__dict__)
    fd = sink.fileno()
    assert isinstance(fd, int) and fd >= 0
    assert sink.fileno() == fd
    sink.close()
    sink.close()

    def fake_loader(output, error):
        def on_load():
            sys.stdout.write(output)
            sys.stderr.write("err:" + output)
            sys.stdout.flush()
            sys.stderr.flush()
            if error is not None:
                raise error
        return on_load

    original_out, original_err = sys.stdout, sys.stderr
    cases = [
        (None, None, "healthy"),
        (RuntimeError("CANARY_LOAD /private/path"), None, "import-failed"),
        (SystemExit("CANARY_SYSEXIT"), None, "import-failed"),
        (ModuleNotFoundError("CANARY_MISSING"), None, "missing-dependency"),
    ]
    for error, _unused, expected in cases:
        entry = _FakeEntryPoint(on_load=fake_loader("CANARY_OUT\n", error))
        _install_fake_entry_points(monkeypatch, [entry])
        assert main(["adapters", "--diagnose", "--json"]) == (0 if expected == "healthy" else 1)
        captured = capsys.readouterr()
        assert "CANARY" not in captured.out + captured.err
        assert json.loads(captured.out)["adapters"][0]["status"] == expected
        assert sys.stdout is original_out and sys.stderr is original_err

    for error in (KeyboardInterrupt("CANARY_INTERRUPT"),):
        entry = _FakeEntryPoint(
            on_load=fake_loader("CANARY_BASE_OUT\n", error)
        )
        _install_fake_entry_points(monkeypatch, [entry])
        with pytest.raises(type(error)):
            main(["adapters", "--diagnose", "--json"])
        captured = capsys.readouterr()
        assert "CANARY" not in captured.out + captured.err
        assert sys.stdout is original_out and sys.stderr is original_err
        assert entry.load_calls == 1

    class CustomBase(BaseException):
        pass

    entry = _FakeEntryPoint(on_load=fake_loader("CANARY_CUSTOM\n", CustomBase()))
    _install_fake_entry_points(monkeypatch, [entry])
    with pytest.raises(CustomBase):
        main(["adapters", "--diagnose", "--json"])
    captured = capsys.readouterr()
    assert "CANARY" not in captured.out + captured.err
    assert sys.stdout is original_out and sys.stderr is original_err


def test_keyboard_interrupt_from_load_propagates_and_restores_streams(capsys, monkeypatch):
    original_out, original_err = sys.stdout, sys.stderr
    entry = _FakeEntryPoint(
        on_load=lambda: (_ for _ in ()).throw(KeyboardInterrupt("CANARY_KI"))
    )
    _install_fake_entry_points(monkeypatch, [entry])
    with pytest.raises(KeyboardInterrupt):
        main(["adapters", "--diagnose"])
    captured = capsys.readouterr()
    assert "CANARY_KI" not in captured.out + captured.err
    assert sys.stdout is original_out and sys.stderr is original_err


def test_invalid_adapter_class_check_failure_and_metadata_guards(capsys, monkeypatch):
    class RaisingClassObject:
        @property
        def __class__(self):
            raise RuntimeError("CANARY_CLASSCHECK /private/path")

    entries = [
        _FakeEntryPoint(name="notaclass", value="m:x", loaded=42),
        _FakeEntryPoint(name="wrongclass", value="m:x", loaded=object),
        _FakeEntryPoint(name="classraise", value="m:x", loaded=RaisingClassObject()),
        _FakeEntryPoint(name="nodist", value="m:x", dist=None),
        _FakeEntryPoint(name="raisedist", value="m:x", dist=RuntimeError("CANARY_DIST /private")),
        _FakeEntryPoint(name="raisemeta", value="m:x", dist=_RaisingMetadata()),
        _FakeEntryPoint(
            name="badmeta",
            value="m:x",
            dist=type("BadMeta", (), {"name": "CANARY /private", "version": "1.0 CANARY"})(),
        ),
        _FakeEntryPoint(
            name="badcontrol",
            value="m:x",
            dist=type(
                "BadControl",
                (),
                {"name": "bad\x00name", "version": "1.0\tCANARY"},
            )(),
        ),
    ]
    _install_fake_entry_points(monkeypatch, entries)
    assert main(["adapters", "--diagnose", "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "CANARY" not in captured.out
    rows = {row["name"]: row for row in json.loads(captured.out)["adapters"]}
    assert rows["generic"]["status"] == "healthy"
    for name in ("notaclass", "wrongclass", "classraise"):
        assert rows[name]["status"] == "invalid-adapter"
        assert rows[name]["distribution"] is None and rows[name]["version"] is None
    for name in ("nodist", "raisedist", "raisemeta", "badmeta", "badcontrol"):
        assert rows[name]["status"] == "healthy"
        assert rows[name]["distribution"] is None and rows[name]["version"] is None
        assert rows[name]["kind"] == "entry-point"

    class _ExplodingValueEntry:
        name = "valueraise"
        dist = None

        @property
        def value(self):
            raise RuntimeError("CANARY_SHAPE /private")

        def load(self):
            raise AssertionError("load must not be called for a bad shape")

    bad_shape_entries = [
        _FakeEntryPoint(name="shapeerror", value="bad value:Adapter"),
        _ExplodingValueEntry(),
        _FakeEntryPoint(name="nonstringvalue", value=123),
    ]
    _install_fake_entry_points(monkeypatch, bad_shape_entries)
    assert main(["adapters", "--diagnose"]) == 1
    captured = capsys.readouterr()
    assert "CANARY_SHAPE" not in captured.out + captured.err
    assert captured.out.count("malformed-entry-point  ") >= 3

    name_error_entry = _FakeEntryPoint(name_error=True)
    nonstring_name = _FakeEntryPoint(name=123)
    _install_fake_entry_points(monkeypatch, [name_error_entry, nonstring_name])
    assert main(["adapters", "--diagnose", "--json"]) == 1
    captured = capsys.readouterr()
    assert "CANARY_FAKE_NAME" not in captured.out + captured.err
    rows = json.loads(captured.out)["adapters"][1:]
    assert [row["name"] for row in rows] == [None, None]
    assert [row["status"] for row in rows] == [
        "malformed-entry-point",
        "malformed-entry-point",
    ]


def test_overlong_raw_name_is_display_only_and_still_loads(capsys, monkeypatch):
    raw_name = "x" * 81
    entry = _FakeEntryPoint(name=raw_name, value="m:x")
    _install_fake_entry_points(monkeypatch, [entry])
    assert main(["adapters", "--diagnose", "--json"]) == 0
    captured = capsys.readouterr()
    rows = json.loads(captured.out)["adapters"]
    assert entry.load_calls == 1
    assert rows[1] == {
        "name": None,
        "kind": "entry-point",
        "status": "healthy",
        "distribution": None,
        "version": None,
    }
    assert main(["adapters", "--diagnose"]) == 0
    captured = capsys.readouterr()
    assert "<invalid-name>  healthy  installed entry point" in captured.out
    assert raw_name not in captured.out


def test_records_sort_in_codepoint_order_with_null_last(capsys, monkeypatch):
    entries = [
        _FakeEntryPoint(name="b", value="m:x"),
        _FakeEntryPoint(name=None, name_error=True),
        _FakeEntryPoint(name="A", value="m:x"),
        _FakeEntryPoint(name="a", value="m:x"),
        _FakeEntryPoint(name="B", value="m:x"),
    ]
    _install_fake_entry_points(monkeypatch, entries)
    assert main(["adapters", "--diagnose", "--json"]) == 1
    captured = capsys.readouterr()
    rows = json.loads(captured.out)["adapters"]
    assert [row["name"] for row in rows] == ["A", "B", "a", "b", "generic", None]


def test_registry_parity_real_fixture_packages(launcher, tmp_path):
    root = tmp_path / "parity"
    root.mkdir()
    build_matrix(root)
    markers = tmp_path / "markers"
    diagnosis_result = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=markers,
    )
    default_result = run_cli(
        launcher,
        root,
        ["adapters", "--json"],
        marker_dir=tmp_path / "default-markers",
    )
    assert diagnosis_result.returncode == 1
    assert default_result.returncode == 0
    active = {
        row["name"]
        for row in parse_json(default_result)["adapters"]
        if row["name"] != "generic"
    }
    rows = parse_json(diagnosis_result)["adapters"]
    expected_active = {
        "healthyfixture",
        "badmetafixture",
        "positivedotted",
        "positiveextras",
        "positiveunicode",
        "orderfixture",
        "orderinvalidfixture",
        "unsafe name/path",
    }
    assert active == expected_active | {"dupfixture"}
    healthy_safe = {
        row["name"]
        for row in rows
        if row["status"] == "healthy" and row["kind"] == "entry-point" and row["name"]
    }
    assert healthy_safe == (expected_active | {"dupfixture"}) - {"unsafe name/path"}
    assert any(
        row["status"] == "healthy" and row["name"] is None and row["kind"] == "entry-point"
        for row in rows
    )
    assert not any(
        row["status"] == "healthy" and row["name"] in ("brokenfixture", "wrongfixture")
        for row in rows
    )


def test_class_check_exception_matches_registry_exclusion(launcher, tmp_path):
    root = tmp_path / "classraise"
    root.mkdir()
    write_dist(
        root,
        dist_name="q23-classraise",
        entry_points=[("classraisefixture", "class_raise_fixture:ObjectInstance")],
        modules={"class_raise_fixture.py": CLASS_RAISE_SOURCE},
    )
    markers = tmp_path / "markers"
    result = run_cli(launcher, root, ["adapters", "--diagnose", "--json"], marker_dir=markers)
    assert result.returncode == 1
    assert result.stderr == b""
    assert b"CANARY_CLASSCHECK" not in result.stdout + result.stderr
    rows = parse_json(result)["adapters"]
    row = next(item for item in rows if item["name"] == "classraisefixture")
    assert row["status"] == "invalid-adapter"

    # Normal discovery propagates the unwrapped class-check exception, so this
    # fixture is deliberately excluded from registry-parity assertions.
    normal = run_cli(launcher, root, ["adapters"])
    assert normal.returncode != 0
    assert b"CANARY_CLASSCHECK" in normal.stderr


def test_spy_methods_are_never_called_and_diagnosis_writes_nothing(launcher, tmp_path):
    root = tmp_path / "spy"
    root.mkdir()
    empty_cwd = tmp_path / "cwd"
    empty_cwd.mkdir()
    markers = tmp_path / "markers"
    write_dist(
        root,
        dist_name="q23-spy",
        entry_points=[("spyfixture", "spy_fixture:Adapter")],
        modules={"spy_fixture.py": SPY_SOURCE},
    )
    result = run_cli(
        launcher,
        root,
        ["adapters", "--diagnose", "--json"],
        marker_dir=markers,
        cwd=empty_cwd,
    )
    assert result.returncode == 0
    assert result.stderr == b""
    assert (markers / "spy_import.marker").is_file()
    assert list(empty_cwd.iterdir()) == []
    rows = {row["name"]: row["status"] for row in parse_json(result)["adapters"]}
    assert rows == {"generic": "healthy", "spyfixture": "healthy"}


def test_bad_metadata_canary_and_invalid_metadata_bytes(launcher, tmp_path):
    root = tmp_path / "badmeta"
    root.mkdir()
    write_dist(
        root,
        dist_name="q23-badmeta",
        entry_points=[("badmetafixture", "healthy_fixture:Adapter")],
        metadata_name="CANARY_DIST_9f/private/secret",
        metadata_version="0.0.1 CANARY_VERSION_9f/private/secret",
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="badmetafixture")},
    )
    write_dist(
        root,
        dist_name="q23-badrawmeta",
        entry_points=[("rawmetafixture", "healthy_fixture:Adapter")],
        raw_metadata=b"Metadata-Version: 2.1\nName: \xff\xfe\nVersion: 0.0.1\n",
        modules={"healthy_fixture.py": HEALTHY_SOURCE.format(name="rawmetafixture")},
    )
    result = run_cli(launcher, root, ["adapters", "--diagnose", "--json"])
    assert result.returncode == 0
    assert result.stderr == b""
    assert b"CANARY" not in result.stdout + result.stderr
    rows = {row["name"]: row for row in parse_json(result)["adapters"]}
    assert rows["badmetafixture"]["status"] == "healthy"
    assert rows["badmetafixture"]["distribution"] is None
    assert rows["badmetafixture"]["version"] is None
    assert rows["rawmetafixture"]["status"] == "healthy"
    assert rows["rawmetafixture"]["distribution"] is None
    assert rows["rawmetafixture"]["version"] is None
    text = run_cli(launcher, root, ["adapters", "--diagnose"])
    assert text.returncode == 0
    assert "badmetafixture  healthy  installed entry point" in text.stdout.decode("utf-8")
    assert "rawmetafixture  healthy  installed entry point" in text.stdout.decode("utf-8")


def test_wheel_fixture_package_discovery(launcher, tmp_path):
    root = tmp_path / "wheel"
    wheel_site = root / "site0"
    wheel_site.mkdir(parents=True)
    wheel_path = root / "q23_wheel_fixture-0.0.1-py3-none-any.whl"
    with zipfile.ZipFile(wheel_path, "w") as archive:
        archive.writestr(
            "wheel_fixture.py",
            HEALTHY_SOURCE.format(name="wheelfixture"),
        )
        archive.writestr(
            "q23_wheel_fixture-0.0.1.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: q23-wheel-fixture\nVersion: 0.0.1\n",
        )
        archive.writestr(
            "q23_wheel_fixture-0.0.1.dist-info/WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr(
            "q23_wheel_fixture-0.0.1.dist-info/entry_points.txt",
            "[runevidence.adapters]\nwheelfixture = wheel_fixture:Adapter\n",
        )
    with zipfile.ZipFile(wheel_path) as archive:
        archive.extractall(wheel_site)
    result = run_cli(launcher, root, ["adapters", "--diagnose", "--json"])
    assert result.returncode == 0
    doc = parse_json(result)
    wheel_row = next(row for row in doc["adapters"] if row["name"] == "wheelfixture")
    assert wheel_row == {
        "name": "wheelfixture",
        "kind": "entry-point",
        "status": "healthy",
        "distribution": "q23-wheel-fixture",
        "version": "0.0.1",
    }


def test_legacy_flagmark_and_module_entry_parity_for_diagnosis(launcher, tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    build_matrix(root)
    cases = [
        ["adapters"],
        ["adapters", "--json"],
        ["adapters", "--diagnose"],
        ["adapters", "--diagnose", "--json"],
        ["adapters", "--diagnose", "--adapter", "healthyfixture", "--json"],
        ["adapters", "--diagnose", "--adapter", "generic", "--json"],
        ["adapters", "--diagnose", "--adapter", "dupfixture", "--json"],
        ["adapters", "--diagnose", "--adapter", "missingfixture"],
        ["adapters", "--adapter", "unsafe name/path"],
        ["adapters", "--adapter", "unsafe name/path", "--json"],
        ["adapters", "--diagnose", "--adapter", "unsafe name/path", "--json"],
        ["adapters", "--diagnose", "--adapter", "bad name/path"],
        ["adapters", "--diagnose", "--adapter", "bad name/path", "--json"],
    ]
    for args in cases:
        results = [
            run_cli(launcher, root, args, mode=mode)
            for mode in ("legacy", "flagmark", "python-m")
        ]
        assert results[0].returncode == results[1].returncode == results[2].returncode
        assert results[0].stdout == results[1].stdout == results[2].stdout
        assert results[0].stderr == results[1].stderr == results[2].stderr
    cap_root = tmp_path / "cap"
    cap_root.mkdir()
    write_dist(
        cap_root,
        dist_name="q23-parity-cap",
        entry_points=[(f"pcap{index:02d}", "cap_fixture:Adapter") for index in range(257)],
        modules={"cap_fixture.py": CAP_SOURCE},
    )
    for args in (["adapters", "--diagnose"], ["adapters", "--diagnose", "--json"]):
        results = [
            run_cli(launcher, cap_root, args, mode=mode)
            for mode in ("legacy", "flagmark", "python-m")
        ]
        assert results[0].returncode == results[1].returncode == results[2].returncode == 2
        assert results[0].stdout == results[1].stdout == results[2].stdout
        assert results[0].stderr == results[1].stderr == results[2].stderr


def test_platform_named_fixture_adapters_are_healthy_without_capability_probe(launcher, tmp_path):
    root = tmp_path / "platform"
    root.mkdir()
    for name in ("keras", "lightning", "sacred", "wandb"):
        write_dist(
            root,
            site=0,
            dist_name=f"q23-platform-{name}",
            entry_points=[(name, f"{name}_fixture:Adapter")],
            modules={f"{name}_fixture.py": HEALTHY_SOURCE.format(name=name)},
        )
    result = run_cli(launcher, root, ["adapters", "--diagnose", "--json"])
    assert result.returncode == 0
    rows = {row["name"]: row["status"] for row in parse_json(result)["adapters"]}
    assert rows == {
        "generic": "healthy",
        "keras": "healthy",
        "lightning": "healthy",
        "sacred": "healthy",
        "wandb": "healthy",
    }


def test_default_commands_never_import_or_call_diagnosis(tmp_path, monkeypatch, capsys):
    import runevidence.adapters as adapters_mod

    fake = ModuleType("runevidence.adapters.diagnosis")

    def explode(*args, **kwargs):
        raise AssertionError("diagnosis must not be called on default paths")

    fake.run = explode
    monkeypatch.setitem(sys.modules, "runevidence.adapters.diagnosis", fake)
    monkeypatch.setattr(adapters_package, "diagnosis", fake, raising=False)

    assert main(["adapters"]) == 0
    captured = capsys.readouterr()
    assert "generic" in captured.out
    assert main(["adapters", "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["format"] == "runevidence-adapters-v1"

    # Ordinary registry discovery does not touch the diagnostic module.
    assert "generic" in adapters_mod.available_adapters()

    # Ordinary validate, init and adapter-tags keep their existing code path.
    import shutil

    experiment = tmp_path / "experiment"
    shutil.copytree(EXAMPLE_EXPERIMENT, experiment)
    assert main(["validate", str(experiment)]) == 0
    capsys.readouterr()
    init_dir = tmp_path / "init"
    init_dir.mkdir()
    (init_dir / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    assert main(["init", str(init_dir)]) == 0
    capsys.readouterr()
    tags_target = tmp_path / "tags"
    shutil.copytree(REPO / "examples" / "tensorboard-scalars", tags_target)
    assert main(["adapter-tags", str(tags_target), "--adapter", "generic"]) == 2
    capsys.readouterr()

    # Removing the cached diagnostic module and running default commands
    # leaves it unimported.
    monkeypatch.delitem(sys.modules, "runevidence.adapters.diagnosis", raising=False)
    monkeypatch.delattr(adapters_package, "diagnosis", raising=False)
    assert main(["adapters"]) == 0
    capsys.readouterr()
    assert "runevidence.adapters.diagnosis" not in sys.modules
    assert main(["validate", str(experiment)]) == 0
    capsys.readouterr()
    assert main(["adapter-tags", str(tags_target), "--adapter", "generic"]) == 2
    capsys.readouterr()
    assert "runevidence.adapters.diagnosis" not in sys.modules


def test_adapters_diagnose_parser_grammar_only():
    from runevidence.cli import build_parser

    parser = build_parser()
    parsed = parser.parse_args(
        ["adapters", "--diagnose", "--json", "--adapter", "healthyfixture"]
    )
    assert parsed.command == "adapters"
    assert parsed.diagnose is True
    assert parsed.json is True
    assert parsed.adapter == "healthyfixture"
    default = parser.parse_args(["adapters"])
    assert default.diagnose is False
    assert default.json is False
    assert default.adapter is None
    for bad in ("--verbose", "--traceback", "--raw"):
        with pytest.raises(SystemExit) as caught:
            parser.parse_args(["adapters", "--diagnose", bad])
        assert caught.value.code == 2


def test_diagnosis_docs_contract_mentions_flags_statuses_and_limits():
    cli_reference = (REPO / "docs" / "cli-reference.md").read_text(encoding="utf-8")
    adapters_doc = (REPO / "docs" / "adapters.md").read_text(encoding="utf-8")
    for needle in ("--diagnose", "--adapter", "runevidence-adapters-diagnosis-v1"):
        assert needle in cli_reference
    for status in (
        "healthy",
        "missing-dependency",
        "import-failed",
        "malformed-entry-point",
        "invalid-adapter",
        "built-in-conflict",
        "duplicate-name",
        "absent",
    ):
        assert status in adapters_doc
    for needle in (
        "Diagnosing adapter discovery",
        "missing-dependency",
        "SystemExit",
        "stdout",
        "stderr",
        "os._exit",
        "entry points",
        "trusted",
    ):
        assert needle in adapters_doc
