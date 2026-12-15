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


def _mappings(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _mappings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _mappings(item)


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


def _check_build_job(path: Path = WORKFLOW) -> None:
    workflow, _ = _load(path)
    job = workflow["jobs"]["build"]
    steps = _steps(job)
    bodies = [step["run"] for step in steps if isinstance(step.get("run"), str)]
    assert any(
        "twine check --strict" in body
        and "dist/flagmark" in body
        and "dist/adapters" in body
        for body in bodies
    ), "the build job must run twine check --strict on the core and adapter archives"
    version_bodies = [body for body in bodies if "tomllib" in body]
    assert len(version_bodies) == 1, (
        "the build job must have one version-equals-tag check step"
    )
    version_body = version_bodies[0]
    for needle in (
        'os.environ["TAG"]',
        'Path("pyproject.toml")',
        'Path("packages").glob("*/pyproject.toml")',
        "if len(projects) != 8:",
        'if tag != f"v{version}":',
    ):
        assert needle in version_body, (
            "the build job must verify the tag equals all eight package versions: "
            f"missing {needle!r}"
        )
    uploads = [
        step
        for step in steps
        if isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/upload-artifact@")
    ]
    assert [
        step.get("with", {}).get("name") for step in uploads
    ] == ["dist-core", "dist-adapters"], (
        "the build job must upload dist-core and dist-adapters in that order"
    )
    for step in uploads:
        assert step["with"].get("if-no-files-found") == "error", (
            "artifact uploads must fail when no files are found"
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


PIN_FUNCTIONS: dict[str, Callable[[Path], None]] = {
    "trigger": _check_trigger,
    "permissions": _check_permissions,
    "environments": _check_environments,
    "pinned_actions": _check_pinned_actions,
    "checkout_credentials": _check_checkout_credentials,
    "no_credentials": _check_no_credentials,
    "build_job": _check_build_job,
    "publish_order": _check_publish_order,
    "publish_action_names": _check_publish_action_names,
    "graph_hardening": _check_job_graph_and_hardening,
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


def test_release_workflow_build_runs_twine_and_tag_version_check():
    _check_build_job()


def test_release_workflow_publishes_core_before_adapters_in_both_jobs():
    _check_publish_order()


def test_release_workflow_publish_action_names():
    _check_publish_action_names()


def test_release_workflow_job_count_graph_and_hardening():
    _check_job_graph_and_hardening()


def _mutate(text: str, old: str, new: str, count: int = 1) -> str:
    assert old in text, f"mutation anchor not found: {old!r}"
    assert text.count(old) >= count, f"mutation anchor occurs fewer than {count} times: {old!r}"
    return text.replace(old, new, count)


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
