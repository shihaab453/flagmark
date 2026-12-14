"""Pins on the CI workflow's triggers, so a pull request branch runs once.

``.github/workflows/ci.yml`` started its ``on:`` block with a bare ``push:``,
so a push to a pull request branch started the whole matrix twice: once for the
push event and once for the pull_request event. The two runs carry different
concurrency refs, so neither cancels the other.

The push trigger is now the main branch only. A pull request branch is covered
by the pull_request event, and main still gets a push run for post-merge
verification. Tag pushes no longer run the matrix either, which is intended
because nothing publishes from this workflow.

Each node parses the workflow as YAML and asserts one trigger shape. The push
branch list must be a real list holding exactly ``main``, the trigger set must
be exactly the three events, and ``pull_request`` must stay unfiltered. A bare
``push:``, a scalar or mapping branch filter, an added ``release:`` or
``schedule:`` trigger and a filter under ``pull_request`` each turn a named
node red, so a later edit cannot quietly re-enable the duplicate run or add an
event the workflow never had.

Two rules come from GitHub's own syntax rather than from what a YAML parser can
see, so each is stated here and pinned by name.

The first is the shape of ``workflow_dispatch``. GitHub enables a manual run only
when the value is null, which is the shape this workflow uses, or a mapping whose
only key is ``inputs``, holding one mapping per input. An input definition may
carry only ``description``, ``required``, ``default``, ``type`` and ``options``,
and ``type`` must be one GitHub documents: ``boolean``, ``choice``, ``number``,
``environment`` or ``string``. Every other value is refused by name, among them
``false``, ``no``, ``0``, an empty string, a list, a block carrying ``branches``
or ``types``, and an input that is not a mapping or that carries an undocumented
key or type. A falsy value states the key without enabling the event, so the
file still reads as a manual-dispatch workflow while no manual run is offered.

The second is the spelling of the trigger block's key. An unquoted ``on``,
``true``, ``yes`` or ``y`` all resolve to the same boolean under a YAML 1.1
loader, so the parsed document cannot say which one the file used, while GitHub
reads only the literal event name. A file that spells the block ``true:``
therefore parses here with a complete trigger mapping and runs no event at all,
so the raw text is read as well and the key's own token must be exactly ``on``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"

# A top-level key starts at column 0 with the key token, then a colon. Keys and
# values inside a block are indented, so this finds only the workflow's own keys.
_TOP_LEVEL_KEY = re.compile(r"^(?P<key>[^\s#][^:]*?)\s*:")

# Every one of these unquoted keys resolves to the boolean ``True`` under a YAML
# 1.1 loader. GitHub keeps the key as a string, so only ``on`` names an event.
_BOOLEAN_TRUE_SPELLINGS = frozenset({"on", "true", "yes", "y"})

# GitHub's documented shape for a manual dispatch. ``inputs`` is the only key the
# event accepts, and each input takes only these keys and types.
_DISPATCH_KEYS = frozenset({"inputs"})
_DISPATCH_INPUT_KEYS = frozenset({"description", "required", "default", "type", "options"})
_DISPATCH_INPUT_TYPES = frozenset({"boolean", "choice", "number", "environment", "string"})

# The scratch workflow is written here rather than cut from the real file, so a
# permitted edit to this workflow, such as adding a dispatch input, cannot make
# a scratch node fail for a reason that is not the value under test.
_SCRATCH_PREFIX = 'name: CI\n{key}:\n  push:\n    branches: [main]\n  pull_request:\n'
_SCRATCH_SUFFIX = (
    "jobs:\n"
    "  test:\n"
    "    runs-on: ubuntu-latest\n"
    "    steps:\n"
    "      - run: echo scratch\n"
)


def _unquote(token: str) -> str:
    """Return a key token without a matching pair of surrounding quotes."""
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
        return token[1:-1]
    return token


def _top_level_key_tokens(text: str) -> list[str]:
    """Return every top-level key token in the raw workflow text, in order."""
    tokens = []
    for line in text.splitlines():
        if not line or line[0] in " \t#":
            continue
        match = _TOP_LEVEL_KEY.match(line)
        if match is not None:
            tokens.append(_unquote(match.group("key").strip()))
    return tokens


def _trigger_key_token(text: str) -> str:
    """Return the raw key token of the trigger block, read from the file text."""
    tokens = _top_level_key_tokens(text)
    spellings = [token for token in tokens if token.lower() in _BOOLEAN_TRUE_SPELLINGS]
    assert len(spellings) == 1, (
        "the raw text has no single top-level key spelled as a YAML 1.1 boolean: "
        f"{tokens!r}"
    )
    return spellings[0]


def _on_block(path: Path = WORKFLOW) -> tuple[Any, dict[Any, Any]]:
    """Return the parser's ``on`` key and its mapping, read from the YAML file."""
    yaml = pytest.importorskip("yaml")
    text = path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert isinstance(workflow, dict), f"{path} does not parse as a mapping"
    # A YAML 1.1 loader reads the unquoted ``on`` key as the boolean ``True``;
    # a 1.2 loader keeps the string. Accept either, never both. The key the
    # parser produced is returned so a node can report it.
    keys = [key for key in (True, "on") if key in workflow]
    assert len(keys) == 1, f"{path} has no single trigger mapping: {sorted(map(repr, workflow))}"
    # Both spellings parse to the same dict, so the raw text is the only record
    # of which one the file used, and GitHub runs only the literal ``on``.
    token = _trigger_key_token(text)
    assert token == "on", (
        f"{path} spells the trigger block's key {token!r}; GitHub reads only the "
        "literal ``on`` key, and a YAML 1.1 loader resolves "
        f"{sorted(_BOOLEAN_TRUE_SPELLINGS)} to the same boolean, so the file's own "
        "spelling is what decides whether any event runs"
    )
    triggers = workflow[keys[0]]
    assert isinstance(triggers, dict), f"{path} trigger block is not a mapping: {triggers!r}"
    return keys[0], triggers


def _triggers(path: Path = WORKFLOW) -> dict[Any, Any]:
    """Return the workflow's ``on:`` mapping, parsed from the YAML file."""
    return _on_block(path)[1]


def _dispatch_refusal(value: Any) -> str | None:
    """Return the named reason a ``workflow_dispatch`` value is refused, or None.

    The rule is GitHub's, not this parser's: a null value or a mapping of
    ``inputs`` enables the event, and nothing else does.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        return (
            "the workflow_dispatch value is not a mapping, so it states the key "
            f"without enabling a manual run: {value!r}"
        )
    unexpected = sorted(set(value) - _DISPATCH_KEYS)
    if unexpected:
        return (
            "the workflow_dispatch block carries a key GitHub does not accept for "
            f"this event: {unexpected!r}"
        )
    inputs = value.get("inputs")
    if inputs is None:
        return None
    if not isinstance(inputs, dict):
        return f"the workflow_dispatch inputs value is not a mapping: {inputs!r}"
    for name, definition in inputs.items():
        if not isinstance(definition, dict):
            return f"the workflow_dispatch input {name!r} is not a mapping: {definition!r}"
        undocumented = sorted(set(definition) - _DISPATCH_INPUT_KEYS)
        if undocumented:
            return (
                f"the workflow_dispatch input {name!r} carries a key GitHub does not "
                f"accept: {undocumented!r}"
            )
        kind = definition.get("type")
        if kind is not None and kind not in _DISPATCH_INPUT_TYPES:
            return f"the workflow_dispatch input {name!r} has an undocumented type: {kind!r}"
    return None


def _scratch_workflow(dispatch: str = "", trigger_key: str = "on") -> str:
    """Return a small workflow whose trigger key and dispatch value are asked for.

    ``dispatch`` is the text after the ``workflow_dispatch:`` colon, so the empty
    string is the bare key this workflow uses and ``" false"`` is a falsy value.
    """
    return (
        _SCRATCH_PREFIX.format(key=trigger_key)
        + f"  workflow_dispatch:{dispatch}\n"
        + _SCRATCH_SUFFIX
    )


def test_push_trigger_is_the_main_branch_only():
    """A push runs the matrix on main only, never on a branch or a tag."""
    triggers = _triggers()
    assert "push" in triggers, "the push trigger is missing, so main gets no post-merge run"
    push = triggers["push"]
    assert isinstance(push, dict), f"the push trigger has no filter, so every branch and tag runs: {push!r}"
    assert set(push) == {"branches"}, f"the push trigger carries an unexpected filter: {sorted(push)}"
    branches = push["branches"]
    assert isinstance(branches, list), (
        "the push trigger's branches is not a list, so its shape is unpinned: "
        f"{branches!r}"
    )
    # These two run before the exact equality, so each can be the assertion
    # that actually fails: a non-string or wildcard element is reported as
    # itself instead of as a generic list mismatch.
    non_strings = [name for name in branches if not isinstance(name, str)]
    assert not non_strings, f"the push trigger's branches holds a non-string element: {non_strings!r}"
    wildcards = [name for name in branches if "*" in name]
    assert not wildcards, f"the push trigger's branches matches a wildcard: {wildcards!r}"
    assert branches == ["main"], f"the push trigger is not the main branch only: {branches!r}"


def test_trigger_set_is_exactly_the_three_events():
    """The trigger set is exactly push, pull_request and workflow_dispatch."""
    key, triggers = _on_block()
    # The keys inside the block stay strings; only the top-level bare ``on``
    # becomes ``True`` under a YAML 1.1 loader, which ``key`` names.
    assert set(triggers) == {"push", "pull_request", "workflow_dispatch"}, (
        f"the trigger set under {key!r} is not exactly push, pull_request and "
        f"workflow_dispatch: {sorted(map(repr, triggers))}"
    )


def test_pull_request_trigger_stays_unfiltered():
    """Every pull request runs the matrix, with no path, branch or type filter."""
    triggers = _triggers()
    assert "pull_request" in triggers, "the pull_request trigger is missing, so pull requests run nothing"
    filters = triggers["pull_request"]
    # A null trigger and an empty mapping are the same thing to GitHub: both
    # run on every pull request with no filter. Anything else is a filter.
    assert filters is None or filters == {}, (
        f"the pull_request trigger has a filter beneath it: {filters!r}"
    )


def test_workflow_dispatch_trigger_stays_enabled():
    """A manual dispatch still runs the matrix, in one of GitHub's two shapes.

    GitHub accepts a null value, which is the shape this workflow uses, or a
    mapping whose only key is ``inputs``, holding one mapping per input with the
    documented keys and type. Any other value states the key without enabling
    the event: ``false``, ``no``, ``0``, an empty string, a list, or a block
    carrying a key or input shape GitHub does not document. Each of those is
    refused by the named reason ``_dispatch_refusal`` returns.
    """
    triggers = _triggers()
    assert "workflow_dispatch" in triggers, "the workflow_dispatch trigger is missing"
    refusal = _dispatch_refusal(triggers["workflow_dispatch"])
    assert refusal is None, refusal


@pytest.mark.parametrize(
    "value",
    [
        "false",
        "no",
        "0",
        '""',
        "[]",
        "{branches: [main]}",
        "{types: [opened]}",
        "{inputs: [page]}",
        "{inputs: {page: 1}}",
        "{inputs: {page: {type: toggle}}}",
        "{inputs: {page: {description: a, widget: b}}}",
    ],
    ids=[
        "false",
        "no",
        "zero",
        "empty-string",
        "empty-list",
        "branches-key",
        "types-key",
        "inputs-not-a-mapping",
        "input-not-a-mapping",
        "undocumented-input-type",
        "undocumented-input-key",
    ],
)
def test_a_falsy_or_unexpected_workflow_dispatch_value_is_refused(tmp_path, value):
    """A dispatch value that does not enable the event is refused by name.

    The value is written into a small scratch workflow, so the refusal comes from
    the same check the node above runs on the real file, and dropping that check
    hands a disabled manual dispatch back as a pass.
    """
    scratch = tmp_path / "ci.yml"
    scratch.write_text(_scratch_workflow(f" {value}"), encoding="utf-8")
    triggers = _triggers(scratch)
    assert "workflow_dispatch" in triggers, (
        f"workflow_dispatch: {value} did not parse as a key at all, so the node "
        "would pass without testing the value"
    )
    refusal = _dispatch_refusal(triggers["workflow_dispatch"])
    assert refusal is not None, (
        f"workflow_dispatch: {value} passed the pin, so the pin does not demand an "
        "enabled manual dispatch"
    )


def test_a_workflow_whose_trigger_key_is_not_spelled_on_is_refused(tmp_path):
    """A ``true:`` block parses with every trigger and runs no event, so it fails.

    Under a YAML 1.1 loader ``true:`` and ``on:`` are the same key, so the parsed
    document cannot tell them apart and the trigger set node above stays green.
    Only the raw text names the spelling, and GitHub reads only the literal
    ``on``, so the scratch workflow is refused before any trigger is judged.
    """
    yaml = pytest.importorskip("yaml")
    scratch = tmp_path / "ci.yml"
    scratch.write_text(_scratch_workflow("", trigger_key="true"), encoding="utf-8")
    # The mutation leaves a complete trigger mapping behind, which is why this
    # needs the raw text and not a different parse.
    workflow = yaml.safe_load(scratch.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict) and True in workflow, (
        f"the scratch workflow no longer parses to a trigger block: {workflow!r}"
    )
    with pytest.raises(AssertionError, match="GitHub reads only the"):
        _triggers(scratch)
