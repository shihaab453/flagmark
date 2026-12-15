"""Pins for the Trusted Publishing release workflow.

``.github/workflows/release.yml`` builds the eight distributions from a pushed
tag, publishes the core package before the adapters to TestPyPI and then PyPI,
and verifies both installs in fresh environments. Every publishing step uses
OIDC and the official PyPI action.

The checks below read the workflow as parsed YAML and as raw text. The parsed
view catches a misindented key or a changed grant. The text view catches the
raw ``on`` key spelling, the version comment beside each pinned action, and the
absence of a softening key anywhere in the file. Each pin is a plain function
over a workflow path, so the mutation nodes at the end can point every pin at a
scratch copy with one defense removed and prove that the pin fails.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Callable

import pytest

yaml = pytest.importorskip(
    "yaml",
    reason=(
        "PyYAML comes from the adapter packages that the CI test job installs "
        "before pytest; a local install of the dev extra alone does not "
        "provide it"
    ),
    exc_type=ImportError,
)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

JOB_ORDER = [
    "build",
    "publish-testpypi",
    "verify-testpypi",
    "publish-pypi",
    "verify-pypi",
]
NEEDS = {
    "publish-testpypi": "build",
    "verify-testpypi": "publish-testpypi",
    "publish-pypi": "verify-testpypi",
    "verify-pypi": "publish-pypi",
}
PUBLISH_JOBS = ("publish-testpypi", "publish-pypi")

INSTALL_TESTPYPI_STEP = "Install from TestPyPI in a fresh environment"
INSTALL_PYPI_STEP = "Install from PyPI in a fresh environment"
VERIFY_TESTPYPI_STEP = "Verify the TestPyPI install"
VERIFY_PYPI_STEP = "Verify the PyPI install"
BUILD_SMOKE_STEP = "Smoke-test the built artifacts in a fresh environment"
VERSION_STEP_NAME = "Verify tag matches all eight package versions"
RETRY_LOOP = "for attempt in 1 2 3 4 5 6; do"
RETRY_SLEEP = "sleep 15"
TWINE_COMMAND = (
    'python -m twine check --strict "$dist/flagmark/"* "$dist/adapters/"*'
)
VERSION_ACTIVE_LINES = (
    "python - <<'PY'",
    "import os",
    "from pathlib import Path",
    "import tomllib",
    'projects = [Path("pyproject.toml"), *sorted(Path("packages").glob("*/pyproject.toml"))]',
    "if len(projects) != 8:",
    "unique = sorted(set(versions.values()))",
    "if len(unique) != 1:",
    "version = unique[0]",
    'tag = os.environ["TAG"]',
    'if tag != f"v{version}":',
    "PY",
)
VERSION_AGREEMENT_LINES = (
    "if len(unique) != 1:",
    'raise SystemExit(f"package versions disagree: {versions}")',
)
METADATA_ACTIVE_LINES = (
    '"$venv/bin/python" - <<\'PY\'',
    "import importlib.metadata",
    'if (dist.metadata["Name"] or "").lower().startswith("runevidence")',
    'sys.exit(f"legacy runevidence distributions installed: {names}")',
    'print("no runevidence distributions installed")',
)
TESTPYPI_INDEX = "https://test.pypi.org/simple/"
PYPI_INDEX = "https://pypi.org/simple/"
TESTPYPI_PACKAGES = (
    "flagmark",
    "flagmark-hydra",
    "flagmark-mlflow",
    "flagmark-tensorboard",
    "flagmark-sacred",
    "flagmark-keras",
    "flagmark-lightning",
    "flagmark-wandb",
)

# Exact parsed run bodies, keyed by step name. A sha256 pins every character
# of the parsed YAML string, so an added command such as an early exit fails
# even when all the old line checks still pass.
RUN_SCRIPT_SHA256 = {
    "Verify tag matches all eight package versions": (
        "0519e8628cf8d3d9926e5d0edefc42a75690d56e5f90bd97c77f3086cc25a4bb"
    ),
    "Build and check all distributions": (
        "3af81c0e430bcfd521f8d9c0e0b14a8541020fc9f3b9c0a57f1b8154cba90f89"
    ),
    "Smoke-test the built artifacts in a fresh environment": (
        "832883f26e56c9743728db1f5430d122d230d9853b176831ada42e894584e9eb"
    ),
    "Install from TestPyPI in a fresh environment": (
        "05fa2d421deb949db111e0bf8c2ae2c73105f8eacd18a666f43ae56f3597f1ad"
    ),
    "Verify the TestPyPI install": (
        "0c7b6f1b258d8c011fb475bf9d2f2db17a6ad3d9d9584127a06b143fdf1f5abc"
    ),
    "Install from PyPI in a fresh environment": (
        "e4ac2a01b61f101492c270913edca8d788c04d8b485596ffba16eef2eb78c9c1"
    ),
    "Verify the PyPI install": (
        "41a72afb9b96e95bebfcf065adffdc7dee7e1cd4fe0fec838a77b867d1a91788"
    ),
}

# Exact ordered step labels for every job. A named step uses its name; an
# unnamed action step uses its action name with a fixed prefix, so removing or
# reordering any step changes the tuple.
STEP_ORDER = {
    "build": (
        "uses:actions/checkout",
        "uses:actions/setup-python",
        "Verify tag matches all eight package versions",
        "Build and check all distributions",
        "Smoke-test the built artifacts in a fresh environment",
        "Upload core distributions",
        "Upload adapter distributions",
        "Upload checksum manifest",
    ),
    "publish-testpypi": (
        "Download core distributions",
        "Download adapter distributions",
        "Publish core to TestPyPI",
        "Publish adapters to TestPyPI",
    ),
    "verify-testpypi": (
        "uses:actions/setup-python",
        "Install from TestPyPI in a fresh environment",
        "Verify the TestPyPI install",
    ),
    "publish-pypi": (
        "Download core distributions",
        "Download adapter distributions",
        "Publish core to PyPI",
        "Publish adapters to PyPI",
    ),
    "verify-pypi": (
        "uses:actions/checkout",
        "uses:actions/setup-python",
        "Install from PyPI in a fresh environment",
        "Verify the PyPI install",
    ),
}

# Exact uses string and exact with mapping for every action step in every job.
# Dict equality pins both the input keys and their values, so no extra input
# such as password, user, skip-existing, repository-url, packages-dir or
# persist-credentials can be added or changed silently.
ACTION_STEP_PINS = {
    "build": {
        "uses:actions/checkout": (
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            {"persist-credentials": False},
        ),
        "uses:actions/setup-python": (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            {"python-version": "3.12"},
        ),
        "Upload core distributions": (
            "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            {
                "name": "dist-core",
                "path": "${{ runner.temp }}/dist/flagmark/",
                "if-no-files-found": "error",
            },
        ),
        "Upload adapter distributions": (
            "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            {
                "name": "dist-adapters",
                "path": "${{ runner.temp }}/dist/adapters/",
                "if-no-files-found": "error",
            },
        ),
        "Upload checksum manifest": (
            "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            {
                "name": "sha256sums",
                "path": "${{ runner.temp }}/dist/SHA256SUMS",
                "if-no-files-found": "error",
            },
        ),
    },
    "publish-testpypi": {
        "Download core distributions": (
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
            {"name": "dist-core", "path": "dist-core"},
        ),
        "Download adapter distributions": (
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
            {"name": "dist-adapters", "path": "dist-adapters"},
        ),
        "Publish core to TestPyPI": (
            "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
            {
                "repository-url": "https://test.pypi.org/legacy/",
                "packages-dir": "dist-core/",
            },
        ),
        "Publish adapters to TestPyPI": (
            "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
            {
                "repository-url": "https://test.pypi.org/legacy/",
                "packages-dir": "dist-adapters/",
            },
        ),
    },
    "verify-testpypi": {
        "uses:actions/setup-python": (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            {"python-version": "3.12"},
        ),
    },
    "publish-pypi": {
        "Download core distributions": (
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
            {"name": "dist-core", "path": "dist-core"},
        ),
        "Download adapter distributions": (
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
            {"name": "dist-adapters", "path": "dist-adapters"},
        ),
        "Publish core to PyPI": (
            "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
            {"packages-dir": "dist-core/"},
        ),
        "Publish adapters to PyPI": (
            "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
            {"packages-dir": "dist-adapters/"},
        ),
    },
    "verify-pypi": {
        "uses:actions/checkout": (
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            {"persist-credentials": False},
        ),
        "uses:actions/setup-python": (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            {"python-version": "3.12"},
        ),
    },
}

# Exact needs value for every job, with None meaning no needs key.
JOB_NEEDS_PINS = {
    "build": None,
    "publish-testpypi": "build",
    "verify-testpypi": "publish-testpypi",
    "publish-pypi": "verify-testpypi",
    "verify-pypi": "publish-pypi",
}

# Exact execution metadata surface. The workflow and every job forbid env,
# defaults, container and services keys; only the tag/version step has an env
# mapping, and only run steps carry shell: bash.
WORKFLOW_KEYS = frozenset({"name", "on", "permissions", "jobs"})
JOB_FIELDS = {
    "build": {
        "name": "build distributions",
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 20,
        "needs": None,
        "environment": None,
        "permissions": None,
    },
    "publish-testpypi": {
        "name": "publish to TestPyPI",
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 10,
        "needs": "build",
        "environment": {
            "name": "testpypi",
            "url": "https://test.pypi.org/p/flagmark",
        },
        "permissions": {"id-token": "write"},
    },
    "verify-testpypi": {
        "name": "verify TestPyPI installation",
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 15,
        "needs": "publish-testpypi",
        "environment": None,
        "permissions": None,
    },
    "publish-pypi": {
        "name": "publish to PyPI",
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 10,
        "needs": "verify-testpypi",
        "environment": {
            "name": "pypi",
            "url": "https://pypi.org/p/flagmark",
        },
        "permissions": {"id-token": "write"},
    },
    "verify-pypi": {
        "name": "verify PyPI installation",
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 15,
        "needs": "publish-pypi",
        "environment": None,
        "permissions": None,
    },
}
JOB_KEYS = {
    "build": frozenset({"name", "runs-on", "timeout-minutes", "steps"}),
    "publish-testpypi": frozenset(
        {
            "name",
            "needs",
            "runs-on",
            "timeout-minutes",
            "environment",
            "permissions",
            "steps",
        }
    ),
    "verify-testpypi": frozenset(
        {"name", "needs", "runs-on", "timeout-minutes", "steps"}
    ),
    "publish-pypi": frozenset(
        {
            "name",
            "needs",
            "runs-on",
            "timeout-minutes",
            "environment",
            "permissions",
            "steps",
        }
    ),
    "verify-pypi": frozenset(
        {"name", "needs", "runs-on", "timeout-minutes", "steps"}
    ),
}
STEP_ENV_PINS = {
    ("build", VERSION_STEP_NAME): {"TAG": "${{ github.ref_name }}"},
}
STEP_KEYS = {
    "build": {
        "uses:actions/checkout": frozenset({"uses", "with"}),
        "uses:actions/setup-python": frozenset({"uses", "with"}),
        VERSION_STEP_NAME: frozenset({"name", "shell", "env", "run"}),
        "Build and check all distributions": frozenset({"name", "shell", "run"}),
        "Smoke-test the built artifacts in a fresh environment": frozenset(
            {"name", "shell", "run"}
        ),
        "Upload core distributions": frozenset({"name", "uses", "with"}),
        "Upload adapter distributions": frozenset({"name", "uses", "with"}),
        "Upload checksum manifest": frozenset({"name", "uses", "with"}),
    },
    "publish-testpypi": {
        "Download core distributions": frozenset({"name", "uses", "with"}),
        "Download adapter distributions": frozenset({"name", "uses", "with"}),
        "Publish core to TestPyPI": frozenset({"name", "uses", "with"}),
        "Publish adapters to TestPyPI": frozenset({"name", "uses", "with"}),
    },
    "verify-testpypi": {
        "uses:actions/setup-python": frozenset({"uses", "with"}),
        INSTALL_TESTPYPI_STEP: frozenset({"name", "shell", "run"}),
        VERIFY_TESTPYPI_STEP: frozenset({"name", "shell", "run"}),
    },
    "publish-pypi": {
        "Download core distributions": frozenset({"name", "uses", "with"}),
        "Download adapter distributions": frozenset({"name", "uses", "with"}),
        "Publish core to PyPI": frozenset({"name", "uses", "with"}),
        "Publish adapters to PyPI": frozenset({"name", "uses", "with"}),
    },
    "verify-pypi": {
        "uses:actions/checkout": frozenset({"uses", "with"}),
        "uses:actions/setup-python": frozenset({"uses", "with"}),
        INSTALL_PYPI_STEP: frozenset({"name", "shell", "run"}),
        VERIFY_PYPI_STEP: frozenset({"name", "shell", "run"}),
    },
}

# The release pins resolved for each action. The version comment beside a
# pinned action must match the version recorded here.
EXPECTED_ACTIONS = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/setup-python": (
        "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "v7.1.0",
    ),
    "actions/upload-artifact": (
        "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
        "v7.0.2",
    ),
    "actions/download-artifact": (
        "9000827ccba6bdab643e8b6fd33ac0654aef8333",
        "v8.0.2",
    ),
    "pypa/gh-action-pypi-publish": (
        "7245906fb61fa33a13554f9d5fb856fe61758086",
        "v1.14.3",
    ),
}

USES_LINE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^#\s]+)\s+#\s*(\S+)\s*$")
USES_MARKER = re.compile(r"^\s*(?:-\s*)?uses:")
USES_REF = re.compile(r"^([^@\s]+)@([0-9a-f]{40})$")
TOP_LEVEL_KEY = re.compile(r"^(?P<key>[^\s#][^:]*?)\s*:")
WRITE_LINE = re.compile(r":\s*write\s*(?:#.*)?$")


def _load(path: Path = WORKFLOW) -> tuple[dict[Any, Any], str]:
    text = path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert isinstance(workflow, dict), f"{path} does not parse as a mapping"
    return workflow, text


def _on_key(workflow: dict[Any, Any], text: str) -> Any:
    keys = [key for key in (True, "on") if key in workflow]
    assert len(keys) == 1, f"no single trigger key: {sorted(map(repr, workflow))}"
    tokens = []
    for line in text.splitlines():
        if not line or line[0] in " \t#":
            continue
        match = TOP_LEVEL_KEY.match(line)
        if match is not None:
            token = match.group("key").strip()
            if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
                token = token[1:-1]
            tokens.append(token)
    assert tokens.count("on") == 1, f"trigger key must be spelled on: {tokens!r}"
    assert not any(token.lower() in {"true", "yes", "y"} for token in tokens), (
        f"a top-level key uses a boolean spelling: {tokens!r}"
    )
    return keys[0]


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps = job.get("steps")
    assert isinstance(steps, list) and steps, f"job has no steps: {job!r}"
    assert all(isinstance(step, dict) for step in steps), f"step is not a mapping: {steps!r}"
    return steps


def _step_label(step: dict[str, Any]) -> str:
    name = step.get("name")
    if isinstance(name, str) and name:
        return name
    uses = step.get("uses")
    if isinstance(uses, str) and uses:
        return f"uses:{uses.split('@', 1)[0]}"
    raise AssertionError(f"step has neither name nor uses: {step!r}")


def _mappings(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _mappings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _mappings(item)


def _active_lines(body: str) -> list[str]:
    return [
        line.strip()
        for line in body.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _shell_commands(body: str) -> list[str]:
    commands: list[str] = []
    current = ""
    for line in _active_lines(body):
        current = f"{current} {line}".strip() if current else line
        if current.endswith("\\"):
            current = current[:-1].rstrip()
            continue
        commands.append(current)
        current = ""
    if current:
        commands.append(current)
    return commands


def _check_trigger(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    key = _on_key(workflow, text)
    triggers = workflow[key]
    assert triggers == {"push": {"tags": ["v*"]}}, (
        "the trigger must be a tag-only v* push trigger: "
        f"{triggers!r}"
    )


def _check_permissions(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    assert workflow.get("permissions") == {"contents": "read"}, (
        "top-level permissions must be contents: read only: "
        f"{workflow.get('permissions')!r}"
    )
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    for job_name, job in jobs.items():
        permissions = job.get("permissions")
        if job_name in PUBLISH_JOBS:
            assert permissions == {"id-token": "write"}, (
                f"{job_name} must request id-token: write only: {permissions!r}"
            )
        else:
            assert permissions in (None, {"contents": "read"}), (
                f"{job_name} must stay read-only: {permissions!r}"
            )
    write_lines = [
        line.strip()
        for line in text.splitlines()
        if WRITE_LINE.search(line)
    ]
    assert write_lines == ["id-token: write", "id-token: write"], (
        "id-token: write is the only write grant allowed, on the two publish "
        f"jobs: {write_lines!r}"
    )


def _check_environments(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    found = {}
    for job_name, job in workflow["jobs"].items():
        environment = job.get("environment")
        if environment is None:
            continue
        name = environment.get("name") if isinstance(environment, dict) else environment
        found[job_name] = name
    assert found == {"publish-testpypi": "testpypi", "publish-pypi": "pypi"}, (
        f"environment names must be testpypi and pypi on the publish jobs: {found!r}"
    )


def _check_pinned_actions(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    raw_uses = [line for line in text.splitlines() if USES_MARKER.match(line)]
    assert raw_uses, "the workflow has no action steps"
    raw_refs = []
    for line in raw_uses:
        match = USES_LINE.match(line)
        assert match is not None, (
            "every action must pin a 40-hex commit SHA with a version comment: "
            f"{line!r}"
        )
        ref, comment = match.groups()
        parsed = USES_REF.match(ref)
        assert parsed is not None, (
            "every action must pin a 40-hex commit SHA with a version comment: "
            f"{line!r}"
        )
        action, sha = parsed.groups()
        assert action in EXPECTED_ACTIONS, f"unexpected action {action!r}"
        expected_sha, expected_version = EXPECTED_ACTIONS[action]
        assert sha == expected_sha, f"{action} SHA changed: {sha!r}"
        assert comment == expected_version, (
            "every action must pin a 40-hex commit SHA with a version comment: "
            f"{line!r}"
        )
        raw_refs.append(ref)
    parsed_uses = []
    seen_actions = set()
    for job_name, job in workflow["jobs"].items():
        for index, step in enumerate(_steps(job)):
            uses = step.get("uses")
            if uses is None:
                continue
            assert isinstance(uses, str), f"{job_name} step {index} uses is not a string"
            assert USES_REF.match(uses) is not None, (
                "every action must pin a 40-hex commit SHA with a version comment: "
                f"{job_name} step {index} uses {uses!r}"
            )
            parsed_uses.append(uses)
            seen_actions.add(uses.split("@", 1)[0])
    assert parsed_uses == raw_refs, (
        f"parsed action steps differ from raw uses lines: {parsed_uses!r} != {raw_refs!r}"
    )
    assert seen_actions == set(EXPECTED_ACTIONS), (
        f"action names differ from the pinned set: {sorted(seen_actions)}"
    )


def _check_checkout_credentials(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    checkout_jobs = []
    for job_name, job in workflow["jobs"].items():
        for index, step in enumerate(_steps(job)):
            uses = step.get("uses")
            if not isinstance(uses, str) or not uses.startswith("actions/checkout@"):
                continue
            checkout_jobs.append(job_name)
            assert step.get("with") == {"persist-credentials": False}, (
                f"{job_name} step {index} checkout must set persist-credentials: false: "
                f"{step.get('with')!r}"
            )
    assert sorted(checkout_jobs) == ["build", "verify-pypi"], (
        f"checkout steps appear only in build and verify-pypi: {checkout_jobs!r}"
    )


def _check_no_credentials(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    forbidden = ("password", "token", "secret")
    for mapping in _mappings(workflow):
        for key, value in mapping.items():
            lowered = str(key).lower()
            if lowered == "id-token":
                continue
            assert not any(word in lowered for word in forbidden), (
                "no password, token or secret references are allowed: "
                f"key {key!r}"
            )
            if isinstance(value, str):
                assert not any(word in value.lower() for word in forbidden), (
                    "no password, token or secret references are allowed: "
                    f"{key!r} = {value!r}"
                )
    scrubbed = text.replace("id-token", "id-oidc").lower()
    for word in forbidden:
        assert word not in scrubbed, (
            f"no password, token or secret references are allowed: raw text contains {word!r}"
        )


def _check_no_if_keys(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    for job_name, job in jobs.items():
        assert "if" not in job, (
            f"no job or step may carry an if key: job {job_name!r}"
        )
        for index, step in enumerate(_steps(job)):
            assert "if" not in step, (
                f"no job or step may carry an if key: {job_name} step {index}"
            )
    for mapping in _mappings(workflow):
        assert "if" not in mapping, "no job or step may carry an if key"


def _check_build_job(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    job = workflow["jobs"]["build"]
    steps = _steps(job)
    active_steps = [
        (step, _active_lines(step["run"]))
        for step in steps
        if isinstance(step.get("run"), str)
    ]
    assert any(TWINE_COMMAND in lines for _, lines in active_steps), (
        "the build job must run twine check --strict on the core and adapter "
        "archives as an active uncommented command line"
    )
    version_steps = [
        (step, lines)
        for step, lines in active_steps
        if step.get("name") == VERSION_STEP_NAME
    ]
    assert len(version_steps) == 1, (
        "the build job must have one tag/version agreement step that verifies "
        "the tag equals all eight package versions"
    )
    version_step, version_lines = version_steps[0]
    assert "if" not in version_step, (
        "the tag/version agreement step must not carry an if key; the build job "
        "must verify the tag equals all eight package versions"
    )
    for expected_line in VERSION_AGREEMENT_LINES:
        assert expected_line in version_lines, (
            "the build job must check that the eight package versions agree: "
            f"missing active line {expected_line!r}"
        )
    for expected_line in VERSION_ACTIVE_LINES:
        assert expected_line in version_lines, (
            "the build job must verify the tag equals all eight package versions "
            "by running the active tag/version agreement step: "
            f"missing active line {expected_line!r}"
        )
    uploads = [
        step
        for step in steps
        if isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/upload-artifact@")
    ]
    assert [
        step.get("with", {}).get("name") for step in uploads
    ] == ["dist-core", "dist-adapters", "sha256sums"], (
        "the build job must upload dist-core and dist-adapters in that order, "
        "then sha256sums"
    )
    for step in uploads:
        assert step["with"].get("if-no-files-found") == "error", (
            "artifact uploads must fail when no files are found"
        )


def _check_index_propagation_retries(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    for job_name, step_name in (
        ("verify-testpypi", INSTALL_TESTPYPI_STEP),
        ("verify-pypi", INSTALL_PYPI_STEP),
    ):
        assert job_name in jobs, f"{job_name} must exist in the dependency chain"
        steps = _steps(jobs[job_name])
        matches = [step for step in steps if step.get("name") == step_name]
        assert len(matches) == 1, (
            f"{job_name} must have one install step named {step_name!r}"
        )
        step = matches[0]
        assert "if" not in step, (
            f"{job_name} install step must not carry an if key"
        )
        body = step.get("run")
        assert isinstance(body, str), f"{job_name} install step must have a run body"
        active = _active_lines(body)
        assert not any(line.startswith("while ") for line in active), (
            f"{job_name} install retry must be bounded, not an unbounded loop"
        )
        loops = [line for line in active if line.startswith("for attempt in ")]
        assert loops == [RETRY_LOOP], (
            f"{job_name} install must use the bounded retry of 6 attempts: {loops!r}"
        )
        sleeps = [line for line in active if line.startswith("sleep ")]
        assert sleeps == [RETRY_SLEEP], (
            f"{job_name} install retry must sleep 15 seconds between bounded attempts: "
            f"{sleeps!r}"
        )
        for needle in (
            "installed=0",
            "installed=1",
            "break",
            'if [ "$installed" -ne 1 ]; then',
            "exit 1",
            "done",
        ):
            assert needle in active, (
                f"{job_name} install must stop after the bounded retry of 6 "
                f"attempts: missing {needle!r}"
            )


def _check_build_checksums(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    steps = _steps(workflow["jobs"]["build"])
    active = [
        line
        for step in steps
        if isinstance(step.get("run"), str)
        for line in _active_lines(step["run"])
    ]
    generate = 'sha256sum "$dist/flagmark/"* "$dist/adapters/"* > "$dist/SHA256SUMS"'
    assert generate in active, (
        "the build job must generate SHA256SUMS from all 16 core and adapter "
        "archives over the core and adapter directories"
    )
    assert 'cat "$dist/SHA256SUMS"' in active, (
        "the build job must print the SHA256SUMS hashes in the job log"
    )
    assert 'test "$(find "$dist/flagmark" -maxdepth 1 -type f | wc -l)" -eq 2' in active, (
        "the build job must check the two core archives before hashing"
    )
    assert 'test "$(find "$dist/adapters" -maxdepth 1 -type f | wc -l)" -eq 14' in active, (
        "the build job must check the fourteen adapter archives before hashing"
    )
    uploads = [
        step
        for step in steps
        if isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/upload-artifact@")
    ]
    checksum_uploads = [
        step for step in uploads if step.get("with", {}).get("name") == "sha256sums"
    ]
    assert len(checksum_uploads) == 1, (
        "the build job must upload sha256sums as its own artifact"
    )
    checksum = checksum_uploads[0]
    assert checksum.get("with", {}).get("path") == (
        "${{ runner.temp }}/dist/SHA256SUMS"
    ), (
        "the sha256sums artifact must point at the generated SHA256SUMS file: "
        f"{checksum.get('with')!r}"
    )
    assert checksum["with"].get("if-no-files-found") == "error", (
        "the sha256sums artifact upload must fail when no file is found"
    )


def _check_build_copy_sources(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    steps = _steps(workflow["jobs"]["build"])
    active = [
        line
        for step in steps
        if isinstance(step.get("run"), str)
        for line in _active_lines(step["run"])
    ]
    message = (
        "artifact copy sources must be strict: copy only the flagmark build "
        "directory into the core directory and only the seven adapter build "
        "directories into the adapters directory"
    )
    core_copies = [
        line
        for line in active
        if line.startswith("cp ") and "$dist/flagmark/" in line
    ]
    assert core_copies == ['cp "$dist/packages/flagmark/"* "$dist/flagmark/"'], message
    adapter_copies = [
        line
        for line in active
        if line.startswith("cp ") and "$dist/adapters/" in line
    ]
    assert adapter_copies == [
        'cp "$dist/packages/$name/"* "$dist/adapters/"'
    ], message
    assert (
        "for name in flagmark-hydra flagmark-mlflow flagmark-tensorboard "
        "flagmark-sacred flagmark-keras flagmark-lightning flagmark-wandb; do"
    ) in active, message


def _check_build_tag_source(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    steps = _steps(workflow["jobs"]["build"])
    matches = [step for step in steps if step.get("name") == VERSION_STEP_NAME]
    assert len(matches) == 1, (
        "the build job must have one tag/version agreement step"
    )
    step = matches[0]
    assert step.get("env") == {"TAG": "${{ github.ref_name }}"}, (
        "the tag must reach the version check only from github.ref_name through "
        f"env: {step.get('env')!r}"
    )
    body = step.get("run")
    assert isinstance(body, str), "the tag/version agreement step must have a run body"
    active = _active_lines(body)
    assert 'tag = os.environ["TAG"]' in active, (
        "the tag must reach the version check only from github.ref_name through "
        "env: the script must read TAG from the environment"
    )
    lowered = text.lower()
    for forbidden in (
        "github.event",
        "head_commit",
        "commit_message",
        "commit-message",
        "commit_msg",
    ):
        assert forbidden not in lowered, (
            "the tag must reach the version check only from github.ref_name "
            "through env and no commit-message input may be used: "
            f"found {forbidden!r}"
        )


def _check_build_smoke_active(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    steps = _steps(workflow["jobs"]["build"])
    matches = [step for step in steps if step.get("name") == BUILD_SMOKE_STEP]
    assert len(matches) == 1, "the build job must have one active smoke step"
    step = matches[0]
    assert "if" not in step, "the build smoke step must not carry an if key"
    body = step.get("run")
    assert isinstance(body, str), "the build smoke step must have a run body"
    active = _active_lines(body)
    assert active[:4] == [
        "set -euo pipefail",
        'cd "$RUNNER_TEMP"',
        'dist="$RUNNER_TEMP/dist"',
        'venv="$RUNNER_TEMP/build-venv"',
    ], "the build smoke step must run actively in a fresh environment"
    assert not any(line == "exit" or line.startswith("exit ") for line in active), (
        "the build smoke step must run actively in a fresh environment"
    )
    for needle in (
        'python -m venv "$venv"',
        '"$venv/bin/python" -m pip install "$dist/flagmark/"*.whl "$dist/adapters/"*.whl',
        '"$venv/bin/python" -m pip check',
        'test "$flagmark_version" = "flagmark $version"',
        'test "$runevidence_version" = "runevidence $version"',
        '"$venv/bin/flagmark" experiment adapters --json > "$RUNNER_TEMP/build-adapters.json"',
        'cp -r "$GITHUB_WORKSPACE/examples/generic-experiment" "$demo"',
        'output="$("$venv/bin/flagmark" experiment validate "$demo")"',
        "printf '%s\\n' \"$output\" | grep -Fx \"OK: 0 errors, 0 warnings (exit 0)\"",
    ):
        assert needle in active, (
            "the build smoke step must run actively in a fresh environment: "
            f"missing active line {needle!r}"
        )


def _check_verify_no_runevidence_distributions(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    message = (
        "both verify jobs must assert that no distribution whose name starts "
        "with runevidence is installed"
    )
    for job_name, step_name in (
        ("verify-testpypi", VERIFY_TESTPYPI_STEP),
        ("verify-pypi", VERIFY_PYPI_STEP),
    ):
        assert job_name in jobs, f"{job_name} must exist in the dependency chain"
        steps = _steps(jobs[job_name])
        matches = [step for step in steps if step.get("name") == step_name]
        assert len(matches) == 1, (
            f"{job_name} must have one verify step named {step_name!r}"
        )
        step = matches[0]
        assert "if" not in step, f"{job_name} verify step must not carry an if key"
        body = step.get("run")
        assert isinstance(body, str), f"{job_name} verify step must have a run body"
        active = _active_lines(body)
        for expected_line in METADATA_ACTIVE_LINES:
            assert expected_line in active, message


def _check_verify_testpypi_install(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and "verify-testpypi" in jobs, (
        "the verify-testpypi job must exist in the dependency chain"
    )
    steps = _steps(jobs["verify-testpypi"])
    matches = [
        step for step in steps if step.get("name") == INSTALL_TESTPYPI_STEP
    ]
    assert len(matches) == 1, (
        "verify-testpypi must have one active TestPyPI install step"
    )
    step = matches[0]
    assert "if" not in step, (
        "the verify-testpypi install step must not carry an if key"
    )
    body = step.get("run")
    assert isinstance(body, str), (
        "the verify-testpypi install step must have a run body"
    )
    assert "--extra-index-url" not in body, (
        "verify-testpypi install must not set --extra-index-url"
    )
    active = _active_lines(body)
    assert 'version="${GITHUB_REF_NAME#v}"' in active, (
        "verify-testpypi install must derive the version from the tag"
    )
    commands = _shell_commands(body)
    release_commands = [
        command for command in commands if "flagmark==$version" in command
    ]
    assert len(release_commands) == 1, (
        "verify-testpypi must have one active release install command pinning "
        "all eight distributions"
    )
    release = release_commands[0]
    assert re.search(r"(?:^|\s)--no-deps(?:\s|$)", release), (
        "verify-testpypi install must use --no-deps for the release distributions"
    )
    release_indexes = re.findall(r"--index-url\s+(\S+)", release)
    assert release_indexes == [TESTPYPI_INDEX], (
        "verify-testpypi release install must name only the TestPyPI index: "
        f"{release_indexes!r}"
    )
    for name in TESTPYPI_PACKAGES:
        token = f'"{name}==$version"'
        assert token in release, (
            "verify-testpypi must pin all eight distributions from the tag "
            f"version: missing {token}"
        )
    dependency_commands = [
        command
        for command in commands
        if '"pydantic>=2.6,<3"' in command and '"PyYAML>=6"' in command
    ]
    assert len(dependency_commands) == 1, (
        "verify-testpypi must install pydantic and PyYAML from PyPI before the "
        "release distributions"
    )
    dependency = dependency_commands[0]
    dependency_indexes = re.findall(r"--index-url\s+(\S+)", dependency)
    assert dependency_indexes == [PYPI_INDEX], (
        "verify-testpypi must install runtime dependencies from PyPI: "
        f"{dependency_indexes!r}"
    )
    assert commands.index(dependency) < commands.index(release), (
        "verify-testpypi must install runtime dependencies from PyPI before the "
        "release distributions from TestPyPI"
    )


def _check_verify_testpypi_active(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    assert "verify-testpypi" in jobs, (
        "the verify-testpypi job must exist in the dependency chain"
    )
    job = jobs["verify-testpypi"]
    assert job.get("needs") == "publish-testpypi", (
        "verify-testpypi must need publish-testpypi in the dependency chain"
    )
    assert jobs.get("publish-pypi", {}).get("needs") == "verify-testpypi", (
        "publish-pypi must need verify-testpypi in the dependency chain"
    )
    assert "if" not in job, (
        "the verify-testpypi job must not carry an if key"
    )
    steps = _steps(job)
    for step_name in (INSTALL_TESTPYPI_STEP, VERIFY_TESTPYPI_STEP):
        matches = [
            step for step in steps if step.get("name") == step_name
        ]
        assert len(matches) == 1, (
            f"verify-testpypi must have one active step named {step_name!r}"
        )
        step = matches[0]
        assert "if" not in step, (
            "the verify-testpypi job and steps must not carry an if key"
        )
        body = step.get("run")
        assert isinstance(body, str), (
            f"verify-testpypi step {step_name!r} must have a run body"
        )
        active = _active_lines(body)
        assert active and active[0] == "set -euo pipefail", (
            f"verify-testpypi step {step_name!r} must be an active bash run step"
        )
    install = next(
        step for step in steps if step.get("name") == INSTALL_TESTPYPI_STEP
    )
    verify = next(
        step for step in steps if step.get("name") == VERIFY_TESTPYPI_STEP
    )
    install_active = _active_lines(install["run"])
    assert 'python -m venv "$venv"' in install_active and any(
        line.startswith('if "$venv/bin/python" -m pip install')
        for line in install_active
    ), "verify-testpypi job must run its install step actively"
    verify_active = _active_lines(verify["run"])
    for needle in (
        '"$venv/bin/python" -m pip check',
        '"$venv/bin/flagmark" experiment adapters --json > '
        '"$RUNNER_TEMP/testpypi-adapters.json"',
        '"$venv/bin/flagmark" experiment init tiny --id tiny --name tiny',
        '"$venv/bin/flagmark" experiment validate tiny --strict',
    ):
        assert needle in verify_active, (
            "verify-testpypi job must run its install and verify steps actively: "
            f"missing active line {needle!r}"
        )


def _check_publish_order(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    for job_name in PUBLISH_JOBS:
        steps = _steps(workflow["jobs"][job_name])
        downloads = [
            step.get("with", {}).get("name")
            for step in steps
            if isinstance(step.get("uses"), str)
            and step["uses"].startswith("actions/download-artifact@")
        ]
        assert downloads == ["dist-core", "dist-adapters"], (
            f"{job_name} must download dist-core then dist-adapters: {downloads!r}"
        )
        publish_steps = [
            step
            for step in steps
            if isinstance(step.get("uses"), str)
            and step["uses"].startswith("pypa/gh-action-pypi-publish@")
        ]
        assert len(publish_steps) == 2, (
            f"{job_name} must have two publish steps, core then adapters"
        )
        dirs = [step.get("with", {}).get("packages-dir") for step in publish_steps]
        assert dirs == ["dist-core/", "dist-adapters/"], (
            f"{job_name} must publish core before adapters: {dirs!r}"
        )
        if job_name == "publish-testpypi":
            for step in publish_steps:
                assert step.get("with", {}).get("repository-url") == (
                    "https://test.pypi.org/legacy/"
                ), (
                    f"{job_name} must use the TestPyPI repository URL: "
                    f"{step.get('with')!r}"
                )
        else:
            for step in publish_steps:
                assert "repository-url" not in step.get("with", {}), (
                    f"{job_name} must not set a repository-url: {step.get('with')!r}"
                )


def _check_publish_action_names(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    allowed = set(EXPECTED_ACTIONS)
    seen = set()
    for job_name, job in workflow["jobs"].items():
        job_actions = set()
        for step in _steps(job):
            uses = step.get("uses")
            if not isinstance(uses, str):
                continue
            action = uses.split("@", 1)[0]
            assert action in allowed, (
                f"publish action names must come from the pinned action set: {action!r}"
            )
            job_actions.add(action)
            seen.add(action)
        if job_name in PUBLISH_JOBS:
            assert job_actions == {
                "actions/download-artifact",
                "pypa/gh-action-pypi-publish",
            }, f"{job_name} uses unexpected actions: {sorted(job_actions)}"
    assert "pypa/gh-action-pypi-publish" in seen, (
        "the publish action pypa/gh-action-pypi-publish is missing"
    )
    assert text.count("pypa/gh-action-pypi-publish@") == 4, (
        "pypa/gh-action-pypi-publish must appear once per upload, four in total"
    )


def _check_job_graph_and_hardening(path: Path = WORKFLOW) -> None:
    workflow, text = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    assert len(jobs) == 5, f"release workflow must have 5 jobs: {sorted(jobs)}"
    assert list(jobs) == JOB_ORDER, (
        f"release workflow jobs must be exactly {JOB_ORDER}: {list(jobs)}"
    )
    assert "needs" not in jobs["build"], "build must be the root job"
    for job_name in JOB_ORDER:
        job = jobs[job_name]
        if job_name != "build":
            assert job.get("needs") == NEEDS[job_name], (
                f"{job_name} must need {NEEDS[job_name]!r}: {job.get('needs')!r}"
            )
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int) and timeout > 0, (
            f"{job_name} must set a positive timeout-minutes: {timeout!r}"
        )
        assert "continue-on-error" not in job, (
            f"{job_name} must not set continue-on-error"
        )
        for index, step in enumerate(_steps(job)):
            assert "continue-on-error" not in step, (
                f"{job_name} step {index} must not set continue-on-error"
            )
            if "run" in step:
                assert step.get("shell") == "bash", (
                    f"{job_name} step {index} must use bash with set -euo pipefail: "
                    f"shell {step.get('shell')!r}"
                )
                body = step["run"]
                assert isinstance(body, str) and body.lstrip().startswith(
                    "set -euo pipefail"
                ), (
                    f"{job_name} step {index} must use bash with set -euo pipefail"
                )
    assert "continue-on-error" not in text, (
        "the release workflow must never use continue-on-error"
    )


def _check_exact_run_scripts(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    seen: dict[str, str] = {}
    for job_name, job in jobs.items():
        for step in _steps(job):
            if "run" not in step:
                continue
            name = step.get("name")
            assert isinstance(name, str) and name, (
                f"{job_name} run step must have a name for the exact body pin"
            )
            assert name not in seen, f"duplicate run step name {name!r}"
            body = step.get("run")
            assert isinstance(body, str), (
                f"run step {name!r} in {job_name} must have a string body"
            )
            actual = hashlib.sha256(body.encode("utf-8")).hexdigest()
            expected = RUN_SCRIPT_SHA256.get(name)
            assert expected is not None, (
                f"unexpected run step {name!r} in {job_name}: no golden body hash"
            )
            assert actual == expected, (
                f"run step {name!r} script sha256 changed: "
                f"expected {expected}, got {actual}"
            )
            seen[name] = actual
    expected_names = set(RUN_SCRIPT_SHA256)
    actual_names = set(seen)
    assert actual_names == expected_names, (
        "run steps changed: missing "
        f"{sorted(expected_names - actual_names)!r}, extra "
        f"{sorted(actual_names - expected_names)!r}"
    )


def _check_exact_action_steps(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    assert set(jobs) == set(ACTION_STEP_PINS), (
        f"action step jobs changed: expected {tuple(ACTION_STEP_PINS)}, "
        f"got {tuple(jobs)}"
    )
    seen: set[tuple[str, str]] = set()
    for job_name, job in jobs.items():
        expected_job = ACTION_STEP_PINS[job_name]
        for step in _steps(job):
            if "uses" not in step:
                continue
            label = _step_label(step)
            key = (job_name, label)
            assert key not in seen, f"duplicate action step {job_name}:{label}"
            expected_entry = expected_job.get(label)
            assert expected_entry is not None, (
                f"unexpected action step {job_name}:{label} in {job_name}"
            )
            expected_uses, expected_with = expected_entry
            uses = step.get("uses")
            assert uses == expected_uses, (
                f"action step {job_name}:{label} uses changed: "
                f"expected {expected_uses!r}, got {uses!r}"
            )
            with_map = step.get("with")
            assert isinstance(with_map, dict), (
                f"action step {job_name}:{label} inputs changed: "
                f"expected {expected_with!r}, got {with_map!r}"
            )
            assert with_map == expected_with, (
                f"action step {job_name}:{label} inputs changed: "
                f"expected {expected_with!r}, got {with_map!r}"
            )
            seen.add(key)
    expected_keys = {
        (job_name, label)
        for job_name, entries in ACTION_STEP_PINS.items()
        for label in entries
    }
    assert seen == expected_keys, (
        "action steps changed: missing "
        f"{sorted(expected_keys - seen)!r}, extra "
        f"{sorted(seen - expected_keys)!r}"
    )


def _check_job_step_order_and_needs(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    assert set(jobs) == set(JOB_NEEDS_PINS), (
        f"job set changed: expected {tuple(JOB_NEEDS_PINS)}, got {tuple(jobs)}"
    )
    for job_name, expected_need in JOB_NEEDS_PINS.items():
        job = jobs[job_name]
        if expected_need is None:
            assert "needs" not in job, (
                f"{job_name} needs changed: expected no needs key, "
                f"got {job.get('needs')!r}"
            )
        else:
            assert job.get("needs") == expected_need, (
                f"{job_name} needs changed: expected {expected_need!r}, "
                f"got {job.get('needs')!r}"
            )
        actual_steps = tuple(_step_label(step) for step in _steps(job))
        expected_steps = STEP_ORDER[job_name]
        assert actual_steps == expected_steps, (
            f"{job_name} step order changed: expected {expected_steps!r}, "
            f"got {actual_steps!r}"
        )


def _check_execution_metadata(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    assert "env" not in workflow, (
        f"workflow mapping must not carry an env key: {workflow.get('env')!r}"
    )
    assert "defaults" not in workflow, (
        f"workflow mapping must not carry a defaults key: {workflow.get('defaults')!r}"
    )
    assert workflow.get("name") == "Release", (
        f"workflow name changed: expected 'Release', got {workflow.get('name')!r}"
    )
    assert workflow.get("permissions") == {"contents": "read"}, (
        "workflow permissions changed: expected {'contents': 'read'}, got "
        f"{workflow.get('permissions')!r}"
    )
    workflow_keys = {"on" if key is True else key for key in workflow}
    assert workflow_keys == WORKFLOW_KEYS, (
        "workflow execution metadata keys changed: expected "
        f"{sorted(WORKFLOW_KEYS)!r}, got {sorted(workflow_keys)!r}"
    )
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "workflow has no jobs mapping"
    assert set(jobs) == set(JOB_KEYS), (
        f"job execution metadata keys changed: expected {tuple(JOB_KEYS)!r}, "
        f"got {tuple(jobs)!r}"
    )
    for job_name, job in jobs.items():
        assert "env" not in job, (
            f"{job_name} job must not carry an env key: {job.get('env')!r}"
        )
        assert "defaults" not in job, (
            f"{job_name} job must not carry a defaults key: {job.get('defaults')!r}"
        )
        assert "container" not in job, (
            f"{job_name} job must not carry a container key: {job.get('container')!r}"
        )
        assert "services" not in job, (
            f"{job_name} job must not carry a services key: {job.get('services')!r}"
        )
        assert job.get("runs-on") == "ubuntu-latest", (
            f"{job_name} runner changed: expected 'ubuntu-latest', "
            f"got {job.get('runs-on')!r}"
        )
        for field_name, expected_value in JOB_FIELDS[job_name].items():
            if expected_value is None:
                assert field_name not in job, (
                    f"{job_name} job must not carry a {field_name} key: "
                    f"{job.get(field_name)!r}"
                )
            else:
                assert job.get(field_name) == expected_value, (
                    f"{job_name} {field_name} changed: expected "
                    f"{expected_value!r}, got {job.get(field_name)!r}"
                )
        assert set(job) == JOB_KEYS[job_name], (
            f"{job_name} execution metadata keys changed: expected "
            f"{sorted(JOB_KEYS[job_name])!r}, got {sorted(job)!r}"
        )
        expected_steps = STEP_KEYS[job_name]
        seen_labels = set()
        for step in _steps(job):
            label = _step_label(step)
            assert label not in seen_labels, f"duplicate step {job_name}:{label}"
            seen_labels.add(label)
            assert label in expected_steps, f"unexpected step {job_name}:{label}"
            assert "defaults" not in step, (
                f"step {job_name}:{label} must not carry a defaults key: "
                f"{step.get('defaults')!r}"
            )
            expected_env = STEP_ENV_PINS.get((job_name, label))
            if expected_env is None:
                assert "env" not in step, (
                    f"step {job_name}:{label} must not carry an env key: "
                    f"{step.get('env')!r}"
                )
            else:
                assert step.get("env") == expected_env, (
                    f"step {job_name}:{label} env changed: expected "
                    f"{expected_env!r}, got {step.get('env')!r}"
                )
            if "run" in step:
                assert "shell" in step, (
                    f"run step {job_name}:{label} must carry shell: bash"
                )
                assert step.get("shell") == "bash", (
                    f"step {job_name}:{label} shell override changed: expected "
                    f"'bash', got {step.get('shell')!r}"
                )
            else:
                assert "shell" not in step, (
                    f"step {job_name}:{label} must not carry a shell key: "
                    f"{step.get('shell')!r}"
                )
            assert set(step) == expected_steps[label], (
                f"step {job_name}:{label} execution metadata keys changed: "
                f"expected {sorted(expected_steps[label])!r}, got {sorted(step)!r}"
            )
        assert seen_labels == set(expected_steps), (
            f"{job_name} steps changed: missing "
            f"{sorted(set(expected_steps) - seen_labels)!r}, extra "
            f"{sorted(seen_labels - set(expected_steps))!r}"
        )


PIN_FUNCTIONS: dict[str, Callable[[Path], None]] = {
    "trigger": _check_trigger,
    "permissions": _check_permissions,
    "environments": _check_environments,
    "pinned_actions": _check_pinned_actions,
    "checkout_credentials": _check_checkout_credentials,
    "no_credentials": _check_no_credentials,
    "no_if_keys": _check_no_if_keys,
    "build_job": _check_build_job,
    "index_retries": _check_index_propagation_retries,
    "build_checksums": _check_build_checksums,
    "build_copy_sources": _check_build_copy_sources,
    "build_tag_source": _check_build_tag_source,
    "build_smoke": _check_build_smoke_active,
    "verify_metadata": _check_verify_no_runevidence_distributions,
    "verify_testpypi_install": _check_verify_testpypi_install,
    "verify_testpypi_active": _check_verify_testpypi_active,
    "publish_order": _check_publish_order,
    "publish_action_names": _check_publish_action_names,
    "graph_hardening": _check_job_graph_and_hardening,
    "exact_run_scripts": _check_exact_run_scripts,
    "exact_action_steps": _check_exact_action_steps,
    "step_order_needs": _check_job_step_order_and_needs,
    "execution_metadata": _check_execution_metadata,
}


def test_release_workflow_triggers_only_on_v_tags():
    _check_trigger()


def test_release_workflow_permissions_are_read_only_except_oidc_publish():
    _check_permissions()


def test_release_workflow_uses_testpypi_and_pypi_environments():
    _check_environments()


def test_release_workflow_pins_every_action_with_sha_and_version_comment():
    _check_pinned_actions()


def test_release_workflow_checkout_has_no_persisted_credentials():
    _check_checkout_credentials()


def test_release_workflow_has_no_password_token_or_secret_references():
    _check_no_credentials()


def test_release_workflow_has_no_job_or_step_if_keys():
    _check_no_if_keys()


def test_release_workflow_build_runs_twine_and_tag_version_check():
    _check_build_job()


def test_release_workflow_verify_jobs_use_bounded_index_propagation_retries():
    _check_index_propagation_retries()


def test_release_workflow_build_generates_prints_and_uploads_sha256sums():
    _check_build_checksums()


def test_release_workflow_build_copies_strict_artifact_sources():
    _check_build_copy_sources()


def test_release_workflow_tag_reaches_version_check_only_from_ref_name():
    _check_build_tag_source()


def test_release_workflow_build_smoke_step_is_active():
    _check_build_smoke_active()


def test_release_workflow_verify_jobs_reject_runevidence_distributions():
    _check_verify_no_runevidence_distributions()


def test_release_workflow_verify_testpypi_install_uses_testpypi_only():
    _check_verify_testpypi_install()


def test_release_workflow_verify_testpypi_steps_are_active():
    _check_verify_testpypi_active()


def test_release_workflow_publishes_core_before_adapters_in_both_jobs():
    _check_publish_order()


def test_release_workflow_publish_action_names():
    _check_publish_action_names()


def test_release_workflow_job_count_graph_and_hardening():
    _check_job_graph_and_hardening()


def test_release_workflow_run_steps_match_exact_script_hashes():
    _check_exact_run_scripts()


def test_release_workflow_action_steps_match_exact_uses_and_inputs():
    _check_exact_action_steps()


def test_release_workflow_job_step_order_and_needs_are_exact():
    _check_job_step_order_and_needs()


def test_release_workflow_execution_metadata_is_closed():
    _check_execution_metadata()


def _mutate(text: str, old: str, new: str, count: int = 1) -> str:
    assert old in text, f"mutation anchor not found: {old!r}"
    assert text.count(old) >= count, f"mutation anchor occurs fewer than {count} times: {old!r}"
    return text.replace(old, new, count)


def _remove_range(text: str, start: str, end: str) -> str:
    assert start in text, f"mutation start not found: {start!r}"
    assert text.count(start) == 1, f"mutation start is not unique: {start!r}"
    index = text.index(start)
    assert text.count(end, index) == 1, (
        f"mutation end is not unique at or after the start: {end!r}"
    )
    stop = text.index(end, index) + len(end)
    return text[:index] + text[stop:]


BITE_MUTATIONS = [
    (
        "trigger-all-tags",
        _mutate,
        ('- "v*"', "- \"*\""),
        _check_trigger,
        "tag-only v* push trigger",
    ),
    (
        "trigger-added-branch-event",
        _mutate,
        ("on:\n  push:", "on:\n  push:\n    branches: [main]"),
        _check_trigger,
        "tag-only v* push trigger",
    ),
    (
        "root-permissions-write",
        _mutate,
        ("permissions:\n  contents: read", "permissions:\n  contents: write"),
        _check_permissions,
        "top-level permissions",
    ),
    (
        "publish-extra-write-grant",
        _mutate,
        (
            "      name: testpypi\n      url: https://test.pypi.org/p/flagmark\n"
            "    permissions:\n      id-token: write",
            "      name: testpypi\n      url: https://test.pypi.org/p/flagmark\n"
            "    permissions:\n      id-token: write\n      contents: write",
        ),
        _check_permissions,
        "must request id-token: write only",
    ),
    (
        "environment-renamed",
        _mutate,
        ("name: testpypi", "name: staging"),
        _check_environments,
        "environment names must be testpypi and pypi",
    ),
    (
        "action-unpinned",
        _mutate,
        (
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            "actions/checkout@v7",
        ),
        _check_pinned_actions,
        "40-hex commit SHA with a version comment",
    ),
    (
        "action-comment-missing",
        _mutate,
        (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0",
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        ),
        _check_pinned_actions,
        "40-hex commit SHA with a version comment",
    ),
    (
        "checkout-persists-credentials",
        _mutate,
        ("persist-credentials: false", "persist-credentials: true"),
        _check_checkout_credentials,
        "persist-credentials: false",
    ),
    (
        "added-credential-key",
        _mutate,
        (
            "env:\n          TAG: ${{ github.ref_name }}",
            "env:\n          TAG: ${{ github.ref_name }}\n          API_TOKEN: leaked",
        ),
        _check_no_credentials,
        "no password, token or secret references",
    ),
    (
        "added-secrets-expression",
        _mutate,
        (
            "TAG: ${{ github.ref_name }}",
            "TAG: ${{ github.ref_name }}\n          PIN: ${{ secrets.PYPI_API_TOKEN }}",
        ),
        _check_no_credentials,
        "no password, token or secret references",
    ),
    (
        "twine-check-removed",
        _mutate,
        (
            'python -m twine check --strict "$dist/flagmark/"* "$dist/adapters/"*',
            "true",
        ),
        _check_build_job,
        "twine check --strict",
    ),
    (
        "version-tag-comparison-inverted",
        _mutate,
        ('if tag != f"v{version}":', 'if tag == f"v{version}":'),
        _check_build_job,
        "verify the tag equals all eight package versions",
    ),
    (
        "version-count-eight-removed",
        _mutate,
        ("if len(projects) != 8:", "if len(projects) != 0:"),
        _check_build_job,
        "verify the tag equals all eight package versions",
    ),
    (
        "core-artifact-renamed",
        _mutate,
        ("name: dist-core", "name: core-dist"),
        _check_build_job,
        "upload dist-core and dist-adapters",
    ),
    (
        "publish-order-swapped",
        _mutate,
        ("packages-dir: dist-core/", "packages-dir: dist-adapters/"),
        _check_publish_order,
        "publish core before adapters",
    ),
    (
        "testpypi-url-changed",
        _mutate,
        (
            "repository-url: https://test.pypi.org/legacy/",
            "repository-url: https://pypi.org/legacy/",
        ),
        _check_publish_order,
        "TestPyPI repository URL",
    ),
    (
        "pypi-gains-repository-url",
        _mutate,
        (
            "      - name: Publish core to PyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          packages-dir: dist-core/",
            "      - name: Publish core to PyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          repository-url: https://pypi.org/legacy/\n"
            "          packages-dir: dist-core/",
        ),
        _check_publish_order,
        "must not set a repository-url",
    ),
    (
        "publish-action-renamed",
        _mutate,
        (
            "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
            "pypa/pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
        ),
        _check_publish_action_names,
        "pinned action set",
    ),
    (
        "needs-order-changed",
        _mutate,
        ("needs: publish-testpypi", "needs: build"),
        _check_job_graph_and_hardening,
        "must need 'publish-testpypi'",
    ),
    (
        "continue-on-error-added",
        _mutate,
        ("runs-on: ubuntu-latest", "runs-on: ubuntu-latest\n    continue-on-error: true"),
        _check_job_graph_and_hardening,
        "must not set continue-on-error",
    ),
    (
        "timeout-removed",
        _mutate,
        ("    timeout-minutes: 20\n", ""),
        _check_job_graph_and_hardening,
        "must set a positive timeout-minutes",
    ),
    (
        "shell-changed",
        _mutate,
        ("shell: bash", "shell: sh"),
        _check_job_graph_and_hardening,
        "must use bash with set -euo pipefail",
    ),
    (
        "pipefail-removed",
        _mutate,
        ("set -euo pipefail", "set -e"),
        _check_job_graph_and_hardening,
        "must use bash with set -euo pipefail",
    ),
    (
        "twine-check-commented",
        _mutate,
        (
            TWINE_COMMAND,
            "# " + TWINE_COMMAND,
        ),
        _check_build_job,
        "twine check --strict",
    ),
    (
        "version-agreement-command-commented",
        _mutate,
        ("python - <<'PY'", "# python - <<'PY'"),
        _check_build_job,
        "verify the tag equals all eight package versions",
    ),
    (
        "version-agreement-step-if-false",
        _mutate,
        (
            "      - name: Verify tag matches all eight package versions\n"
            "        shell: bash\n"
            "        env:",
            "      - name: Verify tag matches all eight package versions\n"
            "        shell: bash\n"
            "        if: false\n"
            "        env:",
        ),
        _check_build_job,
        "tag/version agreement step must not carry an if key",
    ),
    (
        "job-if-always-added",
        _mutate,
        (
            "  build:\n    name: build distributions\n",
            "  build:\n    name: build distributions\n    if: always()\n",
        ),
        _check_no_if_keys,
        "no job or step may carry an if key",
    ),
    (
        "step-if-always-added",
        _mutate,
        (
            "      - name: Build and check all distributions\n"
            "        shell: bash\n",
            "      - name: Build and check all distributions\n"
            "        shell: bash\n"
            "        if: always()\n",
        ),
        _check_no_if_keys,
        "no job or step may carry an if key",
    ),
    (
        "verify-testpypi-skipped",
        _mutate,
        (
            "  verify-testpypi:\n    name: verify TestPyPI installation\n",
            "  verify-testpypi:\n    name: verify TestPyPI installation\n"
            "    if: false\n",
        ),
        _check_verify_testpypi_active,
        "verify-testpypi job must not carry an if key",
    ),
    (
        "verify-testpypi-verify-step-noop",
        _mutate,
        (
            '          venv="$RUNNER_TEMP/testpypi-venv"\n'
            '          "$venv/bin/python" -m pip check\n',
            '          venv="$RUNNER_TEMP/testpypi-venv"\n'
            "          true\n",
        ),
        _check_verify_testpypi_active,
        "verify-testpypi job must run its install and verify steps actively",
    ),
    (
        "testpypi-extra-index-url-added",
        _mutate,
        (
            "              --index-url https://test.pypi.org/simple/ \\\n",
            "              --index-url https://test.pypi.org/simple/ \\\n"
            "              --extra-index-url https://pypi.org/simple/ \\\n",
        ),
        _check_verify_testpypi_install,
        "must not set --extra-index-url",
    ),
    (
        "testpypi-no-deps-dropped",
        _mutate,
        ("              --no-deps \\\n", ""),
        _check_verify_testpypi_install,
        "must use --no-deps",
    ),
    (
        "pypi-retry-unbounded",
        _mutate,
        (
            "          installed=0\n"
            "          for attempt in 1 2 3 4 5 6; do\n"
            '            if "$venv/bin/python" -m pip install --no-cache-dir --disable-pip-version-check \\\n'
            "              --index-url https://pypi.org/simple/ \\\n",
            "          installed=0\n"
            "          while true; do\n"
            '            if "$venv/bin/python" -m pip install --no-cache-dir --disable-pip-version-check \\\n'
            "              --index-url https://pypi.org/simple/ \\\n",
        ),
        _check_index_propagation_retries,
        "install retry must be bounded",
    ),
    (
        "build-smoke-nooped",
        _mutate,
        (
            "      - name: Smoke-test the built artifacts in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n",
            "      - name: Smoke-test the built artifacts in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            "          exit 0\n",
        ),
        _check_build_smoke_active,
        "build smoke step must run actively",
    ),
    (
        "versions-must-agree-check-removed",
        _mutate,
        (
            "          unique = sorted(set(versions.values()))\n"
            "          if len(unique) != 1:\n"
            '              raise SystemExit(f"package versions disagree: {versions}")\n'
            "          version = unique[0]\n",
            "          unique = sorted(set(versions.values()))\n"
            "          version = unique[0]\n",
        ),
        _check_build_job,
        "must check that the eight package versions agree",
    ),
    (
        "artifact-copy-adapter-into-core",
        _mutate,
        (
            'cp "$dist/packages/flagmark/"* "$dist/flagmark/"',
            'cp "$dist/packages/flagmark/"* "$dist/flagmark/"\n'
            '          cp "$dist/packages/flagmark-hydra/"* "$dist/flagmark/"',
        ),
        _check_build_copy_sources,
        "artifact copy sources must be strict",
    ),
    (
        "artifact-copy-core-into-adapters",
        _mutate,
        (
            'cp "$dist/packages/$name/"* "$dist/adapters/"',
            'cp "$dist/packages/$name/"* "$dist/adapters/"\n'
            '            cp "$dist/packages/flagmark/"* "$dist/adapters/"',
        ),
        _check_build_copy_sources,
        "artifact copy sources must be strict",
    ),
    (
        "tag-from-commit-message",
        _mutate,
        (
            "TAG: ${{ github.ref_name }}",
            "TAG: ${{ github.event.head_commit.message }}",
        ),
        _check_build_tag_source,
        "only from github.ref_name through env",
    ),
    (
        "verify-runevidence-check-removed",
        _mutate,
        ("import importlib.metadata", "pass"),
        _check_verify_no_runevidence_distributions,
        "must assert that no distribution whose name starts with runevidence is installed",
    ),
    (
        "sha256sums-generation-commented",
        _mutate,
        (
            'sha256sum "$dist/flagmark/"* "$dist/adapters/"* > "$dist/SHA256SUMS"',
            '# sha256sum "$dist/flagmark/"* "$dist/adapters/"* > "$dist/SHA256SUMS"',
        ),
        _check_build_checksums,
        "generate SHA256SUMS",
    ),
    (
        "version-exit-0-after-pipefail",
        _mutate,
        (
            "      - name: Verify tag matches all eight package versions\n"
            "        shell: bash\n"
            "        env:\n"
            "          TAG: ${{ github.ref_name }}\n"
            "        run: |\n"
            "          set -euo pipefail\n",
            "      - name: Verify tag matches all eight package versions\n"
            "        shell: bash\n"
            "        env:\n"
            "          TAG: ${{ github.ref_name }}\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            "          exit 0\n",
        ),
        _check_exact_run_scripts,
        "run step 'Verify tag matches all eight package versions' script sha256 changed",
    ),
    (
        "testpypi-install-exit-0-after-pipefail",
        _mutate,
        (
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n",
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            "          exit 0\n",
        ),
        _check_exact_run_scripts,
        "run step 'Install from TestPyPI in a fresh environment' script sha256 changed",
    ),
    (
        "testpypi-verify-exit-0-after-pipefail",
        _mutate,
        (
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n",
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            "          exit 0\n",
        ),
        _check_exact_run_scripts,
        "run step 'Verify the TestPyPI install' script sha256 changed",
    ),
    (
        "pypi-verify-exit-0-after-pipefail",
        _mutate,
        (
            "      - name: Verify the PyPI install\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n",
            "      - name: Verify the PyPI install\n"
            "        shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            "          exit 0\n",
        ),
        _check_exact_run_scripts,
        "run step 'Verify the PyPI install' script sha256 changed",
    ),
    (
        "publish-extra-password-input",
        _mutate,
        (
            "      - name: Publish core to TestPyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          repository-url: https://test.pypi.org/legacy/\n",
            "      - name: Publish core to TestPyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          password: leaked-by-policy\n"
            "          repository-url: https://test.pypi.org/legacy/\n",
        ),
        _check_exact_action_steps,
        "action step publish-testpypi:Publish core to TestPyPI inputs changed",
    ),
    (
        "publish-repository-url-changed-exact",
        _mutate,
        (
            "      - name: Publish adapters to TestPyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          repository-url: https://test.pypi.org/legacy/\n"
            "          packages-dir: dist-adapters/\n",
            "      - name: Publish adapters to TestPyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n"
            "          repository-url: https://test.pypi.org/legacy/other/\n"
            "          packages-dir: dist-adapters/\n",
        ),
        _check_exact_action_steps,
        "action step publish-testpypi:Publish adapters to TestPyPI inputs changed",
    ),
    (
        "build-two-upload-steps-reordered",
        _mutate,
        (
            "      - name: Upload core distributions\n"
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
            " # v7.0.2\n"
            "        with:\n"
            "          name: dist-core\n"
            "          path: ${{ runner.temp }}/dist/flagmark/\n"
            "          if-no-files-found: error\n"
            "\n"
            "      - name: Upload adapter distributions\n"
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
            " # v7.0.2\n"
            "        with:\n"
            "          name: dist-adapters\n"
            "          path: ${{ runner.temp }}/dist/adapters/\n"
            "          if-no-files-found: error\n",
            "      - name: Upload adapter distributions\n"
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
            " # v7.0.2\n"
            "        with:\n"
            "          name: dist-adapters\n"
            "          path: ${{ runner.temp }}/dist/adapters/\n"
            "          if-no-files-found: error\n"
            "\n"
            "      - name: Upload core distributions\n"
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
            " # v7.0.2\n"
            "        with:\n"
            "          name: dist-core\n"
            "          path: ${{ runner.temp }}/dist/flagmark/\n"
            "          if-no-files-found: error\n",
        ),
        _check_job_step_order_and_needs,
        "build step order changed",
    ),
    (
        "verify-testpypi-verify-step-removed",
        _remove_range,
        (
            "      - name: Verify the TestPyPI install\n",
            '          "$venv/bin/flagmark" experiment validate tiny --strict\n\n',
        ),
        _check_job_step_order_and_needs,
        "verify-testpypi step order changed",
    ),
    (
        "workflow-env-extra-index-added",
        _mutate,
        (
            "permissions:\n  contents: read\n\njobs:\n",
            "permissions:\n  contents: read\n"
            "env:\n  PIP_EXTRA_INDEX_URL: \"https://pypi.org/simple/\"\n\n"
            "jobs:\n",
        ),
        _check_execution_metadata,
        "workflow mapping must not carry an env key",
    ),
    (
        "workflow-defaults-shell-added",
        _mutate,
        (
            "permissions:\n  contents: read\n\njobs:\n",
            "permissions:\n  contents: read\n"
            "defaults:\n  run:\n    shell: sh\n\n"
            "jobs:\n",
        ),
        _check_execution_metadata,
        "workflow mapping must not carry a defaults key",
    ),
    (
        "job-env-extra-index-added",
        _mutate,
        (
            "  verify-testpypi:\n"
            "    name: verify TestPyPI installation\n"
            "    needs: publish-testpypi\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 15\n"
            "    steps:\n",
            "  verify-testpypi:\n"
            "    name: verify TestPyPI installation\n"
            "    needs: publish-testpypi\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 15\n"
            "    env:\n"
            "      PIP_EXTRA_INDEX_URL: \"https://pypi.org/simple/\"\n"
            "    steps:\n",
        ),
        _check_execution_metadata,
        "verify-testpypi job must not carry an env key",
    ),
    (
        "job-defaults-shell-added",
        _mutate,
        (
            "  verify-testpypi:\n"
            "    name: verify TestPyPI installation\n"
            "    needs: publish-testpypi\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 15\n"
            "    steps:\n",
            "  verify-testpypi:\n"
            "    name: verify TestPyPI installation\n"
            "    needs: publish-testpypi\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 15\n"
            "    defaults:\n"
            "      run:\n"
            "        shell: sh\n"
            "    steps:\n",
        ),
        _check_execution_metadata,
        "verify-testpypi job must not carry a defaults key",
    ),
    (
        "testpypi-install-step-env-added",
        _mutate,
        (
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n",
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        env:\n"
            "          PIP_EXTRA_INDEX_URL: \"https://pypi.org/simple/\"\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step verify-testpypi:Install from TestPyPI in a fresh environment "
        "must not carry an env key",
    ),
    (
        "testpypi-verify-step-env-added",
        _mutate,
        (
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        run: |\n",
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        env:\n"
            "          PIP_EXTRA_INDEX_URL: \"https://pypi.org/simple/\"\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step verify-testpypi:Verify the TestPyPI install "
        "must not carry an env key",
    ),
    (
        "tag-version-step-extra-env-key",
        _mutate,
        (
            "        env:\n"
            "          TAG: ${{ github.ref_name }}\n"
            "        run: |\n",
            "        env:\n"
            "          TAG: ${{ github.ref_name }}\n"
            "          PIP_EXTRA_INDEX_URL: \"https://pypi.org/simple/\"\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step build:Verify tag matches all eight package versions env changed",
    ),
    (
        "tag-version-step-env-value-changed",
        _mutate,
        (
            "          TAG: ${{ github.ref_name }}\n",
            "          TAG: ${{ github.ref_name }}-wrong\n",
        ),
        _check_execution_metadata,
        "step build:Verify tag matches all eight package versions env changed",
    ),
    (
        "run-step-shell-bash-removed",
        _mutate,
        (
            "      - name: Verify tag matches all eight package versions\n"
            "        shell: bash\n"
            "        env:\n",
            "      - name: Verify tag matches all eight package versions\n"
            "        env:\n",
        ),
        _check_execution_metadata,
        "run step build:Verify tag matches all eight package versions "
        "must carry shell: bash",
    ),
    (
        "publish-pypi-runs-on-self-hosted",
        _mutate,
        (
            "  publish-pypi:\n"
            "    name: publish to PyPI\n"
            "    needs: verify-testpypi\n"
            "    runs-on: ubuntu-latest\n",
            "  publish-pypi:\n"
            "    name: publish to PyPI\n"
            "    needs: verify-testpypi\n"
            "    runs-on: self-hosted\n",
        ),
        _check_execution_metadata,
        "publish-pypi runner changed",
    ),
    (
        "publish-testpypi-container-added",
        _mutate,
        (
            "  publish-testpypi:\n"
            "    name: publish to TestPyPI\n"
            "    needs: build\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 10\n",
            "  publish-testpypi:\n"
            "    name: publish to TestPyPI\n"
            "    needs: build\n"
            "    runs-on: ubuntu-latest\n"
            "    container: python:3.12\n"
            "    timeout-minutes: 10\n",
        ),
        _check_execution_metadata,
        "publish-testpypi job must not carry a container key",
    ),
    (
        "testpypi-install-working-directory-added",
        _mutate,
        (
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n",
            "      - name: Install from TestPyPI in a fresh environment\n"
            "        shell: bash\n"
            "        working-directory: /tmp\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step verify-testpypi:Install from TestPyPI in a fresh environment "
        "execution metadata keys changed",
    ),
    (
        "build-timeout-minutes-changed",
        _mutate,
        (
            "    timeout-minutes: 20\n",
            "    timeout-minutes: 30\n",
        ),
        _check_execution_metadata,
        "build timeout-minutes changed",
    ),
    (
        "verify-testpypi-step-timeout-minutes-added",
        _mutate,
        (
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        run: |\n",
            "      - name: Verify the TestPyPI install\n"
            "        shell: bash\n"
            "        timeout-minutes: 5\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step verify-testpypi:Verify the TestPyPI install "
        "execution metadata keys changed",
    ),
    (
        "pypi-install-step-env-path-and-pip-config",
        _mutate,
        (
            "      - name: Install from PyPI in a fresh environment\n"
            "        shell: bash\n"
            "        run: |\n",
            "      - name: Install from PyPI in a fresh environment\n"
            "        shell: bash\n"
            "        env:\n"
            "          PATH: /tmp/injected-bin\n"
            "          PIP_CONFIG_FILE: /tmp/injected-pip.conf\n"
            "        run: |\n",
        ),
        _check_execution_metadata,
        "step verify-pypi:Install from PyPI in a fresh environment "
        "must not carry an env key",
    ),
    (
        "build-extra-job-key-added",
        _mutate,
        (
            "  build:\n"
            "    name: build distributions\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 20\n"
            "    steps:\n",
            "  build:\n"
            "    name: build distributions\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 20\n"
            "    strategy:\n"
            "      matrix: {}\n"
            "    steps:\n",
        ),
        _check_execution_metadata,
        "build execution metadata keys changed",
    ),
    (
        "publish-pypi-extra-step-key-added",
        _mutate,
        (
            "      - name: Publish core to PyPI\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n",
            "      - name: Publish core to PyPI\n"
            "        id: injected-step-id\n"
            "        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
            " # v1.14.3\n"
            "        with:\n",
        ),
        _check_execution_metadata,
        "step publish-pypi:Publish core to PyPI execution metadata keys changed",
    ),
    (
        "workflow-extra-top-level-key-added",
        _mutate,
        (
            "permissions:\n  contents: read\n\njobs:\n",
            "permissions:\n  contents: read\nrun-name: injected\n\njobs:\n",
        ),
        _check_execution_metadata,
        "workflow execution metadata keys changed",
    ),
]


@pytest.mark.parametrize(
    "mutation_id,mutator,replacement,pin,expected",
    BITE_MUTATIONS,
    ids=[item[0] for item in BITE_MUTATIONS],
)
def test_release_workflow_pins_bite_when_a_defense_is_removed(
    tmp_path, mutation_id, mutator, replacement, pin, expected
):
    original = WORKFLOW.read_text(encoding="utf-8")
    old, new = replacement
    mutated = mutator(original, old, new)
    assert mutated != original, f"mutation {mutation_id} did not change the workflow"
    scratch = tmp_path / "release.yml"
    scratch.write_text(mutated, encoding="utf-8")
    with pytest.raises(AssertionError) as excinfo:
        pin(scratch)
    assert expected in str(excinfo.value), (
        f"mutation {mutation_id} failed for an unexpected reason: {excinfo.value}"
    )
