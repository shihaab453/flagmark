"""Record-time input validation for ``scripts/refresh_counts.py``.

Each node names one refusal or one allowed case: a red report, a nested
testsuite (direct or behind a wrapper), a testcase outside a testsuite, a
failure or error element outside a testcase, a malformed or negative count, a
report with no test cases, an uncounted failure or error element, a report whose XML
declaration names an encoding the reader cannot use (an unknown name, a
multi-byte encoding the parser cannot produce here, or a codec that is not a
text decoding), a report whose declaration the parser does support, a suite
whose own arithmetic is impossible under a summing total, a dirty tree, a
rename into the excluded report path, untracked files inside and outside a new
directory, a non-test file under ``tests/``, a ``*_test.py`` file outside
``tests/``, an untracked nested repository and an ignored one, an untracked
symlink to an outside directory of tests and an ignored one, a config-named
symlink ignored and untracked, the allowed untracked link inside ``.venv``,
every collection config file including ``pytest.toml`` and an untracked
``pyproject.toml``, an ignored test file and an ignored directory holding one,
the allowed caches and coverage output including a vendored repository and a
link inside ``.venv``, a root pytest.ini, an ignored root config file and an
ignored root config link under a skipped directory, the allowed link and
ignored build file below and outside that root, an untracked config file
above the root, an ignored config file, config link, conftest and package
initializers above it, an untracked checkout-top initializer, an ignored
initializer link above it, every loadable non-source initializer suffix above
it refused, an ignored initializer in a skipped directory allowed, and an
ignored non-config file above it allowed, a change outside the
``--root`` directory, a second record at a subdirectory root over
already-edited count pages, the allowed paths, a skip-worktree tracked report,
an assume-unchanged tracked test file, a tracked count page symlinked outside
the repository root, a report the checkout tracks
and has not changed, the refused report the checkout tracks and has changed,
a refused tracked report whose own name is git pathspec magic, both of those
refusals when the caller already forces literal pathspecs, a named refusal
when a caller's global glob pathspec setting is incompatible with the forced
literal one, and a green record on a clean tree. The tree
rule runs in the CLI entry point, so every node drives the tool as a child
process and checks that no page byte changed on a refusal.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from importlib.machinery import all_suffixes
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REFRESH_COUNTS = ROOT / "scripts" / "refresh_counts.py"
DOCS_CONTRACT = ROOT / "tests" / "test_docs_contract.py"

GREEN_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

RED_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="1" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <failure message="planted"/>
    </testcase>
  </testsuite>
</testsuites>
"""

NESTED_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="3" failures="0" errors="0" skipped="0">
    <testcase classname="outer" name="a"/>
    <testsuite name="inner" tests="2" failures="0" errors="0" skipped="0">
      <testcase classname="inner" name="b"/>
    </testsuite>
  </testsuite>
</testsuites>
"""

WRAPPED_NESTED_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="outer" name="a"/>
    <wrapper>
      <testsuite name="inner" tests="1" failures="0" errors="0" skipped="0">
        <testcase classname="inner" name="b"/>
      </testsuite>
    </wrapper>
  </testsuite>
</testsuites>
"""

STRAY_TESTCASE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testcase classname="outer" name="stray">
    <failure message="stray failure"/>
  </testcase>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

STRAY_FAILURE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
    <failure message="uncounted outside testcase"/>
  </testsuite>
</testsuites>
"""

FOREIGN_JUNIT_REPORTS = (
    (
        "namespaced",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites xmlns:x="urn:test">
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <x:failure message="namespaced failure"/>
    </testcase>
  </testsuite>
</testsuites>
""",
        "namespace-qualified element(s)",
    ),
    (
        "wrong-case",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <Failure message="wrong case"/>
    </testcase>
  </testsuite>
</testsuites>
""",
        "unexpected element(s) Failure",
    ),
    (
        "wrapper-root",
        """\
<?xml version="1.0" encoding="utf-8"?>
<wrapper>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</wrapper>
""",
        "root element 'wrapper'",
    ),
    (
        "testcase-under-testsuites",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testcase classname="outer" name="stray">
    <failure message="stray failure"/>
  </testcase>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
""",
        "has a testcase under 'testsuites'",
    ),
    (
        "failure-under-testsuite",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
    <failure message="stray failure"/>
  </testsuite>
</testsuites>
""",
        "has a failure under 'testsuite'",
    ),
    (
        "testcase-inside-testcase",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="outer" name="a">
      <testcase classname="inner" name="b">
        <failure message="nested failure"/>
      </testcase>
    </testcase>
  </testsuite>
</testsuites>
""",
        "has a testcase under 'testcase'",
    ),
    (
        "failure-inside-skipped",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <skipped type="pytest.skip" message="skip">
        <failure message="nested failure"/>
      </skipped>
    </testcase>
  </testsuite>
</testsuites>
""",
        "has a failure under 'skipped'",
    ),
    (
        "failure-inside-properties",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <properties>
      <failure message="nested failure"/>
    </properties>
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
""",
        "has a failure under 'properties'",
    ),
    (
        "testsuites-inside-testsuites",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuites>
    <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
      <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
    </testsuite>
  </testsuites>
</testsuites>
""",
        "nests a testsuites element",
    ),
    (
        "testsuites-inside-testcase",
        """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <testsuites/>
    </testcase>
  </testsuite>
</testsuites>
""",
        "nests a testsuites element",
    ),
)


SUBTEST_OUTSIDE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="0" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

SKIPPED_OUTSIDE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="2">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

SKIPPED_ELEMENT_MISMATCH_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <skipped type="pytest.skip" message="skip"/>
    </testcase>
  </testsuite>
</testsuites>
"""

EMPTY_SUITE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="0" failures="0" errors="0" skipped="0"/>
</testsuites>
"""

ELEMENT_FAILURE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <failure message="uncounted"/>
    </testcase>
  </testsuite>
</testsuites>
"""

ELEMENT_ERROR_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <error message="uncounted"/>
    </testcase>
  </testsuite>
</testsuites>
"""

TWO_CASES_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="2" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
    <testcase classname="tests.test_scale_memory" name="test_one_scale"/>
  </testsuite>
</testsuites>
"""

# The totals add up: 1 declared test, 1 testcase element, so the aggregate reads
# as one passed test and no subtests. The first suite on its own is impossible,
# because it declares no tests and carries a testcase.
SUMMED_SUBTEST_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="first" tests="0" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
  <testsuite name="second" tests="1" failures="0" errors="0" skipped="0"/>
</testsuites>
"""

UNKNOWN_ENCODING_REPORT = """\
<?xml version="1.0" encoding="latin-9"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""


def _load(name: str, path: Path):
    """Load a module by path, registering it so its dataclasses resolve."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    env["GIT_NO_LAZY_FETCH"] = "1"
    if extra is not None:
        env.update(extra)
    return env


def _run(
    root: Path, *arguments: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REFRESH_COUNTS), "--root", str(root), *arguments],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(extra_env),
    )


def _git(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=_env(),
    )


def _write_fixture_tree(root: Path) -> None:
    _load("docs_contract_input", DOCS_CONTRACT)._write_fixture_tree(root)


def _commit(root: Path, message: str = "fixture") -> None:
    _git(root, "add", "-A")
    committed = _git(
        root,
        "-c",
        "user.name=Shihaab Alam",
        "-c",
        "user.email=shihaabxd3@gmail.com",
        "-c",
        "core.hooksPath=",
        "commit",
        "-qm",
        message,
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr


def _write_checkout(root: Path) -> None:
    """A fixture tree committed as one checkout, with no inherited hooks."""
    _write_fixture_tree(root)
    _git(root, "init", "-q")
    _commit(root)


def _nested_repository(path: Path, relative: str) -> None:
    """A committed nested repository, whose files git reports as one entry."""
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    file = path / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("def test_sneaky():\n    assert True\n", encoding="utf-8")
    _commit(path, "nested")


def _pages(root: Path) -> dict[Path, bytes]:
    module = _load("refresh_counts_input", REFRESH_COUNTS)
    return {
        relative: (root / relative).read_bytes() for relative in module.COUNT_PAGES
    }


def _report(root: Path, text: str, name: str = "report.xml") -> Path:
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_red_junit_report_is_refused_and_no_block_is_written(tmp_path):
    """Exit 2 names the failure counts and nothing on the pages moves."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, RED_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "is not green" in result.stdout
    assert "1 failure(s) and 0 error(s) declared" in result.stdout
    assert "a recorded line must come from a green run" in result.stdout
    assert _pages(root) == before


def test_a_nested_testsuite_is_refused_by_the_flat_report_rule(tmp_path):
    """Exit 2 names the nested shape and the flat shape that is accepted."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, NESTED_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "nests a testsuite inside a testsuite" in result.stdout
    assert "reads pytest's flat report shape only" in result.stdout
    assert _pages(root) == before


def test_a_nested_testsuite_behind_a_wrapper_is_still_refused(tmp_path):
    """A non-testsuite wrapper must not hide a descendant testsuite."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, WRAPPED_NESTED_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "nests a testsuite inside a testsuite" in result.stdout
    assert _pages(root) == before


def test_a_stray_testcase_outside_a_testsuite_is_refused(tmp_path):
    """A failed testcase directly under testsuites cannot hide from the record."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, STRAY_TESTCASE_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "testcase element(s) outside a testsuite" in result.stdout
    assert "reads pytest's flat report shape only" in result.stdout
    assert _pages(root) == before


def test_a_failure_outside_a_testcase_is_refused(tmp_path):
    """A failure element outside any testcase cannot be read as green."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, STRAY_FAILURE_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "failure or error element(s) outside a testcase" in result.stdout
    assert "reads pytest's flat report shape only" in result.stdout
    assert _pages(root) == before


@pytest.mark.parametrize(
    "name,text,expected", FOREIGN_JUNIT_REPORTS, ids=[case[0] for case in FOREIGN_JUNIT_REPORTS]
)
def test_a_foreign_or_wrapped_junit_element_is_refused(tmp_path, name, text, expected):
    """Namespaced, wrong-case or wrapper-root shapes cannot hide a failure."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, text)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert expected in result.stdout
    assert "reads pytest's flat report shape only" in result.stdout
    assert "Traceback" not in result.stdout
    assert "Traceback" not in result.stderr
    assert _pages(root) == before


def test_a_report_with_no_testcase_elements_is_refused(tmp_path):
    """A testsuite with no testcase children has no run to record."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, EMPTY_SUITE_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "has no test cases" in result.stdout
    assert _pages(root) == before


def test_a_non_integer_or_negative_count_is_refused(tmp_path):
    """Every declared count refuses when it is malformed or below zero."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = tmp_path / "counts.xml"
    before = _pages(root)
    cases = (
        ("tests", "abc", "non-integer"),
        ("tests", "-1", "negative"),
        ("failures", "many", "non-integer"),
        ("failures", "-2", "negative"),
        ("errors", "nope", "non-integer"),
        ("errors", "-3", "negative"),
        ("skipped", "a few", "non-integer"),
        ("skipped", "-4", "negative"),
    )
    for attribute, value, kind in cases:
        counts = {
            "tests": "1",
            "failures": "0",
            "errors": "0",
            "skipped": "0",
            attribute: value,
        }
        report.write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<testsuites>\n"
            f'  <testsuite name="pytest" tests="{counts["tests"]}" '
            f'failures="{counts["failures"]}" errors="{counts["errors"]}" '
            f'skipped="{counts["skipped"]}">\n'
            '    <testcase classname="tests.test_scale_memory" '
            'name="test_one_plain"/>\n'
            "  </testsuite>\n"
            "</testsuites>\n",
            encoding="utf-8",
        )

        result = _run(root, "--record", str(report))

        assert result.returncode == 2, (attribute, value)
        assert f"{kind} {attribute}" in result.stdout, (
            attribute,
            value,
            result.stdout,
        )
        assert value in result.stdout
        assert "must each be a non-negative integer" in result.stdout
        assert _pages(root) == before


def test_a_report_whose_arithmetic_does_not_hold_is_refused(tmp_path):
    """A negative subtest or passed total refuses and names the real culprit."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    before = _pages(root)

    outside = _report(root, SUBTEST_OUTSIDE_REPORT, "outside.xml")
    result = _run(root, "--record", str(outside))

    assert result.returncode == 2
    assert "does not add up" in result.stdout
    assert "subtests fall outside its testcases" in result.stdout
    assert "it declares 0 tests but carries 1 testcase element," in result.stdout
    assert _pages(root) == before

    skipped_outside = _report(root, SKIPPED_OUTSIDE_REPORT, "skipped.xml")
    result = _run(root, "--record", str(skipped_outside))

    assert result.returncode == 2
    assert "does not add up" in result.stdout
    assert "it declares 2 skipped but carries only 1 testcase" in result.stdout
    assert "carries only 1 testcase element, so the passed total" in result.stdout
    assert "subtests fall outside" not in result.stdout
    assert _pages(root) == before

    mismatch = _report(root, TWO_CASES_REPORT, "mismatch.xml")
    result = _run(root, "--record", str(mismatch))

    assert result.returncode == 2
    assert "records 2 passed + 0 skipped = 2" in result.stdout
    assert "the tree selects 1" in result.stdout
    assert _pages(root) == before


def test_a_skipped_element_must_match_the_declared_skipped_count(tmp_path):
    """A testcase skipped element with suite skipped=0 is not counted as passed."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, SKIPPED_ELEMENT_MISMATCH_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "does not add up" in result.stdout
    assert "declares 0 skipped but carries 1 skipped testcase element" in result.stdout
    assert "1 passed, 0 skipped" not in result.stdout
    assert _pages(root) == before


def test_one_suite_cannot_hide_a_negative_subtest_total(tmp_path):
    """A summing total must not cancel a suite whose own counts are impossible."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, SUMMED_SUBTEST_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "does not add up" in result.stdout
    assert (
        "the testsuite at position 1 'first' declares 0 tests but carries 1 "
        "testcase element" in result.stdout
    )
    assert "so the subtest total would be -1" in result.stdout
    assert "1 passed, 0 skipped" not in result.stdout
    assert _pages(root) == before


# Every declared encoding this reader cannot use. The kinds differ: an unknown
# name raises LookupError, a multi-byte encoding the parser cannot produce
# through this reader raises ValueError, and a codec that is not a text decoding
# raises UnicodeError. All three are refusals. The parser's own wording is not
# pinned, because it names internals that differ between Python versions and
# between codecs; only the named refusal, a non-empty reason after it, and the
# rule sentence that follows are stable.
UNUSABLE_ENCODINGS = [
    "latin-9",
    "utf-32",
    "big5",
    "shift_jis",
    "utf-7",
    "undefined",
    "idna",
    "punycode",
]


@pytest.mark.parametrize("encoding", UNUSABLE_ENCODINGS)
def test_a_report_with_an_unusable_encoding_is_refused_by_name(tmp_path, encoding):
    """Every unusable declared encoding is a named refusal, never a traceback."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, UNKNOWN_ENCODING_REPORT.replace("latin-9", encoding))
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    prefix = (
        f"its XML declaration names the encoding {encoding}, which this reader "
        f"cannot use ("
    )
    assert prefix in result.stdout
    # A non-empty parser reason sits in the parentheses. Its wording belongs to
    # the running Python, so only its presence is checked.
    reason = result.stdout.split(prefix, 1)[1].split(")", 1)[0]
    assert reason.strip()
    assert "a report is read only when Python and its XML parser" in result.stdout
    assert "write it with UTF-8 or without an encoding declaration" in result.stdout
    assert "Traceback" not in result.stdout
    assert "Traceback" not in result.stderr
    assert _pages(root) == before



def test_a_report_whose_declaration_is_supported_still_records(tmp_path):
    """A decodable declared encoding still records: only unusable ones refuse."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = tmp_path / "utf16.xml"
    report.write_bytes(
        UNKNOWN_ENCODING_REPORT.replace("latin-9", "utf-16").encode("utf-16")
    )

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


WIDE_ENCODING_FORMS = (
    "utf-32-le-bom",
    "utf-32-be-bom",
    "utf-32-le-nobom",
    "utf-32-be-nobom",
    "utf-16-le-mismatch",
    "utf-16-be-mismatch",
)


@pytest.mark.parametrize("encoding_form", WIDE_ENCODING_FORMS)
def test_a_wide_encoded_report_without_readable_declaration_is_refused_by_name(
    tmp_path, encoding_form
):
    """A UTF-16 or UTF-32 byte-order mark or NUL pattern names its encoding."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    body = GREEN_REPORT.split("?>", 1)[1].lstrip()
    payloads = {
        "utf-32-le-bom": b"\xff\xfe\x00\x00" + body.encode("utf-32-le"),
        "utf-32-be-bom": b"\x00\x00\xfe\xff" + body.encode("utf-32-be"),
        "utf-32-le-nobom": body.encode("utf-32-le"),
        "utf-32-be-nobom": body.encode("utf-32-be"),
        "utf-16-le-mismatch": b"\xff\xfe" + GREEN_REPORT.encode("utf-16-le"),
        "utf-16-be-mismatch": b"\xfe\xff" + GREEN_REPORT.encode("utf-16-be"),
    }
    report = tmp_path / "wide.xml"
    report.write_bytes(payloads[encoding_form])
    before = _pages(root)

    result = _run(root, "--record", str(report))

    encoding = "UTF-32" if encoding_form.startswith("utf-32") else "UTF-16"
    assert result.returncode == 2
    assert f"the report bytes use {encoding} encoding" in result.stdout
    assert "write it with UTF-8" in result.stdout
    assert "Traceback" not in result.stdout
    assert "Traceback" not in result.stderr
    assert _pages(root) == before


def test_an_uncounted_failure_or_error_element_is_refused(tmp_path):
    """The element scan refuses what the suite attributes do not declare."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    before = _pages(root)

    failure = _report(root, ELEMENT_FAILURE_REPORT, "failure.xml")
    result = _run(root, "--record", str(failure))

    assert result.returncode == 2
    assert "is not green" in result.stdout
    assert "1 failure and 0 error element(s) present" in result.stdout
    assert _pages(root) == before

    error = _report(root, ELEMENT_ERROR_REPORT, "error.xml")
    result = _run(root, "--record", str(error))

    assert result.returncode == 2
    assert "is not green" in result.stdout
    assert "0 failure and 1 error element(s) present" in result.stdout
    assert _pages(root) == before


def test_a_dirty_tree_is_refused_at_record_time(tmp_path):
    """A tracked change outside the count pages refuses and names the file."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    config = root / "pyproject.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + "\n# local change\n", encoding="utf-8"
    )
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "has changes outside the generated count pages" in result.stdout
    assert "pyproject.toml" in result.stdout
    assert "commit them so the record names what ran" in result.stdout
    assert _pages(root) == before


def test_a_staged_rename_into_the_report_path_is_refused(tmp_path):
    """A rename's source is a tracked deletion even when its destination is excluded."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    real_code = root / "real_code.py"
    real_code.write_text(GREEN_REPORT, encoding="utf-8")
    _commit(root, "real code")
    before = _pages(root)
    moved = _git(root, "mv", "real_code.py", "report.xml")
    assert moved.returncode == 0, moved.stdout + moved.stderr

    result = _run(root, "--record", str(root / "report.xml"))

    assert result.returncode == 2
    assert "has changes outside the generated count pages" in result.stdout
    assert "real_code.py" in result.stdout
    assert _pages(root) == before


def test_the_status_parser_consumes_a_rename_source_once(tmp_path):
    """A rename source is read once; a copy source is not a change at all."""
    module = _load("refresh_counts_status", REFRESH_COUNTS)
    stream = (
        b"C  copy.py\0source.py\0"
        b"R  report.xml\0real_code.py\0"
        b"?? test_kept.py\0"
    )

    dirty, untracked, links = module._status_paths(
        stream, {"report.xml"}, tmp_path, ""
    )

    assert dirty == ["copy.py", "real_code.py"]
    assert untracked == ["test_kept.py"]
    assert links == []


def test_an_untracked_collectable_file_is_refused_at_record_time(tmp_path):
    """A new file under tests/ refuses and is named with the commit rule."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    unseen = root / "tests" / "test_unseen.py"
    unseen.write_text("def test_unseen():\n    assert True\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "tests/test_unseen.py" in result.stdout
    assert "commit them or add them to .gitignore before recording" in result.stdout
    assert _pages(root) == before


def test_an_untracked_non_test_file_under_tests_is_refused(tmp_path):
    """Any path under tests/ refuses, even one pytest would never collect."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    data = root / "tests" / "data.json"
    data.write_text("{}\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "tests/data.json" in result.stdout
    assert _pages(root) == before


def test_an_untracked_suffix_test_file_outside_tests_is_refused(tmp_path):
    """The suffix rule refuses a ``*_test.py`` that the prefix rule misses."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    suffix = root / "pkg" / "foo_test.py"
    suffix.parent.mkdir()
    suffix.write_text("def test_foo():\n    assert True\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "pkg/foo_test.py" in result.stdout
    assert _pages(root) == before


def test_a_test_file_in_an_untracked_directory_outside_tests_is_refused(tmp_path):
    """The all-files mode lists a new directory's contents instead of collapsing it."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    helpers = root / "newdir" / "test_helpers.py"
    helpers.parent.mkdir()
    helpers.write_text("def test_helper():\n    assert True\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "newdir/test_helpers.py" in result.stdout
    assert _pages(root) == before


def test_an_untracked_nested_repository_hiding_a_test_is_refused(tmp_path):
    """Git names a nested repository as one directory entry, so it is refused."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    _nested_repository(root / "nested", "tests/test_sneaky.py")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "nested/" in result.stdout
    # The hidden file is never named, because git does not list it at all.
    assert "test_sneaky.py" not in result.stdout
    assert _pages(root) == before


def test_an_ignored_nested_repository_hiding_a_test_is_refused(tmp_path):
    """An ignored nested repository is one directory entry in the ignored listing."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / ".gitignore").write_text("nested/\n", encoding="utf-8")
    _commit(root, "ignore")
    report = _report(tmp_path, GREEN_REPORT)
    _nested_repository(root / "nested", "tests/test_sneaky.py")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "nested/" in result.stdout
    assert "test_sneaky.py" not in result.stdout
    assert "untracked file(s)" not in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_untracked_symlink_to_an_outside_test_directory_is_refused(tmp_path):
    """A link to a directory is one file entry to git and a walk to pytest."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    outside = tmp_path / "outside"
    linked_test = outside / "tests" / "test_x.py"
    linked_test.parent.mkdir(parents=True)
    linked_test.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    os.symlink(outside, root / "linked")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    # The hole the refusal closes: git names the link as one plain file entry,
    # because the name is not collectable, while collection still reaches the
    # test outside the checkout.
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    assert "linked/tests/test_x.py" in collected.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked symlink(s) that the record rule refuses" in result.stdout
    assert "linked" in result.stdout
    assert "commit the target or remove the link" in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_ignored_symlink_to_an_outside_test_directory_is_refused(tmp_path):
    """An ignored link is not in git status, so the ignored listing names it."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / ".gitignore").write_text("linked\n", encoding="utf-8")
    _commit(root, "ignore")
    outside = tmp_path / "outside"
    linked_test = outside / "tests" / "test_x.py"
    linked_test.parent.mkdir(parents=True)
    linked_test.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    os.symlink(outside, root / "linked")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored symlink(s) that the record rule refuses" in result.stdout
    assert "linked" in result.stdout
    assert "untracked symlink(s)" not in result.stdout
    assert "commit the target or remove the link" in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_ignored_pytest_config_symlink_is_refused(tmp_path):
    """A root config name is loaded through an ignored link, so it refuses."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    _git(root, "init", "-q")
    (root / ".gitignore").write_text(
        ".pytest.ini\n.pytest.toml\n", encoding="utf-8"
    )
    _commit(root, "ignore")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config").write_text("[pytest]\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    for name in (".pytest.ini", ".pytest.toml"):
        link = root / name
        os.symlink(outside / "config", link)

        # The hole the refusal closes: discovery never enters a leading-dot
        # name, but pytest loads this file as configuration at the root and
        # ignores the tracked pyproject.toml behind it.
        loaded = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            env=_env(),
        )
        assert loaded.returncode == 0, loaded.stdout + loaded.stderr
        assert f"configfile: {name}" in loaded.stdout, (name, loaded.stdout)

        result = _run(root, "--record", str(report))

        assert result.returncode == 2, (name, result.stdout)
        assert "ignored symlink(s) that the record rule refuses" in result.stdout, (
            name,
            result.stdout,
        )
        assert f"refuses: {name};" in result.stdout, (name, result.stdout)
        assert "ignored file(s)" not in result.stdout, (name, result.stdout)
        assert "Traceback" not in result.stdout + result.stderr, (name, result.stdout)
        assert _pages(root) == before
        link.unlink()


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_untracked_pytest_config_symlink_is_refused(tmp_path):
    """An untracked link named .pytest.ini refuses as an entry, not as a file."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config").write_text("[pytest]\n", encoding="utf-8")
    os.symlink(outside / "config", root / ".pytest.ini")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked symlink(s) that the record rule refuses" in result.stdout
    assert "refuses: .pytest.ini;" in result.stdout
    assert "untracked file(s)" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_untracked_symlink_inside_a_skipped_directory_is_allowed(tmp_path):
    """Discovery never enters .venv, so a link there records; a root one refuses."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    outside = tmp_path / "outside"
    linked_test = outside / "tests" / "test_x.py"
    linked_test.parent.mkdir(parents=True)
    linked_test.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (root / ".venv" / "bin").mkdir(parents=True)
    os.symlink(outside, root / ".venv" / "bin" / "linked")
    report = _report(tmp_path, GREEN_REPORT)

    allowed = _run(root, "--record", str(report))

    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page

    # The same shape outside a skipped directory is entered, so it refuses.
    os.symlink(outside, root / "linked")
    before = _pages(root)

    refused = _run(root, "--record", str(report))

    assert refused.returncode == 2
    assert "untracked symlink(s) that the record rule refuses" in refused.stdout
    assert "refuses: linked;" in refused.stdout
    assert "Traceback" not in refused.stdout + refused.stderr
    assert _pages(root) == before


def test_an_untracked_root_pytest_ini_is_refused(tmp_path):
    """A root pytest.ini changes discovery and refuses by the config rule."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "pytest.ini" in result.stdout
    assert _pages(root) == before


def test_an_ignored_root_pytest_ini_below_a_skipped_directory_is_refused(
    tmp_path,
):
    """--root inside build still loads the config named at that root."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (checkout / ".gitignore").write_text(".pytest.ini\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    report = _report(tmp_path, GREEN_REPORT)
    (root / ".pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    before = _pages(root)

    # The hole the refusal closes: discovery starts at the root, not at the
    # checkout top, so the ignored name is loaded even though its parent
    # ``build`` is a directory pytest's default rule skips below the root.
    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert "configfile: .pytest.ini" in loaded.stdout, loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "build/pkg/.pytest.ini" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_ignored_root_pytest_config_symlink_below_a_skipped_directory_is_refused(
    tmp_path,
):
    """A config link at a root under build refuses by its own name."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (checkout / ".gitignore").write_text(".pytest.ini\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config").write_text("[pytest]\n", encoding="utf-8")
    os.symlink(outside / "config", root / ".pytest.ini")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert "configfile: .pytest.ini" in loaded.stdout, loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored symlink(s) that the record rule refuses" in result.stdout
    assert "refuses: build/pkg/.pytest.ini;" in result.stdout
    assert "ignored file(s)" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_a_link_inside_a_skipped_directory_below_the_root_is_allowed(tmp_path):
    """A skipped name below the root is not entered, so its link still records."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (checkout / ".gitignore").write_text("build/elsewhere/\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    outside = tmp_path / "outside"
    linked_test = outside / "tests" / "test_x.py"
    linked_test.parent.mkdir(parents=True)
    linked_test.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (root / ".venv" / "bin").mkdir(parents=True)
    os.symlink(outside, root / ".venv" / "bin" / "linked")
    # An ignored build file outside the root keeps the whole-checkout rule: its
    # own ``build`` component is skipped, exactly as it was before this change.
    elsewhere = checkout / "build" / "elsewhere"
    elsewhere.mkdir(parents=True)
    (elsewhere / "test_built.py").write_text(
        "def test_built():\n    assert True\n", encoding="utf-8"
    )
    report = _report(tmp_path, GREEN_REPORT)

    allowed = _run(root, "--record", str(report))

    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page

    # The same link name at the root itself is entered, so it refuses.
    os.symlink(outside, root / "linked")
    before = _pages(root)

    refused = _run(root, "--record", str(report))

    assert refused.returncode == 2
    assert "untracked symlink(s) that the record rule refuses" in refused.stdout
    assert "refuses: build/pkg/linked;" in refused.stdout
    assert "Traceback" not in refused.stdout + refused.stderr
    assert _pages(root) == before


def test_an_ignored_pytest_ini_above_the_root_is_refused(tmp_path):
    """--root build/pkg still loads the ignored config one level above it."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    # The root must carry no config of its own, or discovery would stop there.
    (root / "pyproject.toml").unlink()
    (checkout / ".gitignore").write_text(".pytest.ini\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    (checkout / "build" / ".pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    # The hole the refusal closes: the root has no config of its own, so
    # discovery climbs to ``build`` and loads the ignored name there.
    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert "configfile: .pytest.ini" in loaded.stdout, loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "build/.pytest.ini" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_untracked_pytest_ini_above_the_root_is_refused(tmp_path):
    """An untracked config above the root refuses by name, not by its ids.

    The ignored arm and the untracked arm of the ancestor rule are separate
    calls: an entry the checkout does not track arrives from ``git status``
    and an ignored one from ``git ls-files``. This node covers the untracked
    arm, where the file is neither committed nor ignored and pytest still
    loads it because the root carries no config of its own.
    """
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    # The root must carry no config of its own, or discovery would stop there.
    (root / "pyproject.toml").unlink()
    _git(checkout, "init", "-q")
    _commit(checkout)
    (checkout / "build" / ".pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    status = _git(checkout, "status", "--porcelain=v1")
    assert status.stdout.strip() == "?? build/.pytest.ini", status.stdout

    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert "configfile: .pytest.ini" in loaded.stdout, loaded.stdout

    result = _run(root, "--record", str(report))

    # Without the untracked arm the path rule misses this entry, and the record
    # then refuses only because the report's scale ids stop parsing. Both are
    # exit 2, so the named message is what pins this arm.
    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "build/.pytest.ini" in result.stdout
    assert "scale node ids" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_ignored_pytest_ini_symlink_above_the_root_is_refused(tmp_path):
    """A config link above the root refuses by its own entry, not by its ids."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    # Without this the root carries a config, discovery stops there, and the
    # ancestor link is never loaded. That shape is the recorded over-refusal.
    (root / "pyproject.toml").unlink()
    (checkout / ".gitignore").write_text(".pytest.ini\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config").write_text("[pytest]\n", encoding="utf-8")
    os.symlink(outside / "config", checkout / "build" / ".pytest.ini")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert "configfile: .pytest.ini" in loaded.stdout, loaded.stdout

    result = _run(root, "--record", str(report))

    # The link message, not the id-parse refusal the record falls back to when
    # the path rule misses this entry: the two outcomes are both exit 2, so
    # only the named message pins the link arm of the ancestor rule.
    assert result.returncode == 2
    assert "ignored symlink(s) that the record rule refuses" in result.stdout
    assert "refuses: build/.pytest.ini;" in result.stdout
    assert "ignored file(s)" not in result.stdout
    assert "test_scale_memory" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_ignored_conftest_above_the_root_is_refused(tmp_path):
    """The conftest arm is conservative: it refuses a file never imported.

    ``confcutdir`` defaults to ``rootdir``, and the fixture root carries its own
    ``pyproject.toml``, so ``rootdir`` sits at the root and an ignored
    ``build/conftest.py`` above it is never imported. The record refuses it
    anyway, which is the safe direction.
    """
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (checkout / ".gitignore").write_text("build/conftest.py\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    imported = tmp_path / "imported"
    (checkout / "build" / "conftest.py").write_text(
        f"from pathlib import Path\n\nPath({str(imported)!r}).write_text('x')\n",
        encoding="utf-8",
    )
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    assert f"rootdir: {root}" in collected.stdout, collected.stdout
    assert not imported.exists(), collected.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "build/conftest.py" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_ignored_init_above_the_root_is_refused(tmp_path):
    """An ignored package initializer above the root executes during collection."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / ".gitignore").write_text("build/__init__.py\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    imported = tmp_path / "imported"
    (checkout / "build" / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(imported)!r}).write_text('executed')\n",
        encoding="utf-8",
    )
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert imported.exists(), loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "build/__init__.py" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_ignored_non_source_initializer_above_the_root_is_refused(tmp_path):
    """Compiled and bytecode initializers are refused like __init__.py."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / "build" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / ".gitignore").write_text(
        "build/__init__*\n!build/__init__.py\n", encoding="utf-8"
    )
    _git(checkout, "init", "-q")
    _commit(checkout)
    tracked = _git(checkout, "ls-files", "build/__init__.py")
    assert tracked.stdout.strip() == "build/__init__.py", tracked.stdout
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    foreign_suffixes = {
        ".so",
        ".dll",
        ".pyd",
        ".abi3.so",
        ".pyc",
        ".pyo",
        ".pyw",
        ".cpython-314-x86_64-linux-gnu.so",
        ".cpython-314d-x86_64-linux-gnu.so",
        ".cpython-313-x86_64-linux-gnu.so",
        ".cp311-win_amd64.pyd",
        ".cp314t-win_amd64.pyd",
        "_d.pyd",
        "_d.dll",
        "_d.cp314-win_amd64.pyd",
    }
    for suffix in sorted(set(all_suffixes()) | foreign_suffixes):
        if suffix == ".py":
            continue
        path = checkout / "build" / ("__init__" + suffix)
        path.write_text("", encoding="utf-8")
        try:
            status = _git(checkout, "status", "--porcelain=v1", "--ignored")
            assert f"!! build/{path.name}" in status.stdout, (suffix, status.stdout)
            result = _run(root, "--record", str(report))
            assert result.returncode == 2, (suffix, result.stdout)
            assert (
                "ignored file(s) that would change what the suite collects"
                in result.stdout
            ), suffix
            assert path.name in result.stdout, suffix
            assert _pages(root) == before
        finally:
            path.unlink()


def test_an_untracked_init_above_the_root_is_refused(tmp_path):
    """An untracked package initializer above the root is refused by name."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    imported = tmp_path / "imported"
    (checkout / "build" / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(imported)!r}).write_text('executed')\n",
        encoding="utf-8",
    )
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    status = _git(checkout, "status", "--porcelain=v1")
    assert status.stdout.strip() == "?? build/__init__.py", status.stdout
    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert imported.exists(), loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "build/__init__.py" in result.stdout
    assert "scale node ids" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_untracked_init_at_the_checkout_top_is_refused(tmp_path):
    """A checkout-top package initializer is on the ancestor chain of the root."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _write_fixture_tree(checkout)
    (checkout / "tests" / "__init__.py").write_text("", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    imported = tmp_path / "imported"
    (checkout / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(imported)!r}).write_text('executed')\n",
        encoding="utf-8",
    )
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(checkout)

    status = _git(checkout, "status", "--porcelain=v1")
    assert status.stdout.strip() == "?? __init__.py", status.stdout
    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=checkout,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert imported.exists(), loaded.stdout

    result = _run(checkout, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "__init__.py" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(checkout) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_an_ignored_init_symlink_above_the_root_is_refused(tmp_path):
    """A package-initializer link above the root refuses by its own entry."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / ".gitignore").write_text("build/__init__.py\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    imported = tmp_path / "imported"
    outside = tmp_path / "outside.py"
    outside.write_text(
        "from pathlib import Path\n"
        f"Path({str(imported)!r}).write_text('executed')\n",
        encoding="utf-8",
    )
    os.symlink(outside, checkout / "build" / "__init__.py")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    loaded = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts="],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    assert imported.exists(), loaded.stdout

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored symlink(s) that the record rule refuses" in result.stdout
    assert "refuses: build/__init__.py;" in result.stdout
    assert "ignored file(s)" not in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert _pages(root) == before


def test_an_ignored_init_inside_a_skipped_directory_is_allowed(tmp_path):
    """The skip list still allows an initializer in .venv below the root."""
    root = tmp_path / "checkout"
    root.mkdir()
    _write_fixture_tree(root)
    (root / ".gitignore").write_text(".venv/pkg/__init__.py\n", encoding="utf-8")
    _git(root, "init", "-q")
    _commit(root)
    package = root / ".venv" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("executed = True\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)

    allowed = _run(root, "--record", str(report))

    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


def test_an_ignored_non_config_file_above_the_root_is_allowed(tmp_path):
    """Only config names, conftest.py and __init__.py lose the skip above the root."""
    checkout = tmp_path / "checkout"
    root = checkout / "build" / "pkg"
    root.mkdir(parents=True)
    _write_fixture_tree(root)
    (checkout / ".gitignore").write_text("build/notes.txt\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    (checkout / "build" / "notes.txt").write_text("notes\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)

    allowed = _run(root, "--record", str(report))

    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


def test_an_untracked_config_or_conftest_at_any_level_is_refused(tmp_path):
    """Every collection config name refuses wherever it sits."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)
    nested = root / "packages" / "adapter"
    nested.mkdir(parents=True)
    for name in ("tox.ini", "setup.cfg", "conftest.py"):
        path = nested / name
        path.write_text("", encoding="utf-8")

        result = _run(root, "--record", str(report))

        assert result.returncode == 2, name
        assert f"packages/adapter/{name}" in result.stdout, (name, result.stdout)
        path.unlink()
    assert _pages(root) == before


def test_an_untracked_pytest_toml_is_refused(tmp_path):
    """A pytest.toml sets testpaths, so it changes what the suite walks."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)
    for name in ("pytest.toml", ".pytest.toml", ".pytest.ini"):
        path = root / name
        path.write_text('[pytest]\ntestpaths = ["nowhere"]\n', encoding="utf-8")

        result = _run(root, "--record", str(report))

        assert result.returncode == 2, name
        assert "untracked file(s) that would change what the suite collects" in (
            result.stdout
        ), (name, result.stdout)
        assert name in result.stdout, (name, result.stdout)
        path.unlink()
    assert _pages(root) == before


def test_an_untracked_pyproject_toml_is_refused(tmp_path):
    """A pyproject.toml outside the tracked one still refuses by its name."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    adapter = root / "packages" / "adapter"
    adapter.mkdir(parents=True)
    (adapter / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["nowhere"]\n', encoding="utf-8"
    )
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that would change what the suite collects" in result.stdout
    assert "packages/adapter/pyproject.toml" in result.stdout
    assert _pages(root) == before


def test_an_ignored_collectable_test_is_refused(tmp_path):
    """A test named in .gitignore is not in git status, so it is read by name."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / ".gitignore").write_text("tests/test_hidden.py\n", encoding="utf-8")
    _commit(root, "ignore")
    hidden = root / "tests" / "test_hidden.py"
    hidden.write_text("def test_hidden():\n    assert True\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "tests/test_hidden.py" in result.stdout
    assert "untracked file(s)" not in result.stdout
    assert "commit them or delete them before recording" in result.stdout
    assert _pages(root) == before


def test_an_ignored_directory_holding_a_test_file_is_refused(tmp_path):
    """The ignored listing recurses, because status names only the directory."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / ".gitignore").write_text("scratch/\n", encoding="utf-8")
    _commit(root, "ignore")
    hidden = root / "scratch" / "test_hidden.py"
    hidden.parent.mkdir()
    hidden.write_text("def test_hidden():\n    assert True\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "ignored file(s) that would change what the suite collects" in result.stdout
    assert "scratch/test_hidden.py" in result.stdout
    assert _pages(root) == before


def test_ignored_caches_and_coverage_output_do_not_block_a_record(tmp_path):
    """Caches, coverage output, skipped directories and a link inside one pass."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / ".gitignore").write_text(
        ".pytest_cache/\n__pycache__/\nhtmlcov/\n.coverage\ncoverage.xml\n"
        ".venv/\nbuild/\n*.egg/\n",
        encoding="utf-8",
    )
    _commit(root, "ignore")
    for relative, text in (
        (".pytest_cache/v/cache/nodeids", "[]\n"),
        ("tests/__pycache__/test_scale_memory.cpython-312.pyc", "\0"),
        ("htmlcov/index.html", "<html></html>\n"),
        (".coverage", ""),
        ("coverage.xml", "<coverage/>\n"),
        (
            ".venv/lib/python3.12/site-packages/adapter/tests/test_installed.py",
            "def test_installed():\n    assert True\n",
        ),
        ("build/vendored/test_built.py", "def test_built():\n    assert True\n"),
        ("pkg.egg/tests/test_shipped.py", "def test_shipped():\n    assert True\n"),
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    # An installed adapter can be a checkout of its own, which git reports as
    # one directory entry inside the allowed ``.venv``. The skip rule keeps it
    # allowed, because discovery never enters that name.
    _nested_repository(
        root
        / ".venv"
        / "lib"
        / "python3.12"
        / "site-packages"
        / "adapter"
        / "vendored",
        "tests/test_vendored.py",
    )
    if os.name != "nt":
        # An installed environment also holds symlinks of its own, including a
        # link to a directory of tests. Discovery never enters ``.venv``, so the
        # entry rule allows the link with the directory holding it.
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "test_linked.py").write_text(
            "def test_linked():\n    assert True\n", encoding="utf-8"
        )
        (root / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
        os.symlink(outside, root / ".venv" / "bin" / "linked")
    report = _report(tmp_path, GREEN_REPORT)

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page
    assert "2 collected and 1 selected" in page


def test_a_change_outside_the_root_still_refuses_the_record(tmp_path):
    """The guard reads the whole checkout, not just the directory named by --root."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    root = checkout / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    notes = checkout / "notes.txt"
    notes.write_text("shared notes\n", encoding="utf-8")
    _git(checkout, "init", "-q")
    _commit(checkout)
    notes.write_text("shared notes, edited\n", encoding="utf-8")
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "has changes outside the generated count pages" in result.stdout
    assert "notes.txt" in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_a_count_page_symlink_outside_the_root_is_refused(tmp_path):
    """A tracked page link to a file outside the checkout is refused."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    page = root / "docs" / "qualification.md"
    original = page.read_text(encoding="utf-8")
    outside = tmp_path / "outside-qualification.md"
    outside.write_text(original, encoding="utf-8")
    page.unlink()
    os.symlink(outside, page)
    report = _report(tmp_path, GREEN_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "resolves outside the repository root" in result.stdout
    assert page.is_symlink()
    assert outside.read_text(encoding="utf-8") == original
    assert _pages(root) == before


def test_agents_md_and_a_report_in_the_root_do_not_block_a_record(tmp_path):
    """A root note is not collectable, and the report path is excluded."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / "AGENTS.md").write_text("local agent notes\n", encoding="utf-8")
    # The report sits under tests/, where the untracked rule would otherwise
    # refuse it. The report path exclusion is what lets it through.
    report = _report(root, GREEN_REPORT, "tests/report.xml")

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page
    assert "2 collected and 1 selected" in page
    clean = _run(root, "--check")
    assert clean.returncode == 0, clean.stdout + clean.stderr

    # Track the report without changing it. A tracked report is still a report,
    # so the exclusion covers it while it matches the committed bytes.
    _commit(root, "report")

    recorded = _run(root, "--record", str(report))

    assert recorded.returncode == 0, recorded.stdout + recorded.stderr


def test_a_modified_tracked_report_path_is_refused(tmp_path):
    """A tracked report cannot exempt its own change by being the report path."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, "report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "the report path is a tracked file with uncommitted changes" in result.stdout
    assert "report.xml" in result.stdout
    assert "has changes outside the generated count pages" not in result.stdout
    assert _pages(root) == before


def test_a_skip_worktree_tracked_report_is_refused(tmp_path):
    """A skip-worktree report edit is hidden from git status and still refused."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, "report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    _git(root, "update-index", "--skip-worktree", "report.xml")
    before = _pages(root)

    assert _git(root, "status", "--porcelain=v1").stdout.strip() == ""
    flags = _git(root, "ls-files", "-v", "report.xml")
    assert flags.stdout.startswith("S "), flags.stdout
    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "skip-worktree or assume-unchanged" in result.stdout
    assert "report.xml" in result.stdout
    assert _pages(root) == before


def test_an_assume_unchanged_tracked_file_is_refused(tmp_path):
    """An assume-unchanged test edit is hidden from git status and still refused."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    tracked = root / "tests" / "test_scale_memory.py"
    tracked.write_text(tracked.read_text(encoding="utf-8") + "\n# hidden edit\n", encoding="utf-8")
    _git(root, "update-index", "--assume-unchanged", "tests/test_scale_memory.py")
    before = _pages(root)

    assert _git(root, "status", "--porcelain=v1").stdout.strip() == ""
    flags = _git(root, "ls-files", "-v", "tests/test_scale_memory.py")
    assert flags.stdout.startswith("h "), flags.stdout
    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "skip-worktree or assume-unchanged" in result.stdout
    assert "tests/test_scale_memory.py" in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(
    os.name == "nt", reason="a leading colon is a reserved Windows file name"
)
def test_a_modified_tracked_report_named_with_pathspec_magic_is_refused(tmp_path):
    """A report named ``:report.xml`` is still found by its own literal path."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, ":report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "the report path is a tracked file with uncommitted changes" in result.stdout
    assert ":report.xml" in result.stdout
    assert _pages(root) == before


def test_a_modified_tracked_report_is_refused_under_a_literal_pathspec_environment(
    tmp_path,
):
    """A caller's GIT_LITERAL_PATHSPECS=1 cannot hide a modified tracked report."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, "report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    before = _pages(root)

    result = _run(
        root,
        "--record",
        str(report),
        extra_env={"GIT_LITERAL_PATHSPECS": "1"},
    )

    assert result.returncode == 2
    assert "the report path is a tracked file with uncommitted changes" in result.stdout
    assert "report.xml" in result.stdout
    assert _pages(root) == before


@pytest.mark.skipif(
    os.name == "nt", reason="a leading colon is a reserved Windows file name"
)
def test_a_modified_tracked_report_named_with_pathspec_magic_is_refused_under_a_literal_pathspec_environment(
    tmp_path,
):
    """A literal-pathspec environment cannot hide a report named ``:report.xml``."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, ":report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    before = _pages(root)

    result = _run(
        root,
        "--record",
        str(report),
        extra_env={"GIT_LITERAL_PATHSPECS": "1"},
    )

    assert result.returncode == 2
    assert "the report path is a tracked file with uncommitted changes" in result.stdout
    assert ":report.xml" in result.stdout
    assert _pages(root) == before


def test_an_incompatible_glob_pathspec_setting_refuses_the_record_by_name(tmp_path):
    """An incompatible global pathspec setting is a named refusal, not a record."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(root, GREEN_REPORT, "report.xml")
    _commit(root, "report")
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")
    before = _pages(root)

    result = _run(
        root,
        "--record",
        str(report),
        extra_env={"GIT_LITERAL_PATHSPECS": "1", "GIT_GLOB_PATHSPECS": "1"},
    )

    assert result.returncode == 2
    assert "cannot read git status for report.xml" in result.stdout
    # git's own reason is carried through, whatever wording that version uses.
    assert "pathspec" in result.stdout
    assert "1 passed, 0 skipped" not in result.stdout
    assert "Traceback" not in result.stdout
    assert "Traceback" not in result.stderr
    assert _pages(root) == before


def test_an_edited_count_page_at_a_subdirectory_root_still_records(tmp_path):
    """The pages are excluded by their root-relative path, not the top's name."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    root = checkout / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    _git(checkout, "init", "-q")
    _commit(checkout)
    report = _report(tmp_path, GREEN_REPORT)

    first = _run(root, "--record", str(report))

    assert first.returncode == 0, first.stdout + first.stderr
    page = root / "docs" / "qualification.md"
    assert "1 passed, 0 skipped" in page.read_text(encoding="utf-8")

    # The first record left the count pages edited inside a checkout whose top
    # is one directory above ``--root``. Only an exclusion keyed by the path
    # below the root, resolved against the top, lets the second record pass.
    second = _run(root, "--record", str(report))

    assert second.returncode == 0, second.stdout + second.stderr
    checked = _run(root, "--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
def test_a_symlinked_report_under_tests_is_allowed(tmp_path):
    """A report symlink is excluded by the path it names, not its target."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    target = _report(tmp_path, GREEN_REPORT, "outside.xml")
    link = root / "tests" / "report.xml"
    os.symlink(target, link)
    before = _pages(root)

    result = _run(root, "--record", str(link))

    assert result.returncode == 0, result.stdout + result.stderr
    assert _pages(root) != before
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


def test_a_crlf_report_still_records(tmp_path):
    """The XML parser accepts a report written with CRLF line endings."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT.replace("\n", "\r\n"))

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


@pytest.mark.skipif(os.name == "nt", reason="Windows forbids control characters")
def test_a_path_with_a_newline_is_named_whole(tmp_path):
    """NUL separation keeps a path with a newline in one field."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    odd = root / "tests" / "test_line\nbreak.py"
    odd.write_text("def test_odd():\n    assert True\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "tests/test_line\nbreak.py" in result.stdout
    assert _pages(root) == before


def test_a_clean_submodule_does_not_block_a_record(tmp_path):
    """A clean submodule is not an untracked or dirty entry."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "README.md").write_text("submodule content\n", encoding="utf-8")
    _git(sub, "init", "-q")
    _commit(sub, "sub")
    added = _git(
        root, "-c", "protocol.file.allow=always", "submodule", "add", str(sub), "sub"
    )
    assert added.returncode == 0, added.stdout + added.stderr
    _commit(root, "submodule")
    report = _report(tmp_path, GREEN_REPORT)

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "cannot run the record-time tree guard" not in result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


def test_a_non_git_root_records_with_a_named_note(tmp_path):
    """A root outside Git reports the skipped guard instead of passing silently."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(tmp_path, GREEN_REPORT)

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "note: cannot run the record-time tree guard" in result.stderr
    assert "is not a git checkout or git is unavailable" in result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page


def test_a_green_report_on_a_clean_tree_still_records(tmp_path):
    """A green report from outside the root records on a committed tree."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped and 0 subtests" in page
