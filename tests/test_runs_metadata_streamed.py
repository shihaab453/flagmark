"""Streamed ``runs --json`` byte parity, ordering, release and failure tests.

The workspace route emits one member at a time in sorted member-ID order and
the single-manifest route emits one row at a time. Raw subprocess comparisons
against the whole-document reference encoder run through each platform's text
stdout layer, so the Windows CI job exercises CRLF output too.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_FILENAME = "rungraph.json"
CAPPED_STDOUT_LIMIT = 16_384
SMALL_CAPPED_STDOUT_LIMIT = 600
EOL = os.linesep.encode()


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(ROOT / "src"),
        str(ROOT / "packages" / "runevidence-tensorboard" / "src"),
        str(ROOT / "tests"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


def _manifest_bytes(document: dict) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def _write_member(folder: Path, document: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "runevidence.json").write_bytes(_manifest_bytes(document))


def _write_workspace(root: Path, members: list[tuple[str, str, dict]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for member_id, relative, document in members:
        _write_member(root / relative, document)
        entries.append({"id": member_id, "path": relative})
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": entries,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_manifest_bytes(payload))


def _run_manifest(*, empty: bool = False) -> dict:
    if empty:
        return {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "results": [],
        }
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": "run-b",
                "name": "Second \"quoted\"\nline",
                "started_at": "2026-11-17T10:00:00+00:00",
                "params": {
                    "lr": 0.1,
                    "big": 123456789,
                    "small": 1e-07,
                    "unicode": "caf\u00e9",
                    "escaped": "line\n\ttab \"quote\" \\",
                },
                "conditions": {"evaluation_split": "test"},
                "metadata": {
                    "mlflow": {
                        "run_id": "ml-1",
                        "experiment_id": "e1",
                        "experiment_name": "Caf\u00e9 \u2603",
                        "private": "hidden",
                    },
                    "wandb": {"run_id": "wb-1", "summary": "ok"},
                    "sacred": {"status": "COMPLETED", "command": "train"},
                    "note": "private \u2028 note",
                },
            },
            {"id": "run-a", "name": None, "params": {}, "metadata": {}},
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
            {"id": "loss", "run_id": "run-b", "name": "loss", "value": 0.25},
            {
                "id": "loss2",
                "run_id": "run-b",
                "name": "loss",
                "value": 0.5,
            },
        ],
    }


def _rich_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00002", "member-c", _run_manifest()),
            ("m00000", "member-a", _run_manifest()),
            ("m00001", "member-b", _simple_manifest("run-z")),
        ],
    )


def _simple_manifest(run_id: str, *, payload: int = 0) -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": run_id,
                "name": "N\u00e4me",
                "params": {"n": -0.0, "flag": True, "none": None, "s": "a/b"},
                "metadata": {"note": "x" * payload} if payload else {},
            }
        ],
        "results": [
            {"id": "acc", "run_id": run_id, "name": "accuracy", "value": 1.0}
        ],
    }


def _empty_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00001", "member-b", _run_manifest(empty=True)),
            ("m00000", "member-a", _run_manifest(empty=True)),
        ],
    )


def _failing_workspace(root: Path) -> None:
    _write_workspace(
        root,
        [
            ("m00000", "member-a", _simple_manifest("run-a")),
            ("m00001", "member-b", _simple_manifest("run-b")),
            ("m00002", "member-c", _simple_manifest("run-c")),
        ],
    )
    (root / "member-b" / "runevidence.json").write_bytes(b"{not json")


def _legacy_single(root: Path) -> None:
    _write_single(root, _legacy_manifest())


def _legacy_empty_single(root: Path) -> None:
    _write_single(root, _legacy_manifest(empty=True))


def _legacy_manifest(*, empty: bool = False) -> dict:
    if empty:
        return {
            "schema_version": "0.1",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "results": [],
        }
    return {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": "r1",
                "name": "Baseline \u2603",
                "started_at": "2026-11-17T10:00:00+00:00",
                "params": {"lr": 0.1, "s": "tab\tnewline\nslash\\"},
                "metadata": {
                    "mlflow": {
                        "run_id": "ml-legacy",
                        "experiment_name": "Caf\u00e9",
                        "private": "no",
                    },
                    "note": "legacy",
                },
            },
            {"id": "r2", "params": {"lr": 0.01}},
        ],
        "artifacts": [
            {
                "id": "data",
                "path": "data.csv",
                "sha256": "0" * 64,
                "size_bytes": 1,
                "run_id": "r1",
            }
        ],
        "results": [
            {"id": "acc", "run_id": "r1", "name": "accuracy", "value": 0.9}
        ],
    }


def _write_single(root: Path, document: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / "runevidence.json"
    manifest.write_bytes(_manifest_bytes(document))
    (root / "data.csv").write_bytes(b"x")
    return manifest


def _workspace_command(
    root: Path,
    *,
    member: str | None = None,
    metadata: bool = False,
    summaries: bool = False,
    json_output: bool = True,
) -> list[str]:
    args = [sys.executable, "-m", "runevidence.rungraph_cli", "runs", str(root)]
    if member is not None:
        args += ["--member", member]
    if metadata:
        args += ["--metadata"]
    if summaries:
        args += ["--summaries"]
    if json_output:
        args += ["--json"]
    return args


def _single_command(
    root: Path,
    *,
    metadata: bool = False,
    summaries: bool = False,
    json_output: bool = True,
) -> list[str]:
    args = [sys.executable, "-m", "runevidence.cli", "runs", str(root)]
    if metadata:
        args += ["--metadata"]
    if summaries:
        args += ["--summaries"]
    if json_output:
        args += ["--json"]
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
    return args + ["--json"]


def _flagmark_single_command(
    root: Path,
    *,
    metadata: bool = False,
    summaries: bool = False,
) -> list[str]:
    args = [
        sys.executable,
        "-m",
        "runevidence.flagmark_cli",
        "experiment",
        "runs",
        str(root),
    ]
    if metadata:
        args += ["--metadata"]
    if summaries:
        args += ["--summaries"]
    return args + ["--json"]


_WORKSPACE_REFERENCE = r"""
import json
import sys
from pathlib import Path

from runevidence.workspace import load_workspace
from runevidence.workspace_consumers import runs_data

root = Path(sys.argv[1])
member = sys.argv[2] or None
metadata = sys.argv[3] == "1"
summaries = sys.argv[4] == "1"
loaded = load_workspace(root)
if member is not None and member not in loaded.members:
    payload = {
        "format": "rungraph-error",
        "version": "0.1",
        "command": "runs",
        "error": {"code": "member", "message": f"unknown member {member!r}"},
        "exit_code": 2,
    }
    print(json.dumps(payload, indent=2, sort_keys=False))
    raise SystemExit(2)
payload = runs_data(
    loaded,
    member,
    include_metadata=metadata,
    include_summaries=summaries,
)
print(json.dumps(payload, indent=2, sort_keys=False))
raise SystemExit(0)
"""

_SINGLE_REFERENCE = r"""
import json
import sys
from pathlib import Path

from runevidence.manifest import load_manifest
from runevidence.run_inventory import runs_manifest

loaded = load_manifest(Path(sys.argv[1]))
metadata = sys.argv[2] == "1"
summaries = sys.argv[3] == "1"
payload = runs_manifest(
    loaded.manifest,
    manifest_path=str(loaded.path),
    include_metadata=metadata,
    include_summaries=summaries,
)
print(json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False))
raise SystemExit(0)
"""


def _run_raw(arguments: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        arguments,
        cwd=str(ROOT),
        env=_environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def _workspace_reference(
    root: Path, member: str | None, metadata: bool, summaries: bool
) -> subprocess.CompletedProcess:
    return _run_raw(
        [
            sys.executable,
            "-c",
            _WORKSPACE_REFERENCE,
            str(root),
            member or "",
            "1" if metadata else "0",
            "1" if summaries else "0",
        ]
    )


def _single_reference(
    root: Path, metadata: bool, summaries: bool
) -> subprocess.CompletedProcess:
    return _run_raw(
        [
            sys.executable,
            "-c",
            _SINGLE_REFERENCE,
            str(root),
            "1" if metadata else "0",
            "1" if summaries else "0",
        ]
    )


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    [
        (_rich_workspace, "default", None, False, False),
        (_rich_workspace, "metadata", None, True, False),
        (_rich_workspace, "summaries", None, False, True),
        (_rich_workspace, "both", None, True, True),
        (_rich_workspace, "member", "m00001", True, True),
        (_rich_workspace, "unnamed-member", "m00002", True, True),
        (_rich_workspace, "unknown", "nope", False, False),
        (_rich_workspace, "unknown-flags", "nope", True, True),
        (_empty_workspace, "empty", None, False, False),
        (_empty_workspace, "empty-member", "m00000", False, False),
    ],
    ids=lambda item: item if isinstance(item, str) else "",
)
def test_workspace_runs_json_raw_bytes_match_whole_document(
    tmp_path: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    """Raw subprocess bytes match the whole-document reference encoder."""
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(
        _workspace_command(
            root,
            member=member,
            metadata=metadata,
            summaries=summaries,
        )
    )
    reference = _workspace_reference(root, member, metadata, summaries)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "empty,name,metadata,summaries",
    [
        (False, "default", False, False),
        (False, "metadata", True, False),
        (False, "summaries", False, True),
        (False, "both", True, True),
        (True, "empty", False, False),
    ],
)
def test_legacy_runs_json_raw_bytes_match_whole_document(
    tmp_path: Path, empty: bool, name: str, metadata: bool, summaries: bool
):
    """Legacy single-manifest raw subprocess bytes match the whole-document encoder."""
    root = tmp_path / "fixture"
    _write_single(root, _legacy_manifest(empty=empty))
    head = _run_raw(
        _single_command(root, metadata=metadata, summaries=summaries)
    )
    reference = _single_reference(root, metadata, summaries)
    assert head.returncode == reference.returncode == 0, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "builder,name,member,metadata,summaries",
    [
        (_rich_workspace, "default", None, False, False),
        (_rich_workspace, "metadata", None, True, False),
        (_rich_workspace, "summaries", None, False, True),
        (_rich_workspace, "both", None, True, True),
        (_rich_workspace, "member", "m00001", True, True),
        (_rich_workspace, "unknown", "nope", False, False),
        (_failing_workspace, "failing-member-filter", "m00001", True, True),
    ],
)
def test_flagmark_workspace_runs_raw_bytes_match_reference(
    tmp_path: Path,
    builder,
    name: str,
    member: str | None,
    metadata: bool,
    summaries: bool,
):
    """The FlagMark workspace entry point matches the reference bytes."""
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(
        _flagmark_workspace_command(
            root,
            member=member,
            metadata=metadata,
            summaries=summaries,
        )
    )
    reference = _workspace_reference(root, member, metadata, summaries)
    assert head.returncode == reference.returncode, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


@pytest.mark.parametrize(
    "builder,name,metadata,summaries",
    [
        (_legacy_single, "default", False, False),
        (_legacy_single, "metadata", True, False),
        (_legacy_single, "summaries", False, True),
        (_legacy_single, "both", True, True),
        (_legacy_empty_single, "empty", False, False),
    ],
)
def test_flagmark_experiment_runs_raw_bytes_match_reference(
    tmp_path: Path,
    builder,
    name: str,
    metadata: bool,
    summaries: bool,
):
    """The FlagMark experiment entry point matches the reference bytes."""
    root = tmp_path / "fixture"
    builder(root)
    head = _run_raw(
        _flagmark_single_command(root, metadata=metadata, summaries=summaries)
    )
    reference = _single_reference(root, metadata, summaries)
    assert head.returncode == reference.returncode == 0, (name, head.stderr)
    assert head.stdout == reference.stdout, (name, head.stdout, reference.stdout)
    assert head.stderr == b"", (name, head.stderr)
    assert head.stdout.endswith(EOL), name


def test_known_failing_member_json_emits_empty_runs(tmp_path: Path):
    """A known member whose manifest fails to parse emits "runs": []."""
    root = tmp_path / "fixture"
    _failing_workspace(root)
    head = _run_raw(
        _workspace_command(root, member="m00001", metadata=True, summaries=True)
    )
    reference = _workspace_reference(root, "m00001", True, True)
    assert head.returncode == reference.returncode == 0, head.stderr
    assert head.stdout == reference.stdout, (head.stdout, reference.stdout)
    assert head.stderr == b""
    assert json.loads(head.stdout)["runs"] == []


_CRLF_WRAPPER = r"""
import runpy
import sys

sys.stdout.reconfigure(newline="\r\n")
module = sys.argv[1]
sys.argv = [module, *sys.argv[2:]]
runpy.run_module(module, run_name="__main__", alter_sys=False)
"""

_CRLF_WORKSPACE_REFERENCE = (
    "import sys\nsys.stdout.reconfigure(newline='\\r\\n')\n"
    + _WORKSPACE_REFERENCE
)
_CRLF_SINGLE_REFERENCE = (
    "import sys\nsys.stdout.reconfigure(newline='\\r\\n')\n"
    + _SINGLE_REFERENCE
)


def test_raw_bytes_match_under_simulated_crlf_stdout(tmp_path: Path):
    """A reconfigured CRLF text stdout preserves byte parity on both routes."""
    rich = tmp_path / "rich"
    _rich_workspace(rich)
    legacy = tmp_path / "legacy"
    _legacy_single(legacy)
    cases = [
        (
            "workspace-both",
            "runevidence.rungraph_cli",
            ["runs", str(rich), "--metadata", "--summaries", "--json"],
            _workspace_command(rich, metadata=True, summaries=True),
            _CRLF_WORKSPACE_REFERENCE,
            [str(rich), "", "1", "1"],
        ),
        (
            "workspace-unknown",
            "runevidence.rungraph_cli",
            ["runs", str(rich), "--member", "nope", "--json"],
            _workspace_command(rich, member="nope"),
            _CRLF_WORKSPACE_REFERENCE,
            [str(rich), "nope", "0", "0"],
        ),
        (
            "experiment-both",
            "runevidence.cli",
            ["runs", str(legacy), "--metadata", "--summaries", "--json"],
            _single_command(legacy, metadata=True, summaries=True),
            _CRLF_SINGLE_REFERENCE,
            [str(legacy), "1", "1"],
        ),
    ]
    for name, module, arguments, normal_command, reference, reference_args in cases:
        normal = _run_raw(normal_command)
        crlf = _run_raw(
            [sys.executable, "-c", _CRLF_WRAPPER, module, *arguments]
        )
        crlf_reference = _run_raw(
            [sys.executable, "-c", reference, *reference_args]
        )
        assert crlf.returncode == normal.returncode, (name, crlf.stderr)
        expected = normal.stdout.replace(EOL, b"\r\n")
        assert crlf.stdout == expected, name
        assert crlf.stdout == crlf_reference.stdout, (
            name,
            crlf.stdout,
            crlf_reference.stdout,
        )
        assert crlf.stderr == b"", (name, crlf.stderr)
        assert b"\r\n" in crlf.stdout, name


def test_encoder_flags_differ_only_for_nonfinite_values():
    """Workspace allow_nan=True emits NaN; single-manifest allow_nan=False refuses it."""
    from runevidence import cli, workspace_consumers as consumers

    nan = float("nan")
    assert consumers._encode_workspace_runs_json(nan) == "NaN"
    assert "NaN" in "".join(
        consumers._encode_workspace_runs_json_chunks({"value": nan})
    )
    with pytest.raises(ValueError):
        cli._encode_runs_json(nan)
    with pytest.raises(ValueError):
        list(cli._encode_runs_json_chunks({"value": nan}))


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
Path(os.environ["RUNEVIDENCE_RUNS_COUNT_FILE"]).write_text(
    json.dumps({"code": code, "trace": trace}), encoding="utf-8"
)
raise SystemExit(code)
"""


def _count_trace(arguments: list[str], count_path: Path) -> tuple[int, list, bytes]:
    environment = _environment()
    environment["RUNEVIDENCE_RUNS_COUNT_FILE"] = str(count_path)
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
    return completed.returncode, counts["trace"], completed.stdout


def test_non_lexicographic_member_declarations_read_in_sorted_member_order(
    tmp_path: Path,
):
    """Sorted member emission reads and parses N members in sorted ID order."""
    root = tmp_path / "fixture"
    _write_workspace(
        root,
        [
            ("zeta", "member-z", _run_manifest()),
            ("alpha", "member-a", _run_manifest()),
            ("mu", "member-m", _simple_manifest("run-m")),
        ],
    )
    expected_trace = [
        ["read", "alpha"],
        ["parse", "member-a"],
        ["read", "mu"],
        ["parse", "member-m"],
        ["read", "zeta"],
        ["parse", "member-z"],
    ]
    for arguments in (
        ["runs", str(root), "--json"],
        ["runs", str(root), "--member", "mu", "--metadata", "--json"],
    ):
        count_path = tmp_path / f"counts-{len(arguments)}.json"
        code, trace, stdout = _count_trace(arguments, count_path)
        assert code == 0
        assert trace == expected_trace
        payload = json.loads(stdout)
        members = [row["member"] for row in payload["runs"]]
        assert members == sorted(members)
        if "--member" in arguments:
            assert members == ["mu"]
        else:
            runs = [(row["member"], row["run"]) for row in payload["runs"]]
            assert runs == sorted(runs)
            assert len(members) == 5


def test_unknown_member_json_reads_all_members_before_refusal(tmp_path: Path):
    root = tmp_path / "fixture"
    _write_workspace(
        root,
        [
            ("zeta", "member-z", _run_manifest()),
            ("alpha", "member-a", _run_manifest()),
            ("mu", "member-m", _simple_manifest("run-m")),
        ],
    )
    code, trace, stdout = _count_trace(
        ["runs", str(root), "--member", "nope", "--json"],
        tmp_path / "counts.json",
    )
    assert code == 2
    assert trace == [
        ["read", "zeta"],
        ["parse", "member-z"],
        ["read", "alpha"],
        ["parse", "member-a"],
        ["read", "mu"],
        ["parse", "member-m"],
    ]
    payload = json.loads(stdout)
    assert payload["format"] == "rungraph-error"
    assert payload["error"]["code"] == "member"


def test_invalid_and_over_cap_members_are_swallowed_with_their_counts(
    tmp_path: Path,
):
    from runevidence.locator_profiles import MAX_FILE_BYTES

    for kind in ("invalid", "over-cap"):
        root = tmp_path / kind
        _write_workspace(
            root,
            [
                ("m00000", "member-a", _simple_manifest("run-a")),
                ("m00001", "member-b", _simple_manifest("run-b")),
                ("m00002", "member-c", _simple_manifest("run-c")),
            ],
        )
        manifest = root / "member-b" / "runevidence.json"
        if kind == "invalid":
            manifest.write_bytes(b"{not json")
        else:
            with manifest.open("wb") as handle:
                handle.truncate(MAX_FILE_BYTES + 1)
        code, trace, stdout = _count_trace(
            ["runs", str(root), "--member", "m00002", "--json"],
            tmp_path / f"counts-{kind}.json",
        )
        assert code == 0
        reads = [entry for entry in trace if entry[0] == "read"]
        parses = [entry for entry in trace if entry[0] == "parse"]
        assert len(reads) == 3
        assert len(parses) == (3 if kind == "invalid" else 2)
        payload = json.loads(stdout)
        assert [row["member"] for row in payload["runs"]] == ["m00002"]


_INJECT_CHILD = r"""
import os
import sys

if os.environ.get("RUNEVIDENCE_RUNS_CRLF") == "1":
    sys.stdout.reconfigure(newline="\r\n")

import runevidence.run_inventory as run_inventory_module
import runevidence.rungraph_cli as cli_module
from runevidence.workspace import WorkspaceError

mode = os.environ["RUNEVIDENCE_RUNS_INJECT"]
real = run_inventory_module.inventory_rows
state = {"calls": 0}


def wrapped(*args, **kwargs):
    state["calls"] += 1
    if state["calls"] >= 2:
        if mode == "workspace":
            raise WorkspaceError("injected runs stream failure")
        raise RuntimeError("injected runs mid-stream failure")
    return real(*args, **kwargs)


run_inventory_module.inventory_rows = wrapped
raise SystemExit(cli_module.main(sys.argv[1:]))
"""


def _injected_workspace(
    root: Path,
    mode: str,
    *,
    arguments: list[str] | None = None,
    crlf: bool = False,
) -> subprocess.CompletedProcess:
    environment = _environment()
    environment["RUNEVIDENCE_RUNS_INJECT"] = mode
    if crlf:
        environment["RUNEVIDENCE_RUNS_CRLF"] = "1"
    return subprocess.run(
        [
            sys.executable,
            "-c",
            _INJECT_CHILD,
            *(arguments or ["runs", str(root), "--metadata", "--json"]),
        ],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def test_a_mid_stream_failure_keeps_partial_stdout_and_no_envelope(tmp_path: Path):
    root = tmp_path / "fixture"
    _rich_workspace(root)
    completed = _injected_workspace(root, "runtime")
    assert completed.returncode == 1
    assert completed.stdout.startswith(b'{\n  "format": "rungraph-runs"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"injected runs mid-stream failure" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout
    assert not completed.stdout.endswith(b"}" + EOL)


def test_a_workspace_error_after_the_first_byte_is_reraised(tmp_path: Path):
    """cmd_runs turns a post-byte WorkspaceError into a RuntimeError."""
    root = tmp_path / "fixture"
    _rich_workspace(root)
    completed = _injected_workspace(root, "workspace")
    assert completed.returncode == 1
    assert completed.stdout.startswith(b'{\n  "format": "rungraph-runs"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"runs stream failed after output began" in completed.stderr
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout


def test_mid_stream_failure_prefixes_under_simulated_crlf_stdout(tmp_path: Path):
    """The failure prefix and suffix assertions hold under CRLF text stdout."""
    root = tmp_path / "fixture"
    _rich_workspace(root)
    completed = _injected_workspace(root, "runtime", crlf=True)
    assert completed.returncode == 1
    assert completed.stdout.startswith(b'{\r\n  "format": "rungraph-runs"')
    assert not completed.stdout.endswith(b"}\r\n")
    assert b'"format": "rungraph-error"' not in completed.stdout
    assert b"injected runs mid-stream failure" in completed.stderr

    single = tmp_path / "single"
    _write_single(single, _legacy_manifest())
    environment = _environment()
    environment["RUNEVIDENCE_RUNS_CRLF"] = "1"
    legacy = subprocess.run(
        [
            sys.executable,
            "-c",
            _SINGLE_INJECT_CHILD,
            "runs",
            str(single),
            "--json",
        ],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    assert legacy.returncode == 1
    assert legacy.stdout.startswith(b'{\r\n  "format": "runevidence-runs-v1"')
    assert not legacy.stdout.endswith(b"}\r\n")
    assert b'"format": "runevidence-error"' not in legacy.stdout
    assert b"injected legacy runs mid-stream failure" in legacy.stderr


@pytest.mark.skipif(
    os.name != "posix",
    reason="the capped-stdout rows need POSIX RLIMIT_FSIZE",
)
def test_a_capped_stdout_write_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    import resource

    root = tmp_path / "fixture"
    _write_workspace(
        root,
        [
            (f"m{index:05d}", f"member-{index:05d}", _simple_manifest("r", payload=200))
            for index in range(100)
        ],
    )
    output = tmp_path / "capped-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (CAPPED_STDOUT_LIMIT, CAPPED_STDOUT_LIMIT),
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "runevidence.rungraph_cli",
                "runs",
                str(root),
                "--metadata",
                "--json",
            ],
            cwd=str(ROOT),
            env=_environment(),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )
    partial = output.read_bytes()
    assert len(partial) == CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-runs"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"OSError" in completed.stderr
    assert b"File too large" in completed.stderr
    assert b'"format": "rungraph-error"' not in partial
    assert completed.returncode != 0
    if sys.version_info[:2] == (3, 12):
        assert completed.returncode == 120


@pytest.mark.skipif(
    os.name != "posix",
    reason="the capped-stdout rows need POSIX RLIMIT_FSIZE",
)
def test_a_capped_stdout_flush_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    import resource

    root = tmp_path / "fixture"
    _write_workspace(
        root,
        [("m00000", "member-a", _simple_manifest("r", payload=400))],
    )
    output = tmp_path / "capped-flush-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (SMALL_CAPPED_STDOUT_LIMIT, SMALL_CAPPED_STDOUT_LIMIT),
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "runevidence.rungraph_cli",
                "runs",
                str(root),
                "--metadata",
                "--json",
            ],
            cwd=str(ROOT),
            env=_environment(),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )
    partial = output.read_bytes()
    assert len(partial) == SMALL_CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-runs"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"OSError" in completed.stderr
    assert b"File too large" in completed.stderr
    assert b'"format": "rungraph-error"' not in partial
    assert completed.returncode != 0
    if sys.version_info[:2] == (3, 12):
        assert completed.returncode == 120


_SINGLE_INJECT_CHILD = r"""
import os
import sys

if os.environ.get("RUNEVIDENCE_RUNS_CRLF") == "1":
    sys.stdout.reconfigure(newline="\r\n")

import runevidence.cli as cli_module

real = cli_module._encode_runs_json_chunks
state = {"rows": 0}


def wrapped(value):
    if isinstance(value, dict) and "run" in value:
        state["rows"] += 1
        if state["rows"] >= 2:
            raise RuntimeError("injected legacy runs mid-stream failure")
    return real(value)


cli_module._encode_runs_json_chunks = wrapped
raise SystemExit(cli_module.main(sys.argv[1:]))
"""


def test_legacy_single_manifest_mid_stream_failure_keeps_partial_stdout(
    tmp_path: Path,
):
    root = tmp_path / "fixture"
    _write_single(root, _legacy_manifest())
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            _SINGLE_INJECT_CHILD,
            "runs",
            str(root),
            "--json",
        ],
        cwd=str(ROOT),
        env=_environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 1
    assert completed.stdout.startswith(b'{\n  "format": "runevidence-runs-v1"'.replace(b"\n", EOL))
    with pytest.raises(json.JSONDecodeError):
        json.loads(completed.stdout)
    assert b"Traceback (most recent call last)" in completed.stderr
    assert b"injected legacy runs mid-stream failure" in completed.stderr
    assert b'"format": "rungraph-error"' not in completed.stdout
    assert b'"format": "runevidence-error"' not in completed.stdout
    assert not completed.stdout.endswith(b"}" + EOL)


class _BrokenPipeStream:
    def __init__(self, *, fail_on: str) -> None:
        self.fail_on = fail_on
        self.chunks: list[str] = []
        self.closed = False
        self._fileno: int | None = None

    def write(self, text: str) -> int:
        if self.fail_on == "write":
            raise BrokenPipeError("closed pipe")
        self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        if self.fail_on == "flush":
            raise BrokenPipeError("closed pipe")

    def fileno(self) -> int:
        if self._fileno is None:
            self._fileno = os.open(os.devnull, os.O_WRONLY)
        return self._fileno

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True
        if self._fileno is not None:
            fd = self._fileno
            self._fileno = None
            os.close(fd)

    def reconfigure(self, **kwargs) -> None:
        pass


@pytest.mark.parametrize("scope", ["workspace", "single"])
@pytest.mark.parametrize("failure", ["write", "flush"])
def test_broken_pipe_is_handled_on_both_runs_json_routes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scope: str,
    failure: str,
):
    """A broken output pipe returns the route's handled exit on both emitters."""
    root = tmp_path / "fixture"
    if scope == "workspace":
        _rich_workspace(root)
        import runevidence.rungraph_cli as cli_module

        arguments = ["runs", str(root), "--metadata", "--json"]
    else:
        _write_single(root, _legacy_manifest())
        import runevidence.cli as cli_module

        arguments = ["runs", str(root), "--json"]

    stream = _BrokenPipeStream(fail_on=failure)
    monkeypatch.setattr(sys, "stdout", stream)
    code = cli_module.main(arguments)
    assert code == 1, (scope, failure)
    if failure == "write":
        assert stream.chunks == []
    else:
        assert "".join(stream.chunks).endswith("}\n")
    assert stream.closed


def test_stream_writers_let_broken_pipe_propagate(tmp_path: Path, monkeypatch):
    """The private writers surface BrokenPipeError to the route caller."""
    from runevidence import cli
    from runevidence.rungraph_cli import _load_workspace_core
    from runevidence.workspace_consumers import _runs_json_stream

    root = tmp_path / "fixture"
    _rich_workspace(root)
    _, _, _, members = _load_workspace_core(root)
    for failure in ("write", "flush"):
        stream = _BrokenPipeStream(fail_on=failure)
        with pytest.raises(BrokenPipeError):
            _runs_json_stream(root, members, include_metadata=True, out=stream)

    data = {
        "format": "runevidence-runs-v1",
        "version": "0.1",
        "manifest": "runevidence.json",
        "metadata": False,
        "summaries": False,
        "runs": [],
        "exit_code": 0,
    }
    for failure in ("write", "flush"):
        stream = _BrokenPipeStream(fail_on=failure)
        monkeypatch.setattr(sys, "stdout", stream)
        with pytest.raises(BrokenPipeError):
            cli._write_runs_json(data)
