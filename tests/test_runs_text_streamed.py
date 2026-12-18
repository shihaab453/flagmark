"""Streamed workspace ``runs`` text output byte parity, ordering and release tests.

The text route renders each run row's lines during its single member pass,
retains only the stable ``(member, run)`` key and rendered lines, and writes the
header and sorted lines after all members finish. Raw subprocess comparisons
check byte identity against the unchanged ``_runs_streamed`` formatting
reference and, when ``RUNEVIDENCE_RUNS_TEXT_DIFF_BASE`` names a base checkout,
against the base CLI.
"""

from __future__ import annotations

import ast
import inspect
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_FILENAME = "rungraph.json"
EOL = os.linesep.encode()
BASE_ENV = "RUNEVIDENCE_RUNS_TEXT_DIFF_BASE"
BASE_COMMIT = "35c64ffd0ebfd3763472978eeb0bb7df1edf18f6"


# --- fixtures --------------------------------------------------------------


def _manifest_bytes(document: dict) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def _write_workspace(root: Path, members: list[tuple[str, str, dict]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for member_id, relative, document in members:
        folder = root / relative
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "runevidence.json").write_bytes(_manifest_bytes(document))
        entries.append({"id": member_id, "path": relative})
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": entries,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_manifest_bytes(payload))


def _rich_manifest() -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": "run-b",
                "name": "Second \"quoted\" N\u00e4me",
                "started_at": "2026-11-17T10:00:00+00:00",
                "params": {
                    "lr": 0.1,
                    "big": 123456789,
                    "small": 1e-07,
                    "unicode": "caf\u00e9",
                    "escaped": "line\n\ttab \"quote\" \\",
                    "long": "p" * 300,
                },
                "conditions": {
                    "evaluation_split": "test",
                    "environment": {
                        "python": "3.12",
                        "blob": "c" * 300,
                    },
                },
                "metadata": {
                    "mlflow": {
                        "run_id": "ml-1",
                        "experiment_id": "e1",
                        "experiment_name": "Caf\u00e9 \u2603 " + "m" * 300,
                        "lifecycle_stage": "FINISHED",
                        "private": "hidden",
                    },
                    "wandb": {"run_id": "wb-1", "summary": "ok", "private": "no"},
                    "sacred": {
                        "status": "COMPLETED",
                        "command": "train",
                        "private": "no",
                    },
                    "note": "private \u2028 note",
                },
            },
            {
                "id": "run-a",
                "name": None,
                "params": {},
                "conditions": {},
                "metadata": {},
            },
        ],
        "artifacts": [
            {
                "id": "data",
                "path": "data.csv",
                "sha256": "0" * 64,
                "size_bytes": 1,
                "run_id": "run-b",
            }
        ],
        "results": [
            {"id": "acc", "run_id": "run-b", "name": "accuracy", "value": 0.25},
            {"id": "loss", "run_id": "run-b", "name": "loss", "value": 0.5},
        ],
    }


def _simple_manifest(run_id: str, *, name: str | None = "N\u00e4me") -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": run_id,
                "name": name,
                "params": {"n": -0.0, "flag": True, "none": None, "s": "a/b"},
                "metadata": {"note": "x"},
            }
        ],
        "results": [
            {"id": "acc", "run_id": run_id, "name": "accuracy", "value": 1.0}
        ],
    }


def _empty_manifest() -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [],
        "results": [],
    }


def _rich_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00002", "member-c", _rich_manifest()),
            ("m00000", "member-a", _empty_manifest()),
            ("m00001", "member-b", _simple_manifest("run-z")),
        ],
    )


def _empty_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00001", "member-b", _empty_manifest()),
            ("m00000", "member-a", _empty_manifest()),
        ],
    )


def _failing_invalid_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00000", "member-a", _simple_manifest("run-a")),
            ("m00001", "member-b", _simple_manifest("run-b")),
            ("m00002", "member-c", _simple_manifest("run-c")),
        ],
    )
    (root / "member-b" / "runevidence.json").write_bytes(b"{not json")


def _failing_overcap_workspace(root: Path) -> None:
    from runevidence.locator_profiles import MAX_FILE_BYTES

    _write_workspace(
        root,
        [
            ("m00000", "member-a", _simple_manifest("run-a")),
            ("m00001", "member-b", _simple_manifest("run-b")),
            ("m00002", "member-c", _simple_manifest("run-c")),
        ],
    )
    with (root / "member-b" / "runevidence.json").open("wb") as handle:
        handle.truncate(MAX_FILE_BYTES + 1)


def _missing_member_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00000", "member-a", _simple_manifest("run-a")),
            ("m00001", "member-b", _simple_manifest("run-b")),
            ("m00002", "member-c", _simple_manifest("run-c")),
        ],
    )
    (root / "member-b" / "runevidence.json").unlink()


def _sort_workspace(root: Path) -> None:
    zeta = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {"id": "b", "name": "Z-b"},
            {"id": "a", "name": "Z-a"},
        ],
        "results": [],
    }
    alpha = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {"id": "dup", "name": "A-first"},
            {"id": "dup", "name": "A-second"},
            {"id": "a", "name": "A-a"},
        ],
        "results": [],
    }
    _write_workspace(
        root,
        [("zeta", "member-z", zeta), ("alpha", "member-a", alpha)],
    )


def _trace_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("zeta", "member-z", _simple_manifest("run-z")),
            ("alpha", "member-a", _simple_manifest("run-a")),
            ("mu", "member-m", _simple_manifest("run-m")),
        ],
    )


# --- raw subprocess helpers ------------------------------------------------


def _environment(source_root: Path = ROOT) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
        str(source_root / "tests"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    # Deterministic UTF-8 child text stdout for decode; CRLF translation is
    # still tested via the reconfigure/CRLF tests. Head, reference, and base
    # children all inherit this same environment.
    environment["PYTHONIOENCODING"] = "utf-8"
    return environment


def _workspace_command(
    root: Path,
    *,
    member: str | None = None,
    metadata: bool = False,
    summaries: bool = False,
) -> list[str]:
    args = [sys.executable, "-m", "runevidence.rungraph_cli", "runs", str(root)]
    if member is not None:
        args += ["--member", member]
    if metadata:
        args += ["--metadata"]
    if summaries:
        args += ["--summaries"]
    return args


def _flagmark_workspace_command(
    root: Path,
    *,
    member: str | None = None,
    metadata: bool = False,
    summaries: bool = False,
) -> list[str]:
    args = [
        sys.executable,
        "-m",
        "runevidence.flagmark_cli",
        "workspace",
        "runs",
        str(root),
    ]
    if member is not None:
        args += ["--member", member]
    if metadata:
        args += ["--metadata"]
    if summaries:
        args += ["--summaries"]
    return args


def _run_raw(arguments: list[str], *, source_root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        arguments,
        cwd=str(ROOT),
        env=_environment(source_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


_REFERENCE = r"""
import json
import sys
from pathlib import Path

from runevidence.rungraph_cli import _error, _report_text
from runevidence.workspace import WorkspaceError, load_workspace
from runevidence.workspace_consumers import _runs_streamed

root = Path(sys.argv[1])
member = sys.argv[2] or None
metadata = sys.argv[3] == "1"
summaries = sys.argv[4] == "1"
try:
    loaded = load_workspace(root)
except WorkspaceError as exc:
    raise SystemExit(_error("runs", "workspace", str(exc)))
if member is not None and member not in loaded.members:
    _runs_streamed(
        root,
        loaded.members,
        member,
        include_metadata=metadata,
        include_summaries=summaries,
    )
    raise SystemExit(_error("runs", "member", f"unknown member {member!r}"))
data = _runs_streamed(
    root,
    loaded.members,
    member,
    include_metadata=metadata,
    include_summaries=summaries,
)
print(f"Runs ({len(data['runs'])}):")
for row in data["runs"]:
    name = f" ({row['name']})" if row["name"] else ""
    print(
        f"  {row['member']} / {row['run']}{name}: "
        f"{row['counts']['artifacts']} artifacts, {row['counts']['results']} results"
    )
    if row["params"]:
        print(f"    params: {_report_text(row['params'], 240)}")
    if row["conditions"] is not None:
        print(f"    conditions: {_report_text(row['conditions'], 240)}")
    if row["started_at"]:
        print(f"    started: {_report_text(row['started_at'], 80)}")
    if metadata:
        print(f"    metadata: {_report_text(row['metadata'], 240)}")
    if summaries and row.get("summaries"):
        print(f"    summaries: {_report_text(row['summaries'], 240)}")
raise SystemExit(0)
"""


def _reference(
    root: Path, member: str | None, metadata: bool, summaries: bool
) -> subprocess.CompletedProcess:
    return _run_raw(
        [
            sys.executable,
            "-c",
            _REFERENCE,
            str(root),
            member or "",
            "1" if metadata else "0",
            "1" if summaries else "0",
        ]
    )


RAW_CASES = [
    (_rich_workspace, "default", None, False, False),
    (_rich_workspace, "metadata", None, True, False),
    (_rich_workspace, "summaries", None, False, True),
    (_rich_workspace, "metadata-and-summaries", None, True, True),
    (_rich_workspace, "known-member", "m00001", True, True),
    (_rich_workspace, "known-rich-member", "m00002", True, True),
    (_rich_workspace, "unknown", "nope", False, False),
    (_rich_workspace, "unknown-flags", "nope", True, True),
    (_empty_workspace, "empty", None, False, False),
    (_empty_workspace, "empty-member", "m00001", False, False),
    (_failing_invalid_workspace, "invalid", None, False, False),
    (_failing_invalid_workspace, "invalid-both", None, True, True),
    (_failing_overcap_workspace, "overcap", None, False, False),
    (_failing_overcap_workspace, "overcap-flags", None, True, True),
    (_missing_member_workspace, "missing", None, False, False),
    (_sort_workspace, "duplicate-sort", None, False, False),
]


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    RAW_CASES,
    ids=[item[1] for item in RAW_CASES],
)
def test_workspace_runs_text_raw_bytes_match_streamed_reference(
    tmp_path: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(
        _workspace_command(
            root, member=member, metadata=metadata, summaries=summaries
        )
    )
    reference = _reference(root, member, metadata, summaries)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    [
        (_rich_workspace, "default", None, False, False),
        (_rich_workspace, "both", None, True, True),
        (_rich_workspace, "known-member", "m00001", True, True),
        (_rich_workspace, "unknown", "nope", False, False),
        (_failing_invalid_workspace, "invalid", None, False, False),
    ],
    ids=lambda item: item if isinstance(item, str) else "",
)
def test_flagmark_workspace_runs_text_raw_bytes_match_reference(
    tmp_path: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(
        _flagmark_workspace_command(
            root, member=member, metadata=metadata, summaries=summaries
        )
    )
    reference = _reference(root, member, metadata, summaries)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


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


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    RAW_CASES,
    ids=[item[1] for item in RAW_CASES],
)
def test_workspace_runs_text_raw_bytes_match_base_35c64ffd(
    tmp_path: Path,
    base_root: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    root = tmp_path / "fixture"
    builder(root)
    arguments = _workspace_command(
        root, member=member, metadata=metadata, summaries=summaries
    )
    head = _run_raw(arguments)
    base = _run_raw(arguments, source_root=base_root)
    assert head.returncode == base.returncode, (name, head.stderr, base.stderr)
    assert head.stdout == base.stdout, (name, head.stdout, base.stdout)
    assert head.stderr == base.stderr == b"", (name, head.stderr, base.stderr)


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    [
        (_rich_workspace, "default", None, False, False),
        (_rich_workspace, "both", None, True, True),
        (_rich_workspace, "unknown", "nope", False, False),
    ],
    ids=lambda item: item if isinstance(item, str) else "",
)
def test_flagmark_workspace_runs_text_raw_bytes_match_base_35c64ffd(
    tmp_path: Path,
    base_root: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    root = tmp_path / "fixture"
    builder(root)
    arguments = _flagmark_workspace_command(
        root, member=member, metadata=metadata, summaries=summaries
    )
    head = _run_raw(arguments)
    base = _run_raw(arguments, source_root=base_root)
    assert head.returncode == base.returncode, (name, head.stderr, base.stderr)
    assert head.stdout == base.stdout, (name, head.stdout, base.stdout)
    assert head.stderr == base.stderr == b"", (name, head.stderr, base.stderr)


# --- read and parse traces -------------------------------------------------


_COUNT_CHILD = r"""
import json
import os
import sys
from pathlib import Path

import runevidence.manifest as manifest_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module

trace = []
real_read = workspace_module.read_member_manifest
real_parse = manifest_module.parse_manifest_source


def read_member_manifest(root, item):
    trace.append(["read", item.member.id])
    return real_read(root, item)


def parse_manifest_source(path, source):
    trace.append(["parse", Path(path).parent.name])
    return real_parse(path, source)


workspace_module.read_member_manifest = read_member_manifest
manifest_module.parse_manifest_source = parse_manifest_source
code = cli_module.main(sys.argv[1:])
Path(os.environ["RUNEVIDENCE_RUNS_TEXT_COUNT_FILE"]).write_text(
    json.dumps({"code": code, "trace": trace}), encoding="utf-8"
)
raise SystemExit(code)
"""


def _count_trace(
    arguments: list[str], count_path: Path
) -> tuple[int, list, bytes, bytes]:
    environment = _environment()
    environment["RUNEVIDENCE_RUNS_TEXT_COUNT_FILE"] = str(count_path)
    completed = subprocess.run(
        [sys.executable, "-c", _COUNT_CHILD, *arguments],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    counts = json.loads(count_path.read_text(encoding="utf-8"))
    return completed.returncode, counts["trace"], completed.stdout, completed.stderr


def test_declaration_order_traces_and_global_sort(tmp_path: Path):
    root = tmp_path / "fixture"
    _trace_workspace(root)
    declaration_trace = [
        ["read", "zeta"],
        ["parse", "member-z"],
        ["read", "alpha"],
        ["parse", "member-a"],
        ["read", "mu"],
        ["parse", "member-m"],
    ]
    for arguments, expected_members in (
        (["runs", str(root)], ["alpha", "mu", "zeta"]),
        (["runs", str(root), "--member", "mu", "--metadata"], ["mu"]),
    ):
        code, trace, stdout, stderr = _count_trace(
            arguments, tmp_path / f"counts-{len(arguments)}.json"
        )
        assert code == 0, stderr
        assert trace == declaration_trace
        assert stderr == b""
        text = stdout.decode("utf-8")
        lines = text.splitlines()
        assert lines[0] == f"Runs ({len(expected_members)}):"
        row_lines = [
            line.strip().split(" / ")[0]
            for line in lines[1:]
            if line.startswith("  ") and not line.startswith("    ")
        ]
        assert row_lines == expected_members
        assert stdout.endswith(EOL)


def test_known_filter_reads_all_members_and_unknown_drains_before_error(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _trace_workspace(root)
    declaration_trace = [
        ["read", "zeta"],
        ["parse", "member-z"],
        ["read", "alpha"],
        ["parse", "member-a"],
        ["read", "mu"],
        ["parse", "member-m"],
    ]
    code, trace, stdout, stderr = _count_trace(
        ["runs", str(root), "--member", "nope"], tmp_path / "counts-unknown.json"
    )
    assert code == 2
    assert trace == declaration_trace
    assert stderr == b""
    assert not stdout.startswith(b"Runs (")
    payload = json.loads(stdout)
    assert payload["format"] == "rungraph-error"
    assert payload["command"] == "runs"
    assert payload["error"]["code"] == "member"
    assert payload["error"]["message"] == "unknown member 'nope'"
    assert payload["exit_code"] == 2

    code, trace, stdout, stderr = _count_trace(
        ["runs", str(root), "--member", "nope", "--metadata"],
        tmp_path / "counts-unknown-flags.json",
    )
    assert code == 2
    assert trace == declaration_trace
    assert not stdout.startswith(b"Runs (")


def test_failing_members_keep_failure_specific_counts_in_text(tmp_path: Path):
    for kind in ("invalid", "over-cap", "missing"):
        root = tmp_path / kind
        if kind == "invalid":
            _failing_invalid_workspace(root)
        elif kind == "over-cap":
            _failing_overcap_workspace(root)
        else:
            _missing_member_workspace(root)
        code, trace, stdout, stderr = _count_trace(
            ["runs", str(root)], tmp_path / f"counts-{kind}.json"
        )
        reads = [entry for entry in trace if entry[0] == "read"]
        parses = [entry for entry in trace if entry[0] == "parse"]
        if kind == "missing":
            assert code == 2
            assert reads == []
            assert parses == []
            payload = json.loads(stdout)
            assert payload["format"] == "rungraph-error"
            assert payload["error"]["code"] == "workspace"
            continue
        assert code == 0, stderr
        assert len(reads) == 3
        assert len(parses) == (3 if kind == "invalid" else 2)
        lines = stdout.decode("utf-8").splitlines()
        assert lines[0] == "Runs (2):"
        row_lines = [
            line.split(" / ")[1].split(":")[0].split(" (")[0]
            for line in lines
            if line.startswith("  ") and not line.startswith("    ")
        ]
        assert row_lines == ["run-a", "run-c"]

    root = tmp_path / "invalid-known"
    _failing_invalid_workspace(root)
    code, trace, stdout, stderr = _count_trace(
        ["runs", str(root), "--member", "m00001", "--metadata"],
        tmp_path / "counts-invalid-known.json",
    )
    assert code == 0
    assert len([entry for entry in trace if entry[0] == "read"]) == 3
    assert len([entry for entry in trace if entry[0] == "parse"]) == 3
    assert stdout == b"Runs (0):" + EOL


def test_duplicate_run_keys_keep_stream_order(tmp_path: Path):
    root = tmp_path / "fixture"
    _sort_workspace(root)
    completed = _run_raw(_workspace_command(root))
    reference = _reference(root, None, False, False)
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == reference.stdout
    lines = completed.stdout.decode("utf-8").splitlines()
    assert lines == [
        "Runs (5):",
        "  alpha / a (A-a): 0 artifacts, 0 results",
        "  alpha / dup (A-first): 0 artifacts, 0 results",
        "  alpha / dup (A-second): 0 artifacts, 0 results",
        "  zeta / a (Z-a): 0 artifacts, 0 results",
        "  zeta / b (Z-b): 0 artifacts, 0 results",
    ]


# --- output formatting, metadata and timing --------------------------------


def test_text_metadata_summaries_and_truthiness_lines(tmp_path: Path):
    root = tmp_path / "fixture"
    _rich_workspace(root)
    plain = _run_raw(_workspace_command(root))
    metadata = _run_raw(_workspace_command(root, metadata=True))
    summaries = _run_raw(_workspace_command(root, summaries=True))
    both = _run_raw(
        _workspace_command(root, metadata=True, summaries=True)
    )
    for completed in (plain, metadata, summaries, both):
        assert completed.returncode == 0, completed.stderr
        assert completed.stderr == b""
    plain_lines = plain.stdout.decode("utf-8").splitlines()
    metadata_lines = metadata.stdout.decode("utf-8").splitlines()
    summaries_lines = summaries.stdout.decode("utf-8").splitlines()
    both_lines = both.stdout.decode("utf-8").splitlines()
    assert plain_lines[0] == "Runs (3):"
    assert "    metadata: " not in plain.stdout.decode("utf-8")
    assert "    summaries: " not in plain.stdout.decode("utf-8")
    assert "    metadata: " in metadata.stdout.decode("utf-8")
    assert "    summaries: " not in metadata.stdout.decode("utf-8")
    assert "    summaries: " in summaries.stdout.decode("utf-8")
    assert "    metadata: " not in summaries.stdout.decode("utf-8")

    # Exact per-row line order and key order for the rich member's second run.
    index = both_lines.index(
        next(line for line in both_lines if line.startswith("  m00002 / run-b ("))
    )
    block = both_lines[index : index + 6]
    assert block[0] == '  m00002 / run-b (Second "quoted" N\u00e4me): 1 artifacts, 2 results'
    assert block[1].startswith("    params: {")
    assert block[1].endswith("...")
    assert block[1].count('\\"') >= 2
    assert "\\n" in block[1] and "\\t" in block[1] and "\\\\" in block[1]
    assert "caf\\u00e9" in block[1]
    assert block[2].startswith("    conditions: {") and block[2].endswith("...")
    assert block[3] == "    started: 2026-11-17T10:00:00+00:00"
    assert block[4].startswith("    metadata: {") and block[4].endswith("...")
    assert block[5].startswith("    summaries: {") and block[5].endswith("...")
    assert "Caf\\u00e9 \\u2603" in block[5]
    assert "private" not in "".join(both_lines)

    run_a_index = both_lines.index("  m00002 / run-a: 0 artifacts, 0 results")
    assert both_lines[run_a_index + 1] == "    conditions: {}"
    assert both_lines[run_a_index + 2] == "    metadata: {}"
    # Empty params, absent started_at, absent summaries, and empty metadata
    # in the other member are handled by their delivered truthiness rules.
    assert "    params: {}" not in "\n".join(both_lines)
    assert "    started: " not in "\n".join(
        line for line in both_lines if line.startswith("  m00000")
    )


def test_run_text_lines_limits_and_report_text_reuse():
    from runevidence import rungraph_cli
    from runevidence.workspace_consumers import _report_text, _run_text_lines

    assert rungraph_cli._report_text is _report_text
    row = {
        "member": "m",
        "run": "r",
        "name": "",
        "started_at": "s" * 200,
        "params": {"p": "q" * 300},
        "conditions": {"c": "d" * 300},
        "counts": {"artifacts": 1, "results": 2},
        "metadata": {"m": "n" * 300},
        "summaries": {"mlflow": {"experiment_name": "e" * 300}},
    }
    lines = _run_text_lines(
        row, include_metadata=True, include_summaries=True
    )
    assert lines[0] == "  m / r: 1 artifacts, 2 results"
    assert lines[1].startswith("    params: ") and lines[1].endswith("...")
    assert lines[2].startswith("    conditions: ") and lines[2].endswith("...")
    assert lines[3] == "    started: " + "s" * 80 + "..."
    assert lines[4].startswith("    metadata: ") and lines[4].endswith("...")
    assert lines[5].startswith("    summaries: ") and lines[5].endswith("...")

    minimal = {
        "member": "m",
        "run": "r",
        "name": "N",
        "started_at": None,
        "params": {},
        "conditions": None,
        "counts": {"artifacts": 0, "results": 0},
        "metadata": {},
    }
    assert _run_text_lines(minimal) == ["  m / r (N): 0 artifacts, 0 results"]
    assert _run_text_lines(minimal, include_metadata=True) == [
        "  m / r (N): 0 artifacts, 0 results",
        "    metadata: {}",
    ]
    with_conditions = dict(minimal, conditions={})
    assert _run_text_lines(with_conditions) == [
        "  m / r (N): 0 artifacts, 0 results",
        "    conditions: {}",
    ]
    with_summaries = dict(minimal, summaries={"mlflow": {"run_id": "x"}})
    assert _run_text_lines(with_summaries, include_summaries=True) == [
        "  m / r (N): 0 artifacts, 0 results",
        "    summaries: {\"mlflow\": {\"run_id\": \"x\"}}",
    ]


def test_run_text_lines_golden_params_and_started_lines():
    from runevidence.workspace_consumers import _run_text_lines

    row = {
        "member": "m",
        "run": "r",
        "name": "",
        "started_at": "2026-11-17T10:00:00+00:00 " + "y" * 100,
        "params": {
            "lr": 0.1,
            "note": "<b>caf\u00e9</b>\n\t\"q\"\\",
            "pad": "x" * 300,
        },
        "conditions": None,
        "counts": {"artifacts": 1, "results": 2},
        "metadata": {},
    }
    assert _run_text_lines(row) == [
        "  m / r: 1 artifacts, 2 results",
        r'    params: {"lr": 0.1, "note": "<b>caf\u00e9</b>\n\t\"q\"\\", "pad": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx...',
        r'    started: 2026-11-17T10:00:00+00:00 yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy...',
    ]


def test_no_output_before_all_members_render_and_exception_before_output(
    tmp_path: Path, monkeypatch
):
    import runevidence.manifest as manifest_module
    import runevidence.rungraph_cli as cli_module
    import runevidence.workspace_consumers as consumers

    root = tmp_path / "fixture"
    _rich_workspace(root)
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    real_parse = manifest_module.parse_manifest_source
    real_report_text = consumers._report_text
    real_inventory = None
    from runevidence import run_inventory

    real_inventory = run_inventory.inventory_rows
    seen_writes = []

    def checked_parse(path, source):
        seen_writes.append(stream.getvalue())
        return real_parse(path, source)

    def checked_report_text(value, limit=200):
        seen_writes.append(stream.getvalue())
        return real_report_text(value, limit)

    def checked_inventory(*args, **kwargs):
        seen_writes.append(stream.getvalue())
        return real_inventory(*args, **kwargs)

    monkeypatch.setattr(manifest_module, "parse_manifest_source", checked_parse)
    monkeypatch.setattr(consumers, "_report_text", checked_report_text)
    monkeypatch.setattr(run_inventory, "inventory_rows", checked_inventory)
    assert (
        cli_module.main(["runs", str(root), "--metadata", "--summaries"]) == 0
    )
    assert seen_writes
    assert all(value == "" for value in seen_writes)
    assert stream.getvalue().startswith("Runs (3):")

    stream2 = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream2)
    calls = {"count": 0}

    def raising_report_text(value, limit=200):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("injected report text failure")
        return real_report_text(value, limit)

    monkeypatch.setattr(consumers, "_report_text", raising_report_text)
    with pytest.raises(RuntimeError, match="injected report text failure"):
        cli_module.main(["runs", str(root), "--metadata", "--summaries"])
    assert calls["count"] == 2
    assert stream2.getvalue() == ""


def test_report_text_exception_in_subprocess_leaves_empty_stdout(tmp_path: Path):
    root = tmp_path / "fixture"
    _rich_workspace(root)
    script = r"""
import os
import sys
import runevidence.rungraph_cli as cli_module
import runevidence.workspace_consumers as consumers
real = consumers._report_text
state = {"calls": 0}
def wrapped(value, limit=200):
    state["calls"] += 1
    if state["calls"] == 2:
        raise RuntimeError("injected report text failure")
    return real(value, limit)
consumers._report_text = wrapped
raise SystemExit(cli_module.main(sys.argv[1:]))
"""
    completed = _run_raw(
        [sys.executable, "-c", script, "runs", str(root), "--metadata", "--summaries"]
    )
    assert completed.returncode == 1
    assert completed.stdout == b""
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"injected report text failure" in completed.stderr
    assert b"Runs (" not in completed.stdout
    assert b"rungraph-error" not in completed.stderr


def test_text_stdout_is_looked_up_at_call_time(tmp_path: Path, monkeypatch):
    import runevidence.rungraph_cli as cli_module
    from runevidence.workspace import _load_workspace_core
    from runevidence.workspace_consumers import _runs_text_stream

    root = tmp_path / "fixture"
    _rich_workspace(root)
    first = io.StringIO()
    second = io.StringIO()
    monkeypatch.setattr(sys, "stdout", first)
    assert cli_module.main(["runs", str(root), "--metadata"]) == 0
    monkeypatch.setattr(sys, "stdout", second)
    assert cli_module.main(["runs", str(root), "--metadata"]) == 0
    assert first.getvalue().startswith("Runs (3):")
    assert second.getvalue() == first.getvalue()

    explicit = io.StringIO()
    selected = io.StringIO()
    monkeypatch.setattr(sys, "stdout", selected)
    _, _, _, members = _load_workspace_core(root)
    assert _runs_text_stream(root, members, include_metadata=True, out=explicit) == 0
    assert explicit.getvalue() == first.getvalue()
    assert selected.getvalue() == ""


# --- Windows CRLF simulation ----------------------------------------------


_CRLF_WRAPPER = r"""
import runpy
import sys

sys.stdout.reconfigure(newline="\r\n")
module = sys.argv[1]
sys.argv = [module, *sys.argv[2:]]
runpy.run_module(module, run_name="__main__", alter_sys=False)
"""

_CRLF_REFERENCE = "import sys\nsys.stdout.reconfigure(newline='\\r\\n')\n" + _REFERENCE


def test_raw_bytes_match_under_simulated_crlf_stdout(tmp_path: Path):
    root = tmp_path / "fixture"
    _rich_workspace(root)
    cases = [
        ("default", None, False, False),
        ("both", None, True, True),
        ("unknown", "nope", False, False),
    ]
    for name, member, metadata, summaries in cases:
        normal_command = _workspace_command(
            root, member=member, metadata=metadata, summaries=summaries
        )
        normal = _run_raw(normal_command)
        crlf = _run_raw(
            [
                sys.executable,
                "-c",
                _CRLF_WRAPPER,
                "runevidence.rungraph_cli",
                *normal_command[3:],
            ]
        )
        crlf_reference = _run_raw(
            [
                sys.executable,
                "-c",
                _CRLF_REFERENCE,
                str(root),
                member or "",
                "1" if metadata else "0",
                "1" if summaries else "0",
            ]
        )
        assert crlf.returncode == normal.returncode, (name, crlf.stderr)
        assert crlf.stdout == normal.stdout.replace(EOL, b"\r\n"), name
        assert crlf.stdout == crlf_reference.stdout, (
            name,
            crlf.stdout,
            crlf_reference.stdout,
        )
        assert crlf.stderr == b"", (name, crlf.stderr)
        assert b"\r\n" in crlf.stdout, name


# --- structural pins -------------------------------------------------------


def _calls(node: ast.AST, name: str) -> list[ast.Call]:
    found = []
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            function = item.func
            if isinstance(function, ast.Name) and function.id == name:
                found.append(item)
            elif isinstance(function, ast.Attribute) and function.attr == name:
                found.append(item)
    return found


def _function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(name)


def _mentions_manifest_directly(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "manifest"
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_mentions_manifest_directly(item) for item in node.elts)
    if isinstance(node, ast.Dict):
        return any(_mentions_manifest_directly(value) for value in node.values)
    return False


def test_runs_text_stream_structure_stable_sort_and_no_payload_retention():
    source = Path(
        sys.modules["runevidence.workspace_consumers"].__file__
    ).read_text(encoding="utf-8")
    function = _function(source, "_runs_text_stream")
    storing = {"append", "extend", "insert", "add", "update", "setdefault"}
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else getattr(node.func, "attr", "")
            )
            if name in storing:
                for argument in node.args:
                    assert not _mentions_manifest_directly(argument), ast.dump(node)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            assert not _mentions_manifest_directly(node.value), ast.dump(node)
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            assert not _mentions_manifest_directly(node.value), ast.dump(node)
    assert len(_calls(function, "_streamed_manifests")) == 1
    assert len(_calls(function, "inventory_rows")) == 1
    assert len(_calls(function, "_run_text_lines")) == 1
    assert not _calls(function, "sorted")
    assert not _calls(function, "_runs_streamed")
    assert not _calls(function, "runs_data")
    assert not _calls(function, "_runs_envelope")
    assert not _calls(function, "dumps")
    assert not _calls(function, "print")
    streams = [
        loop
        for loop in ast.walk(function)
        if isinstance(loop, ast.For)
        and isinstance(loop.iter, ast.Call)
        and isinstance(loop.iter.func, ast.Name)
        and loop.iter.func.id == "_streamed_manifests"
    ]
    assert len(streams) == 1
    deletes = {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Delete)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    assert {"manifest", "item", "row", "rows"} <= deletes, deletes

    appends = _calls(function, "append")
    assert len(appends) == 1
    argument = appends[0].args[0]
    assert isinstance(argument, ast.Tuple) and len(argument.elts) == 2
    key, lines = argument.elts
    assert isinstance(key, ast.Tuple) and len(key.elts) == 2
    for part in key.elts:
        assert (
            isinstance(part, ast.Subscript)
            and isinstance(part.value, ast.Name)
            and part.value.id == "row"
        )
    assert isinstance(lines, ast.Name) and lines.id == "lines"

    sorts = _calls(function, "sort")
    assert len(sorts) == 1
    key_keyword = [kw for kw in sorts[0].keywords if kw.arg == "key"]
    assert len(key_keyword) == 1
    assert isinstance(key_keyword[0].value, ast.Lambda)
    body = key_keyword[0].value.body
    assert isinstance(body, ast.Subscript)
    assert isinstance(body.slice, ast.Constant) and body.slice.value == 0
    assert "sys.stdout if out is None else out" in ast.get_source_segment(
        source, function
    )


def test_run_text_lines_reuses_report_text_with_delivered_limits():
    from runevidence import rungraph_cli, workspace_consumers

    source = Path(workspace_consumers.__file__).read_text(encoding="utf-8")
    lines = _function(source, "_run_text_lines")
    calls = _calls(lines, "_report_text")
    assert len(calls) == 5
    assert [call.args[1].value for call in calls] == [240, 240, 80, 240, 240]
    assert not _calls(lines, "dumps")
    cli_source = Path(rungraph_cli.__file__).read_text(encoding="utf-8")
    assert "def _report_text" not in cli_source
    assert rungraph_cli._report_text is workspace_consumers._report_text


def test_cmd_runs_calls_private_streams_and_keeps_branches():
    import runevidence.rungraph_cli as cli_module

    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    function = _function(source, "cmd_runs")
    assert len(_calls(function, "_load_workspace_core")) == 1
    assert len(_calls(function, "_runs_streamed")) == 2
    assert len(_calls(function, "_runs_json_stream")) == 1
    assert len(_calls(function, "_runs_text_stream")) == 1
    assert not _calls(function, "_run_text_lines")
    assert not _calls(function, "_report_text")
    assert not _calls(function, "print")
    assert not _calls(function, "_print_json")
    assert not _calls(function, "load_workspace")
    assert not _calls(function, "read_member_manifest")
    assert not _calls(function, "parse_manifest_source")
    assert not _calls(function, "_streamed_manifests")


def test_public_runs_api_signatures_unchanged():
    from runevidence import run_inventory, rungraph_cli, workspace_consumers

    assert list(inspect.signature(workspace_consumers._runs_streamed).parameters) == [
        "root",
        "members",
        "member",
        "include_metadata",
        "include_summaries",
    ]
    assert list(inspect.signature(workspace_consumers._runs_envelope).parameters) == [
        "rows",
        "member",
        "include_metadata",
        "include_summaries",
    ]
    assert list(inspect.signature(workspace_consumers.runs_data).parameters) == [
        "loaded",
        "member",
        "include_metadata",
        "include_summaries",
    ]
    assert list(inspect.signature(workspace_consumers._runs_json_rows).parameters) == [
        "root",
        "members",
        "member",
        "include_metadata",
        "include_summaries",
    ]
    assert list(inspect.signature(workspace_consumers._runs_json_stream).parameters) == [
        "root",
        "members",
        "member",
        "include_metadata",
        "include_summaries",
        "out",
    ]
    assert list(inspect.signature(run_inventory.inventory_rows).parameters) == [
        "manifest",
        "member",
        "include_metadata",
        "include_summaries",
    ]
    assert callable(rungraph_cli.cmd_runs)
