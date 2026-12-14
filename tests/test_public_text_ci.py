"""The public text check is one caller away from mattering.

`scripts/check_public_text.py` exits 0 on a clean file and 2 on a flagged one,
but nothing invokes it, so on its own it cannot fail a review. This module pins
the CI job that calls it on a pull request title and body, and pins the nine
properties that make the call trustworthy: the trigger stays the bare
`pull_request:` with no filter under it, the job is guarded to the
`pull_request` event by one job-level key on its own exact line, the payload
reaches the script through the two environment values and through no other
expression anywhere in the job, the two action steps are pinned as whole
mappings with no extra key, the job carries exactly the reviewed keys, the
workflow root and every job grant exactly `contents: read`, the job's `runs-on`
is the exact reviewed string and its `timeout-minutes` the exact reviewed
integer, and neither the workflow nor the job declares a `defaults` block that
could replace the shell of a step which does not name one, no environment can
reach the shell, because a workflow-level `env` is refused outright and no
environment mapping carries one of the named shell or interpreter variables, the
check step names `shell: bash` and nothing in the job may set
`continue-on-error`, both `run` bodies are pinned as whole programs, and the job
stays advisory with its prose naming the owner-only ruleset step.

The environment is the shape the piecewise pins cannot see. A workflow-level
`env` block sits outside the job, so every key, step and expression assertion
below reads the job as unchanged while the environment reaches every step in it.
A `BASH_ENV` value makes bash source a file before the check runs, and a
`BASH_FUNC_python%%` value defines a shell function that replaces the `python`
the check calls, so the check can be turned into a no-op while this module stays
green. The environment pin therefore refuses a workflow-level `env` outright,
which covers every name it could carry, and refuses the named shell and
interpreter variables in every `env` mapping below that level.

The two action steps get the treatment the two steps below them already had:
they are pinned as whole mappings, so a `with`, `env`, `if` or any other extra
key cannot point checkout at another repository or ref, hand either step an
environment block in a spelling the bare `env:` line count cannot see, or skip
the step outright.

The job runs the objective rules only: an em dash, an HTML comment and a
co-author trailer. No name list is passed, so no private vocabulary is involved.

The workflow is read as lines and parsed as YAML. The line view pins the exact
lines: structure is read from stripped non-comment lines, so a commented-out
guard or run line can never satisfy an assertion, prose is read from the comment
lines on purpose, and the job block is bounded by indentation, so a renamed key
fails loudly instead of silently matching a neighbouring job. Beside the line
view, the file is loaded with `yaml.safe_load` and the parsed job is asserted
too, for two reasons: a misindented key leaves every text assertion green while
GitHub rejects the whole workflow and no check reports at all, and a parsed
`run` body is the only view of a command sequence that one surviving line
cannot forge.

Every pin is a plain function over a workflow path, so a scratch copy of the
workflow can be handed to all of them. The mutation nodes below rewrite one
place in such a copy and assert that exactly the pin guarding that place fails,
which is the removal proof for the pin: delete the guard and its mutation node
goes green instead of red.

PyYAML is not a direct dependency of this package: the `dev` extra installs
pytest and jsonschema only, and PyYAML arrives with the adapter packages under
`packages/`. The test job installs those adapters before it runs pytest (see
`.github/workflows/ci.yml`), so the parse nodes always have it in CI, and a
local install of `.[dev]` alone does not. The import is therefore guarded: with
no PyYAML, or with a PyYAML that is present but fails to import, the module
skips once with that reason instead of failing collection. The other fix,
adding PyYAML to the `dev` extra, would work as well, but it is a packaging
change and this branch is test-only plus the workflow job and the counts block.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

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
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = ROOT / "scripts" / "check_public_text.py"

JOB = "public-text-advisory"
JOB_TITLE = "public text (advisory)"
JOB_NAME = f"name: {JOB_TITLE}"

# The guard sits on the job, which is four spaces in. The run line is the bare
# script invocation, with no shell fallback after it.
GUARD_TEXT = "if: github.event_name == 'pull_request'"
GUARD = "    " + GUARD_TEXT
RUN = "run: python scripts/check_public_text.py pr-title.txt pr-body.txt"

# The only two GitHub expressions the job may carry, as env entries and as the
# parsed values. Every other expression, dotted, bracketed, indexed or
# otherwise, is an extra element and fails the payload assertions below.
PAYLOAD_TITLE = "PR_TITLE: ${{ github.event.pull_request.title }}"
PAYLOAD_BODY = "PR_BODY: ${{ github.event.pull_request.body }}"
PAYLOAD = (PAYLOAD_TITLE, PAYLOAD_BODY)
PAYLOAD_VALUES = (
    "${{ github.event.pull_request.title }}",
    "${{ github.event.pull_request.body }}",
)

WRITE_STEP = "Write the pull request title and body to files"
CHECK_STEP = "Check the title and body for objective hazards"

# The two action steps, pinned whole. `.get("uses")` alone let a `with` entry
# point checkout at another repository or ref, which fetches a different
# `scripts/check_public_text.py` that exits 0 on a flagged body while every node
# stayed green. An `env` entry in flow style or under a quoted key, and an `if`
# under a quoted key, never appears as a bare `env:` or `if:` line either, so the
# line count and the guard line check cannot see them. Exact equality refuses
# every added key, including `working-directory` and `continue-on-error`.
CHECKOUT_STEP = {
    "uses": "actions/checkout@v7",
    "with": {"persist-credentials": False},
}
SETUP_PYTHON_STEP = {
    "uses": "actions/setup-python@v7",
    "with": {"python-version": "3.12"},
}

# Every key the reviewed job carries, and no other. A key such as `defaults`
# with a rewritten shell, or a second condition, would sit outside the text
# pins while changing what GitHub runs. `env` is absent on purpose: a job-level
# environment is another way to reach the steps, so it is refused here and in
# the environment pin rather than allowed.
REVIEWED_JOB_KEYS = {
    "name",
    "if",
    "runs-on",
    "timeout-minutes",
    "permissions",
    "steps",
}

# An environment variable that runs before the command it affects, so it can
# replace the shell or the interpreter the command was written against.
# ``BASH_ENV`` is sourced at the start of every non-interactive bash, ``ENV`` is
# the same hook for sh, ``SHELLOPTS`` turns shell options on before the script
# runs, and the two interpreter names are read before the first line of the
# program. A ``BASH_FUNC_`` name defines a function that replaces a command of
# that name, so the prefix is refused whole rather than by a fixed list.
SHELL_ALTERING_NAMES = frozenset(
    {"BASH_ENV", "ENV", "SHELLOPTS", "PYTHONSTARTUP", "PYTHONPATH"}
)
SHELL_ALTERING_PREFIXES = ("BASH_FUNC_",)

# One message per pin, used by the mutation nodes to name the pin they expect.
PIN_GUARD = "the job is guarded to pull_request"
PIN_SHAPE = "the job shape, permissions and shell defaults are as reviewed"
PIN_PAYLOAD = "the payload, steps and bodies match the reviewed job"
PIN_ADVISORY = "the job is advisory and outside the required checks"
PIN_ENVIRONMENT = "no environment block or entry changes the shell"

# The write step's `run` body, one entry per line, in order. The parsed view
# keeps the indentation and the trailing newline that a block scalar has, so a
# command added before, after or beside the program changes this string.
WRITE_RUN = (
    "\n".join(
        [
            "set -euo pipefail",
            "python - <<'PY'",
            "import os",
            'for name, path in (("PR_TITLE", "pr-title.txt"), ("PR_BODY", "pr-body.txt")):',
            '    with open(path, "w", encoding="utf-8", newline="\\n") as handle:',
            '        handle.write(os.environ.get(name) or "")',
            "PY",
        ]
    )
    + "\n"
)

# The check step's `run` body is the bare invocation and nothing else.
CHECK_RUN = "python scripts/check_public_text.py pr-title.txt pr-body.txt"

# A job key or a job-level key sits at two spaces of indent. Everything below it
# is indented further, so the first line that is not closes the block.
_NEXT_TOP_LEVEL = re.compile(r"^  [^ #]")


def _label(workflow: Path) -> str:
    """How a workflow path is named in an assertion, inside the tree or not.

    A mutation node hands a scratch copy in a temporary directory, which no
    longer resolves under the repository root.
    """
    try:
        return str(workflow.relative_to(ROOT))
    except ValueError:
        return str(workflow)


def workflow_lines(workflow: Path = WORKFLOW) -> list[str]:
    """The workflow split into lines, so CRLF on a Windows checkout is irrelevant."""
    return workflow.read_text(encoding="utf-8").splitlines()


def _is_comment(line: str) -> bool:
    """True for a YAML comment line at any indent."""
    return line.lstrip().startswith("#")


def significant(lines: list[str]) -> list[str]:
    """The stripped non-comment, non-blank lines of a block.

    Assertions run over this view, so a commented-out `if:` or a commented-out
    run line is absent rather than a matching substring. A line that only
    appears in prose cannot stand in for the structure it describes.
    """
    return [line.strip() for line in lines if line.strip() and not _is_comment(line)]


def job_block(workflow: Path = WORKFLOW) -> list[str]:
    """Return the workflow lines of the advisory public text job.

    The comment above the job key is part of the block: it is where the job
    records that it is advisory and names the owner-only ruleset step.
    """
    lines = workflow_lines(workflow)
    keys = [index for index, line in enumerate(lines) if line.strip() == JOB + ":"]
    assert len(keys) == 1, f"expected exactly one {JOB!r} job key, found {len(keys)}"
    start = keys[0]
    key = start
    while start > 0 and lines[start - 1].startswith("  #"):
        start -= 1
    end = len(lines)
    for index in range(key + 1, len(lines)):
        if _NEXT_TOP_LEVEL.match(lines[index]):
            end = index
            break
    return lines[start:end]


def on_block(workflow: Path = WORKFLOW) -> list[str]:
    """Return the workflow's top-level `on:` block."""
    lines = workflow_lines(workflow)
    keys = [index for index, line in enumerate(lines) if line.strip() == "on:"]
    assert len(keys) == 1, f"expected exactly one 'on:' block, found {len(keys)}"
    start = keys[0]
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.strip() and not line.startswith((" ", "\t")) and not _is_comment(line):
            end = index
            break
    return lines[start:end]


def parsed_document(workflow: Path = WORKFLOW) -> dict:
    """The workflow loaded as YAML, with a parse failure named as an assertion."""
    relative = _label(workflow)
    try:
        document = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise AssertionError(
            f"{relative} is not valid YAML, so GitHub rejects the whole workflow "
            f"and every required check stops reporting. Fix the indentation or "
            f"syntax at {error}."
        ) from error
    assert isinstance(document, dict), f"{relative} must parse to a mapping"
    return document


def parsed_job(workflow: Path = WORKFLOW) -> dict:
    """The parsed job mapping, with the shape checks the text view cannot make."""
    relative = _label(workflow)
    document = parsed_document(workflow)
    jobs = document.get("jobs")
    assert isinstance(jobs, dict), f"{relative} must have a jobs mapping"
    assert all(isinstance(job, dict) for job in jobs.values()), (
        f"every key under jobs in {relative} must be a job mapping, so a key "
        f"misindented to job level fails here"
    )
    assert JOB in jobs, f"{relative} must carry the {JOB!r} job"
    job = jobs[JOB]
    assert isinstance(job, dict), f"the {JOB!r} job in {relative} must be a mapping"
    return job


def _strings(node: object) -> list[str]:
    """Every string value under a parsed node, in document order."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        found: list[str] = []
        for value in node.values():
            found.extend(_strings(value))
        return found
    if isinstance(node, list):
        found = []
        for item in node:
            found.extend(_strings(item))
        return found
    return []


def _changes_the_shell(name: object) -> bool:
    """True for an environment entry that runs before the command it affects.

    A non-string key is refused too, because a name that cannot be read is not
    a name this pin can clear.
    """
    if not isinstance(name, str):
        return True
    if name in SHELL_ALTERING_NAMES:
        return True
    return name.startswith(SHELL_ALTERING_PREFIXES)


def environment_mappings(
    node: object, trail: tuple[str, ...] = ()
) -> list[tuple[str, object]]:
    """Every ``env`` value under a parsed node, with the path that reaches it.

    The path is built from mapping keys and list indexes, so a message can name
    the exact block that carries a refused entry.
    """
    found: list[tuple[str, object]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            where = trail + (str(key),)
            if key == "env":
                found.append((".".join(where), value))
                continue
            found.extend(environment_mappings(value, where))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found.extend(environment_mappings(item, trail + (str(index),)))
    return found


def pin_guarded_job(workflow: Path = WORKFLOW) -> None:
    """The job parses, stays named as advisory and keeps its exact guard."""
    relative = _label(workflow)
    document = parsed_document(workflow)
    job = parsed_job(workflow)

    assert job.get("name") == JOB_TITLE, (
        f"the parsed {JOB!r} job in {relative} must be named {JOB_TITLE!r}"
    )
    assert job.get("if") == "github.event_name == 'pull_request'", (
        f"the parsed {JOB!r} job in {relative} must keep its pull_request-only "
        f"condition, found {job.get('if')!r}"
    )

    # YAML 1.1 reads a bare `on` key as the boolean True, so try both spellings.
    triggers = document.get("on", document.get(True))
    assert isinstance(triggers, dict), f"{relative} must have an on mapping"
    assert "pull_request" in triggers, f"{relative} must subscribe to pull_request"
    # The bare trigger parses to None. Any filter, whether `paths`, `types`,
    # `branches` or `branches-ignore`, parses to a mapping here and would stop
    # the job running on most of the pull requests it exists for while every
    # text assertion above still read the key as present.
    assert triggers["pull_request"] is None, (
        f"the pull_request trigger in {relative} must stay the bare trigger, "
        f"found {triggers['pull_request']!r}; a filter under it silently stops "
        f"this job running on the pull requests it exists for"
    )


def pin_job_shape(workflow: Path = WORKFLOW) -> None:
    """Every job is read-only, and the advisory job's shape is the reviewed one."""
    relative = _label(workflow)
    document = parsed_document(workflow)

    # A workflow-level `defaults.run.shell` applies to every step that does not
    # name its own shell. A shell of the form `bash -c "{0} || true"` would run
    # the check step's command and discard its exit 2, so a flagged body would
    # pass while every text pin still read the step as present and bare.
    assert "defaults" not in document, (
        f"{relative} must not set a workflow-level defaults block: a "
        f"defaults.run.shell would replace the shell of every step that does "
        f"not name one, so the check step's exit 2 could be swallowed"
    )

    job = parsed_job(workflow)
    assert "defaults" not in job, (
        f"the {JOB!r} job in {relative} must not override defaults, because a "
        f"rewritten shell would run the check step without failing on its exit 2"
    )
    assert set(job) == REVIEWED_JOB_KEYS, (
        f"the {JOB!r} job in {relative} must carry exactly the reviewed keys "
        f"{sorted(REVIEWED_JOB_KEYS)}, found {sorted(job)}; an added key can "
        f"change what GitHub runs while every text pin stays green"
    )
    # The key set above says `permissions` is present, not what it grants. The
    # workflow header says every job only reads the repository, so a value of
    # `write-all` or `contents: write` would contradict a written guarantee
    # while every key, step and text pin stayed green.
    # The per-job loop below allows an omitted `permissions`, and an empty
    # `permissions:` parses as None, so that is the one shape only this
    # assertion refuses: the advisory job must set the reviewed value, not
    # inherit it and not leave it empty.
    assert job.get("permissions") == {"contents": "read"}, (
        f"the {JOB!r} job in {relative} must grant exactly "
        f"{{'contents': 'read'}}, found {job.get('permissions')!r}; a missing "
        f"or empty block contradicts the workflow header, which says the "
        f"workflow only reads the repository"
    )
    # The workflow root is the default every job without its own permissions
    # block inherits, so the test job's token is this value, not the advisory
    # job's. The header's no-write claim holds only if this root is read-only.
    assert document.get("permissions") == {"contents": "read"}, (
        f"{relative} must grant exactly {{'contents': 'read'}} at the workflow "
        f"root, found {document.get('permissions')!r}; every job without its own "
        f"permissions block inherits this value, including the test job, so a "
        f"wider root contradicts the header, which says the workflow gets no "
        f"write access"
    )
    # A job that sets its own `permissions` no longer inherits the root, so each
    # one has to be read as well. Every job may omit the key or grant exactly
    # `contents: read`; a new job has to meet the same rule.
    jobs = document.get("jobs")
    assert isinstance(jobs, dict), f"{relative} must have a jobs mapping"
    for name, definition in jobs.items():
        assert isinstance(definition, dict), (
            f"job {name!r} in {relative} must be a mapping"
        )
        permissions = definition.get("permissions")
        assert permissions is None or permissions == {"contents": "read"}, (
            f"job {name!r} in {relative} must omit `permissions` or grant "
            f"exactly {{'contents': 'read'}}, found {permissions!r}; a job with "
            f"its own block stops inheriting the read-only root, so a wider "
            f"value here contradicts the header"
        )

    # Presence is not a value: `0`, a large number, a quoted string, an empty key
    # and a float all parse without complaint and all change when the job is
    # killed or where it runs. `5.0 == 5` in Python, so the type is checked too.
    assert job.get("runs-on") == "ubuntu-latest", (
        f"the {JOB!r} job must run on exactly `ubuntu-latest`, found "
        f"{job.get('runs-on')!r}; a folded or multi-line scalar reads as that "
        f"text on the first line but schedules somewhere else"
    )
    timeout = job.get("timeout-minutes")
    assert type(timeout) is int and timeout == 5, (
        f"the {JOB!r} job must set exactly the integer `timeout-minutes: 5`, "
        f"found {timeout!r} of type {type(timeout).__name__}; the integer is "
        f"what bounds the job, and a zero, a float, a string or an empty value "
        f"does not"
    )


def pin_payload_through_the_environment(workflow: Path = WORKFLOW) -> None:
    """The title and body enter as the two environment values, and the steps are whole."""
    assert SCRIPT.is_file(), "the job must call a script that exists"
    job = parsed_job(workflow)
    block = job_block(workflow)
    lines = significant(block)

    # The guard is one job-level key on its own exact line at job indentation. A
    # guard moved to a step is indented further, a commented-out guard is gone
    # from this view, and a widened guard changes the text, so each fails here.
    # The parsed `if` assertion above is the second line of defence.
    assert [line for line in block if line.strip() == GUARD_TEXT] == [GUARD], (
        f"the pull_request guard must be exactly one line, {GUARD!r}, at job "
        f"indentation"
    )
    assert [line for line in lines if line.startswith("if:")] == [GUARD_TEXT], (
        "the only condition must be the pull_request guard"
    )

    # The trigger block must carry the push branch filter that keeps a branch
    # push from running the matrix twice, and no filter under any other event.
    # A `paths` or `branches` filter under `pull_request` is a line inside the
    # block, so it fails this comparison.
    trigger = significant(on_block(workflow))
    assert trigger == [
        "on:",
        "push:",
        "branches: [main]",
        "pull_request:",
        "workflow_dispatch:",
    ], f"the on block must be the three events with the main push filter, found {trigger}"

    # Ubuntu only: the checker needs nothing else and a matrix would add no
    # coverage. The parsed runner value and the timeout integer are pinned with
    # the rest of the job shape, because a multi-line scalar or a float timeout
    # leaves this prefix view unchanged.
    runs_on = [line for line in lines if line.startswith("runs-on:")]
    assert runs_on == ["runs-on: ubuntu-latest"], runs_on
    assert not any("matrix." in line for line in lines)

    # The title and body enter through the environment. Every line of the job
    # that carries an expression must be one of the two env entries, so an
    # inline use in a run body, bracketed or indexed or dotted, adds a third
    # element and fails, and so does a different expression.
    expressions = [line for line in lines if "${{" in line]
    assert expressions == list(PAYLOAD), (
        "the only expressions allowed in the job are the two environment "
        f"payload values, found {expressions}"
    )
    assert lines.count("env:") == 1, "the job must carry one env block"
    env_at = lines.index("env:")
    assert lines[env_at + 1 : env_at + 3] == list(PAYLOAD), (
        "the payload must be the two values of the env block"
    )

    # The parsed view cannot be forged by one surviving line: any string value
    # carrying an expression, at any depth, must be one of the two payloads.
    parsed_expressions = [text for text in _strings(job) if "${{" in text]
    assert parsed_expressions == list(PAYLOAD_VALUES), (
        "the only expressions allowed anywhere in the parsed job are the two "
        f"environment payload values, found {parsed_expressions}"
    )

    # Both run bodies are pinned whole, as the parsed programs GitHub runs. An
    # appended command, a redirect, a truncated program or a replaced
    # interpreter changes the string, so a flag cannot be swallowed after the
    # checker or before it.
    steps = job.get("steps")
    assert isinstance(steps, list), "the job must have a steps list"
    assert len(steps) == 4, (
        f"the job must be checkout, setup-python and the two steps below, "
        f"found {len(steps)} steps"
    )
    assert steps[0] == CHECKOUT_STEP, (
        "the checkout step must be exactly `uses: actions/checkout@v7` with "
        "`persist-credentials: false` and no other key, so no `with`, `env`, "
        "`if` or `working-directory` can fetch another repository or ref, or "
        f"run a different script, found {steps[0]!r}"
    )
    assert steps[1] == SETUP_PYTHON_STEP, (
        "the setup-python step must be exactly `uses: actions/setup-python@v7` "
        'with `python-version: "3.12"` and no other key, so no `with`, `env`, '
        "`if` or `working-directory` can point the interpreter at another tree "
        f"or tool cache, found {steps[1]!r}"
    )
    assert steps[2] == {
        "name": WRITE_STEP,
        "env": {"PR_TITLE": PAYLOAD_VALUES[0], "PR_BODY": PAYLOAD_VALUES[1]},
        "shell": "bash",
        "run": WRITE_RUN,
    }, "the environment write step changed"
    assert steps[3] == {"name": CHECK_STEP, "shell": "bash", "run": CHECK_RUN}, (
        "the check step must be the bare script invocation with an explicit "
        "bash shell, so no workflow or job default shell can swallow its exit 2"
    )

    # `continue-on-error` is read from the parsed mapping, so an escaped key
    # spelling such as "continue\x2don-error" satisfies the text pin below but
    # not this one. Neither the job nor any step may allow a failure.
    assert job.get("continue-on-error") is not True, (
        "the job must not set continue-on-error, or a flagged body would not "
        "fail the check"
    )
    for index, step in enumerate(steps):
        assert step.get("continue-on-error") is not True, (
            f"step {index} must not set continue-on-error, or a flagged body "
            f"would not fail the check"
        )

    # The same two bodies in the line view, plus the text-level escapes.
    run_lines = [line for line in lines if line.startswith("run:")]
    assert run_lines == ["run: |", RUN], run_lines
    assert not any("continue-on-error" in line for line in lines)
    assert not any("||" in line for line in lines)
    assert not any("--tokens" in line for line in lines)


def pin_advisory_and_outside_required(workflow: Path = WORKFLOW) -> None:
    """The job says it is advisory and no job can declare itself required."""
    block = job_block(workflow)
    lines = significant(block)
    assert JOB_NAME in lines, "the job name must say it is advisory"

    # The required set is a repository ruleset, which a repository change cannot
    # edit. The prose must name that owner-only step, must not claim the job is
    # required, and must list all three rules the script applies.
    comments = "\n".join(line.strip() for line in block if _is_comment(line))
    assert "not in the recorded required checks" in comments
    assert "main-pr-ci-guardrails" in comments
    assert "owner must add" in comments
    assert "em dash" in comments and "HTML comment" in comments
    assert "co-author trailer" in comments

    # No job in this workflow can declare itself required; the only source of
    # that state is the ruleset named above.
    workflow_text = significant(workflow_lines(workflow))
    assert not any("required: true" in line for line in workflow_text)
    assert not any("required-checks:" in line for line in workflow_text)


def pin_no_environment_changes_the_shell(workflow: Path = WORKFLOW) -> None:
    """No workflow-level env, and no shell-changing entry in any env mapping.

    A workflow-level `env` applies to every step, so it is refused outright:
    that is stronger than refusing particular names there, and it is the shape
    that sat outside every job-level assertion above. Below that level the
    environment is still expressible, so each mapping the workflow carries is
    read for the names that run before the command they affect.
    """
    relative = _label(workflow)
    document = parsed_document(workflow)

    assert "env" not in document, (
        f"{relative} must not declare a workflow-level env block: it applies to "
        f"every step, so an entry such as BASH_ENV or BASH_FUNC_python%% would "
        f"source a file or replace the interpreter the check step calls, and a "
        f"flagged body would pass while every job-level pin stayed green"
    )

    for where, mapping in environment_mappings(document):
        assert isinstance(mapping, dict), (
            f"the env value at {where} in {relative} must be a mapping of names "
            f"to values, found {mapping!r}, so it cannot be read for the entries "
            f"that run before the command they affect"
        )
        for name in mapping:
            assert not _changes_the_shell(name), (
                f"{where} in {relative} must not carry {name!r}: it runs before "
                f"the command it affects, so it can replace the shell or the "
                f"interpreter the check step calls"
            )


PINS: tuple[tuple[str, Callable[[Path], None]], ...] = (
    (PIN_GUARD, pin_guarded_job),
    (PIN_SHAPE, pin_job_shape),
    (PIN_PAYLOAD, pin_payload_through_the_environment),
    (PIN_ADVISORY, pin_advisory_and_outside_required),
    (PIN_ENVIRONMENT, pin_no_environment_changes_the_shell),
)


def failed_pins(workflow: Path) -> list[str]:
    """The messages of the pins that fail on one workflow file, in order.

    A mutation node compares this list against the pin it intends to trip, so a
    mutation that also breaks an unrelated pin is reported rather than hidden.
    """
    failed: list[str] = []
    for message, pin in PINS:
        try:
            pin(workflow)
        except AssertionError:
            failed.append(message)
    return failed


# The top-level `jobs:` key is where a workflow-level block is placed, so a
# mutation that has to sit beside the job goes immediately above it.
TOP_LEVEL_ANCHOR = "\njobs:\n"

# An existing entry of one other job's environment, so a mutation can add a name
# to a mapping that already exists instead of creating a block that the shape
# pins would notice for a different reason.
OTHER_JOB_ENV_ANCHOR = '      RUNEVIDENCE_SCALE_REQUIRED: "1"\n'


def scratch_workflow(tmp_path: Path, name: str, block: str) -> Path:
    """A copy of the real workflow with ``block`` inserted above ``jobs:``."""
    source = WORKFLOW.read_text(encoding="utf-8")
    assert source.count(TOP_LEVEL_ANCHOR) == 1, (
        "the workflow must carry exactly one top-level jobs key for a mutation "
        "to be placed above it"
    )
    mutated = source.replace(TOP_LEVEL_ANCHOR, "\n" + block + "\n\njobs:\n", 1)
    assert mutated != source, "the scratch workflow must differ from the real one"
    path = tmp_path / name
    path.write_text(mutated, encoding="utf-8")
    return path


def scratch_workflow_with_environment_entry(
    tmp_path: Path, name: str, entry: str
) -> Path:
    """A copy of the real workflow with one entry added to another job's env."""
    source = WORKFLOW.read_text(encoding="utf-8")
    assert source.count(OTHER_JOB_ENV_ANCHOR) == 1, (
        "one job environment must carry the anchor entry the mutation extends"
    )
    mutated = source.replace(
        OTHER_JOB_ENV_ANCHOR, OTHER_JOB_ENV_ANCHOR + "      " + entry + "\n", 1
    )
    assert mutated != source, "the scratch workflow must differ from the real one"
    path = tmp_path / name
    path.write_text(mutated, encoding="utf-8")
    return path


def test_workflow_parses_as_yaml_and_keeps_the_public_text_job_guarded() -> None:
    pin_guarded_job()


def test_public_text_job_shape_is_the_reviewed_one() -> None:
    pin_job_shape()


def test_public_text_job_reads_the_event_payload_through_the_environment() -> None:
    pin_payload_through_the_environment()


def test_public_text_job_is_advisory_and_outside_the_required_checks() -> None:
    pin_advisory_and_outside_required()


def test_the_workflow_carries_no_environment_that_changes_the_shell() -> None:
    pin_no_environment_changes_the_shell()


def test_an_unmutated_copy_of_the_workflow_passes_every_pin(tmp_path: Path) -> None:
    path = tmp_path / "ci.yml"
    path.write_text(WORKFLOW.read_text(encoding="utf-8"), encoding="utf-8")
    assert failed_pins(path) == [], (
        "an unmutated copy of the workflow must pass every pin, so a failing "
        "mutation node cannot be explained by the scratch path alone"
    )


def test_a_workflow_level_bash_env_fails_only_the_environment_pin(
    tmp_path: Path,
) -> None:
    # `BASH_ENV` is sourced by every non-interactive bash, so this block reaches
    # the check step without changing one job-level line.
    path = scratch_workflow(tmp_path, "bash-env.yml", "env:\n  BASH_ENV: /tmp/x")
    assert failed_pins(path) == [PIN_ENVIRONMENT], (
        "a workflow-level BASH_ENV must fail the environment pin and no other "
        "pin, because every job-level pin still reads the job as unchanged"
    )


def test_a_workflow_level_bash_function_override_fails_only_the_environment_pin(
    tmp_path: Path,
) -> None:
    # A `BASH_FUNC_` entry defines a shell function, so this one replaces the
    # `python` that the check step calls with a function that does nothing.
    path = scratch_workflow(
        tmp_path,
        "bash-function.yml",
        'env:\n  "BASH_FUNC_python%%": "() { :; }"',
    )
    assert failed_pins(path) == [PIN_ENVIRONMENT], (
        "a workflow-level BASH_FUNC_python%% must fail the environment pin and "
        "no other pin, because every job-level pin still reads the job as "
        "unchanged"
    )


def test_a_workflow_level_defaults_shell_fails_only_the_job_shape_pin(
    tmp_path: Path,
) -> None:
    path = scratch_workflow(
        tmp_path,
        "defaults.yml",
        'defaults:\n  run:\n    shell: bash -c "{0} || true"',
    )
    assert failed_pins(path) == [PIN_SHAPE], (
        "a workflow-level defaults.run.shell must fail the job-shape pin and "
        "no other pin, because every text pin still reads the two run bodies "
        "as written"
    )


# One row per permissions value that grants more than the header promises. Each
# row replaces exact text inside the advisory job's own block.
PERMISSION_MUTATIONS = (
    (
        "job-permissions-write-all",
        "    permissions:\n      contents: read\n",
        "    permissions: write-all\n",
    ),
    (
        "job-permissions-contents-write",
        "      contents: read\n",
        "      contents: write\n",
    ),
)


def scratch_workflow_with_permissions(
    tmp_path: Path, name: str, old: str, new: str
) -> Path:
    """A copy of the real workflow with one value inside the job changed."""
    source = WORKFLOW.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    start = next(
        index for index, line in enumerate(lines) if line.strip() == JOB + ":"
    )
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if _NEXT_TOP_LEVEL.match(lines[index]):
            end = index
            break
    block = "".join(lines[start:end])
    assert block.count(old) == 1, (
        f"the mutation anchor {old!r} must appear once in the {JOB!r} job"
    )
    mutated = "".join(lines[:start]) + block.replace(old, new, 1) + "".join(
        lines[end:]
    )
    path = tmp_path / f"{name}.yml"
    path.write_text(mutated, encoding="utf-8")
    return path


def scratch_workflow_with_root_text(
    tmp_path: Path, name: str, old: str, new: str
) -> Path:
    """A copy of the real workflow with one workflow-root value changed."""
    source = WORKFLOW.read_text(encoding="utf-8")
    assert source.count(old) == 1, (
        f"the workflow-root anchor {old!r} must appear once"
    )
    path = tmp_path / f"{name}.yml"
    path.write_text(source.replace(old, new, 1), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "name, old, new",
    PERMISSION_MUTATIONS,
    ids=[row[0] for row in PERMISSION_MUTATIONS],
)
def test_job_permissions_wider_than_read_fail_only_the_job_shape_pin(
    tmp_path: Path, name: str, old: str, new: str
) -> None:
    # The key set says `permissions` is there; only the value says how much it
    # grants. `write-all` and `contents: write` both leave every key, step and
    # text pin green, so the value is its own assertion.
    path = scratch_workflow_with_permissions(tmp_path, name, old, new)
    assert failed_pins(path) == [PIN_SHAPE], (
        f"the permissions mutation {name!r} must fail the job-shape pin and no "
        f"other pin, because the job must grant only contents: read"
    )


# One row per wider workflow-root permissions value. The root is the default
# every job without its own block inherits, so it bounds the test job too.
ROOT_PERMISSION_MUTATIONS = (
    (
        "root-permissions-write-all",
        "permissions:\n  contents: read\n",
        "permissions: write-all\n",
    ),
    (
        "root-permissions-contents-write",
        "permissions:\n  contents: read\n",
        "permissions:\n  contents: write\n",
    ),
    (
        "root-permissions-extra-scope",
        "permissions:\n  contents: read\n",
        "permissions:\n  contents: read\n  issues: write\n",
    ),
)


@pytest.mark.parametrize(
    "name, old, new",
    ROOT_PERMISSION_MUTATIONS,
    ids=[row[0] for row in ROOT_PERMISSION_MUTATIONS],
)
def test_workflow_root_permissions_wider_than_read_fail_only_the_job_shape_pin(
    tmp_path: Path, name: str, old: str, new: str
) -> None:
    # A wider root token reaches every job that does not name its own, so the
    # header's no-write claim rests on this value.
    path = scratch_workflow_with_root_text(tmp_path, name, old, new)
    assert failed_pins(path) == [PIN_SHAPE], (
        f"the root permissions mutation {name!r} must fail the job-shape pin and "
        f"no other pin, because the root must grant only contents: read"
    )


def test_an_empty_permissions_block_on_the_advisory_job_fails_the_job_shape_pin(
    tmp_path: Path,
) -> None:
    # An empty `permissions:` parses as None, and the per-job loop treats None as
    # omitted, so this is the one shape only the advisory job's own value
    # assertion refuses: the job must set the reviewed value.
    path = scratch_workflow_with_permissions(
        tmp_path,
        "empty-permissions",
        "    permissions:\n      contents: read\n",
        "    permissions:\n",
    )
    assert failed_pins(path) == [PIN_SHAPE], (
        "an empty permissions block on the advisory job must fail the job-shape "
        "pin and no other pin, because the job must set contents: read"
    )


def test_a_multiline_runs_on_fails_only_the_job_shape_pin(tmp_path: Path) -> None:
    # A plain scalar continuation keeps `runs-on: ubuntu-latest` as the first
    # line, so the prefix check reads it as reviewed while the parsed value is
    # `ubuntu-latest self-hosted`.
    path = scratch_workflow_with_permissions(
        tmp_path,
        "multiline-runs-on",
        "    runs-on: ubuntu-latest\n",
        "    runs-on: ubuntu-latest\n      self-hosted\n",
    )
    assert failed_pins(path) == [PIN_SHAPE], (
        "a multi-line runs-on must fail the job-shape pin and no other pin, "
        "because the parsed value is what GitHub schedules on"
    )


# One row per timeout value that is not the reviewed integer. `5.0` is last
# because `5.0 == 5` in Python, so only a type check refuses it.
TIMEOUT_MUTATIONS = (
    ("timeout-zero", "    timeout-minutes: 5\n", "    timeout-minutes: 0\n"),
    ("timeout-too-large", "    timeout-minutes: 5\n", "    timeout-minutes: 360\n"),
    ("timeout-string", "    timeout-minutes: 5\n", '    timeout-minutes: "5"\n'),
    ("timeout-null", "    timeout-minutes: 5\n", "    timeout-minutes:\n"),
    ("timeout-float", "    timeout-minutes: 5\n", "    timeout-minutes: 5.0\n"),
)


@pytest.mark.parametrize(
    "name, old, new",
    TIMEOUT_MUTATIONS,
    ids=[row[0] for row in TIMEOUT_MUTATIONS],
)
def test_a_timeout_that_is_not_the_reviewed_integer_fails_only_the_job_shape_pin(
    tmp_path: Path, name: str, old: str, new: str
) -> None:
    # Presence alone let a zero, an hour-changed value, a quoted string, an
    # empty key and a float through; the typed integer is the claim.
    path = scratch_workflow_with_permissions(tmp_path, name, old, new)
    assert failed_pins(path) == [PIN_SHAPE], (
        f"the timeout mutation {name!r} must fail the job-shape pin and no "
        f"other pin, because the job must set the reviewed integer"
    )


# One row per sibling job that stops inheriting the read-only root, plus a job
# that does not exist in the reviewed workflow at all.
SIBLING_PERMISSION_MUTATIONS = (
    (
        "sibling-job-permissions-write-all",
        "    runs-on: ${{ matrix.os }}\n",
        "    runs-on: ${{ matrix.os }}\n    permissions: write-all\n",
    ),
    (
        "sibling-job-permissions-contents-write",
        "    timeout-minutes: 80\n    permissions:\n      contents: read\n",
        "    timeout-minutes: 80\n    permissions:\n      contents: write\n",
    ),
    (
        "new-job-permissions-write-all",
        "\njobs:\n",
        "\njobs:\n"
        "  extra:\n"
        "    name: extra\n"
        "    runs-on: ubuntu-latest\n"
        "    permissions: write-all\n"
        "    steps:\n"
        "      - uses: actions/checkout@v7\n",
    ),
)


@pytest.mark.parametrize(
    "name, old, new",
    SIBLING_PERMISSION_MUTATIONS,
    ids=[row[0] for row in SIBLING_PERMISSION_MUTATIONS],
)
def test_a_sibling_job_wider_than_read_fails_only_the_job_shape_pin(
    tmp_path: Path, name: str, old: str, new: str
) -> None:
    # A job with its own block stops inheriting the root, so each job's value is
    # read, and a new job has to meet the same rule.
    path = scratch_workflow_with_root_text(tmp_path, name, old, new)
    assert failed_pins(path) == [PIN_SHAPE], (
        f"the sibling job mutation {name!r} must fail the job-shape pin and no "
        f"other pin, because every job may omit permissions or grant exactly "
        f"contents: read"
    )


def test_a_benign_workflow_level_environment_fails_only_the_environment_pin(
    tmp_path: Path,
) -> None:
    # A harmless name is refused too, which is the proof that the workflow level
    # is closed outright rather than filtered by name.
    path = scratch_workflow(tmp_path, "benign-env.yml", "env:\n  HARMLESS: value")
    assert failed_pins(path) == [PIN_ENVIRONMENT], (
        "any workflow-level env block must fail the environment pin, even when "
        "every name in it is harmless"
    )


@pytest.mark.parametrize(
    "name", sorted(SHELL_ALTERING_NAMES) + ["BASH_FUNC_python%%"]
)
def test_a_shell_changing_entry_below_the_workflow_level_fails_only_the_environment_pin(
    tmp_path: Path, name: str
) -> None:
    # Below the workflow level an env mapping is still expressible, so the name
    # rule has to refuse each of these on its own. The mapping extended here
    # belongs to another job, which no other pin in this module reads.
    path = scratch_workflow_with_environment_entry(
        tmp_path, "other-job-env.yml", f"{name}: value"
    )
    assert failed_pins(path) == [PIN_ENVIRONMENT], (
        f"an env entry named {name} must fail the environment pin and no other "
        f"pin, because it runs before the command it affects"
    )


# One row per way a step can differ from the reviewed one. Each row names the
# exact text it replaces inside the advisory job and the text it puts there, so
# the mutation is the smallest edit that expresses that shape. The same two
# actions appear in other jobs of this workflow, so the replacement is confined
# to the advisory job's own block.
STEP_MUTATIONS = (
    (
        "checkout-repository-and-ref",
        "          persist-credentials: false\n",
        "          persist-credentials: false\n"
        "          repository: other/repo\n"
        "          ref: noop\n",
    ),
    (
        "checkout-flow-env-path",
        "      - uses: actions/checkout@v7\n",
        "      - uses: actions/checkout@v7\n        env: {PATH: /tmp/fake-bin}\n",
    ),
    (
        "setup-python-flow-env-path",
        "      - uses: actions/setup-python@v7\n",
        "      - uses: actions/setup-python@v7\n"
        "        env: {PATH: /tmp/fake-bin}\n",
    ),
    (
        "checkout-quoted-env-pythonhome",
        "      - uses: actions/checkout@v7\n",
        '      - uses: actions/checkout@v7\n        "env": {PYTHONHOME: /tmp/fake}\n',
    ),
    (
        "checkout-quoted-if-false",
        "      - uses: actions/checkout@v7\n",
        '      - uses: actions/checkout@v7\n        "if": false\n',
    ),
    (
        "setup-python-extra-with-key",
        '          python-version: "3.12"\n',
        '          python-version: "3.12"\n          cache: pip\n',
    ),
)


def scratch_workflow_with_action_step(
    tmp_path: Path, name: str, old: str, new: str
) -> Path:
    """A copy of the real workflow with one action step of the job changed.

    The mutation is confined to the advisory job's own block, because the same
    checkout and setup-python actions appear in other jobs of this workflow.
    """
    source = WORKFLOW.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    start = next(
        index for index, line in enumerate(lines) if line.strip() == JOB + ":"
    )
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if _NEXT_TOP_LEVEL.match(lines[index]):
            end = index
            break
    block = "".join(lines[start:end])
    assert block.count(old) == 1, (
        f"the mutation anchor {old!r} must appear once in the {JOB!r} job"
    )
    mutated = "".join(lines[:start]) + block.replace(old, new, 1) + "".join(
        lines[end:]
    )
    path = tmp_path / f"{name}.yml"
    path.write_text(mutated, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "name, old, new",
    STEP_MUTATIONS,
    ids=[row[0] for row in STEP_MUTATIONS],
)
def test_a_step_that_differs_from_the_reviewed_step_fails_only_the_payload_pin(
    tmp_path: Path, name: str, old: str, new: str
) -> None:
    # `with`, flow-style `env`, quoted `"env"`, quoted `"if"` and an extra `with`
    # key are the shapes a piecewise step check misses: a flowed or quoted key
    # never appears as a bare `env:` or `if:` line, so the line count and the
    # guard line comparison read the step as unchanged.
    path = scratch_workflow_with_action_step(tmp_path, name, old, new)
    assert failed_pins(path) == [PIN_PAYLOAD], (
        f"the step mutation {name!r} must fail the payload pin and no other "
        f"pin, because the two action steps are pinned whole"
    )
