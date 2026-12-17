"""Packaging metadata for the coordinated FlagMark distribution rename.

The public distribution names are ``flagmark`` and ``flagmark-<tool>``, while
the importable packages stay ``runevidence`` and ``runevidence_<tool>`` and the
adapter entry-point group stays ``runevidence.adapters``.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
from pathlib import Path

import runevidence

REPO = Path(__file__).resolve().parents[1]
VERSION = "0.2.0a1"

CORE_SCRIPTS = {
    "runevidence": "runevidence.cli:main",
    "rungraph": "runevidence.rungraph_cli:main",
    "flagmark": "runevidence.flagmark_cli:main",
}

ADAPTERS = {
    "hydra": "HydraAdapter",
    "mlflow": "MlflowAdapter",
    "tensorboard": "TensorboardAdapter",
    "sacred": "SacredAdapter",
    "keras": "KerasAdapter",
    "lightning": "LightningAdapter",
    "wandb": "WandbAdapter",
}
ADAPTER_EXTRA_DEPS = {
    "hydra": ["PyYAML>=6"],
    "mlflow": ["PyYAML>=6"],
    "tensorboard": [],
    "sacred": [],
    "keras": [],
    "lightning": [],
    "wandb": ["PyYAML>=6"],
}
PROJECT_URLS = {
    "Homepage": "https://github.com/shihaab453/flagmark",
    "Repository": "https://github.com/shihaab453/flagmark",
    "Issues": "https://github.com/shihaab453/flagmark/issues",
}


def _toml_subset(path: Path) -> dict[str, dict[str, object]]:
    """Read the single-line tables this test needs from a pyproject.toml.

    Python 3.10, which the package supports, has no ``tomllib`` in the standard
    library and the dev extra does not install ``tomli``. The metadata checked
    here uses quoted scalars and one-line arrays, which ``ast.literal_eval``
    reads directly.
    """
    tables: dict[str, dict[str, object]] = {}
    section = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            tables.setdefault(section, {})
            continue
        if section is None:
            continue
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if value.startswith("[") and not value.endswith("]"):
            continue
        try:
            tables[section][key] = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            continue
    return tables


def _core_project() -> dict[str, object]:
    return _toml_subset(REPO / "pyproject.toml")["project"]


def _adapter_project(tool: str) -> dict[str, object]:
    path = REPO / "packages" / f"runevidence-{tool}" / "pyproject.toml"
    return _toml_subset(path)["project"]


def _adapter_tables(tool: str) -> dict[str, dict[str, object]]:
    path = REPO / "packages" / f"runevidence-{tool}" / "pyproject.toml"
    return _toml_subset(path)


def test_eight_pyproject_names_and_versions():
    core_tables = _toml_subset(REPO / "pyproject.toml")
    core = core_tables["project"]
    assert core["name"] == "flagmark"
    assert core["version"] == VERSION
    assert str(core["description"]).startswith("FlagMark")
    assert "flagmark" in core["keywords"]
    assert core_tables["project.urls"] == PROJECT_URLS
    for tool in ADAPTERS:
        project = _adapter_project(tool)
        assert project["name"] == f"flagmark-{tool}"
        assert project["version"] == VERSION
        assert str(project["description"]).startswith("FlagMark adapter for ")
        assert "flagmark" in project["keywords"]
        assert "runevidence" not in project["keywords"]
        assert _adapter_tables(tool)["project.urls"] == PROJECT_URLS


def test_every_adapter_requires_the_flagmark_range_and_keeps_its_other_deps():
    for tool in ADAPTERS:
        dependencies = _adapter_project(tool)["dependencies"]
        assert isinstance(dependencies, list)
        assert dependencies[0] == "flagmark>=0.2.0a1,<0.3.0"
        assert dependencies[1:] == ADAPTER_EXTRA_DEPS[tool]
        assert not any(
            str(dep).split(";")[0].strip().lower().startswith("runevidence")
            for dep in dependencies
        )


def test_core_console_scripts_and_targets():
    scripts = _toml_subset(REPO / "pyproject.toml")["project.scripts"]
    assert scripts == CORE_SCRIPTS


def test_adapter_entry_point_group_and_names():
    for tool, adapter_class in ADAPTERS.items():
        tables = _adapter_tables(tool)
        entry_tables = {
            name: table
            for name, table in tables.items()
            if name.startswith("project.entry-points")
        }
        assert set(entry_tables) == {'project.entry-points."runevidence.adapters"'}
        group = entry_tables['project.entry-points."runevidence.adapters"']
        assert group == {tool: f"runevidence_{tool}:{adapter_class}"}


def test_dunder_versions_match_pyproject_versions(monkeypatch):
    assert runevidence.__version__ == _core_project()["version"] == VERSION
    for tool in ADAPTERS:
        src = REPO / "packages" / f"runevidence-{tool}" / "src"
        monkeypatch.syspath_prepend(str(src))
        module = importlib.import_module(f"runevidence_{tool}")
        assert module.__version__ == _adapter_project(tool)["version"] == VERSION


def test_flagmark_cli_version_prints_flagmark_0_2_0a1():
    completed = subprocess.run(
        [sys.executable, "-m", "runevidence.flagmark_cli", "--version"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == f"flagmark {VERSION}\n"
    assert completed.stderr == ""
