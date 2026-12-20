"""Q25 presentation-only FlagMark human hint spellings.

Legacy entry points keep their exact historical text. Human hints printed by
FlagMark use FlagMark command spellings while JSON, manifest bytes, streams,
exit codes and disk effects stay unchanged.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

import tensorboard_builder as tb
from runevidence import cli
from runevidence import edit as edit_module
from runevidence import invocation_text
from runevidence.checks import Report
from runevidence.cli import main as experiment_main
from runevidence.findings import Code, Finding, Severity
from runevidence.flagmark_cli import HELP as FLAGMARK_HELP
from runevidence.flagmark_cli import main as flagmark_main
from runevidence.manifest import ManifestLoadError, load_manifest
from runevidence.models import EvidenceReference, Manifest, Project, Result, Run
from runevidence.report import format_finding, to_json
from runevidence.rungraph_cli import main as workspace_main

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "generic-experiment"
WORKSPACE = REPO / "examples" / "workspace-study"
MANIFEST = "runevidence.json"
BATCH_FORMAT = "runevidence-author-batch-v1"


def _call(main_fn, argv, capsys):
    capsys.readouterr()
    try:
        code = main_fn(argv)
    except SystemExit as exc:
        code = 0 if exc.code is None else exc.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _state(root: Path) -> dict:
    state = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            state[relative] = ("symlink", os.readlink(path))
        elif path.is_dir():
            state[relative] = ("dir",)
        else:
            state[relative] = ("file", path.read_bytes())
    return state


def _rebuild(root: Path, setup) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.parent.mkdir(parents=True, exist_ok=True)
    setup(root)


def _pair(tmp_path, capsys, setup, argv_fn, scope="experiment", legacy_main=experiment_main):
    root = tmp_path / "subject"
    _rebuild(root, setup)
    before = _state(root)
    legacy_args = argv_fn(root)
    legacy_code, legacy_out, legacy_err = _call(legacy_main, legacy_args, capsys)
    legacy_state = _state(root)

    _rebuild(root, setup)
    assert _state(root) == before
    flag_code, flag_out, flag_err = _call(
        flagmark_main, [scope, *legacy_args], capsys
    )
    flag_state = _state(root)
    assert flag_code == legacy_code
    assert flag_err == legacy_err
    assert flag_state == legacy_state
    return root, legacy_out, flag_out


def _write_manifest(root: Path, document: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / MANIFEST
    path.write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return path


def _empty_experiment_setup(root: Path) -> None:
    root.mkdir(parents=True)


def _copy_example_setup(root: Path) -> None:
    shutil.copytree(EXAMPLE, root)


def _tiny_manifest_setup(root: Path) -> None:
    root.mkdir(parents=True)
    notes = b"notes\n"
    (root / "notes.txt").write_bytes(notes)
    _write_manifest(
        root,
        {
            "schema_version": "0.1",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "run"}],
            "artifacts": [
                {
                    "id": "notes",
                    "path": "notes.txt",
                    "sha256": hashlib.sha256(notes).hexdigest(),
                    "size_bytes": len(notes),
                }
            ],
            "results": [],
            "evidence": [],
        },
    )


def _authoring_entry(root: Path, payload: dict) -> Path:
    entry = root.parent / "authoring-entry.json"
    entry.write_text(json.dumps(payload) + "\n", encoding="utf-8", newline="\n")
    return entry


# --- context signal and Finding representation -------------------------------


def test_invocation_context_family_mapping_and_token_reset():
    assert invocation_text.invocation_scope() is None
    assert invocation_text.cli_command("runevidence", "validate x") == "runevidence validate x"
    assert invocation_text.cli_command("rungraph", "validate x") == "rungraph validate x"

    with invocation_text.flagmark_invocation("experiment"):
        assert invocation_text.invocation_scope() == "experiment"
        assert invocation_text.cli_command("runevidence", "validate x") == (
            "flagmark experiment validate x"
        )
        assert invocation_text.cli_command("rungraph", "validate x") == (
            "flagmark workspace validate x"
        )
        with invocation_text.flagmark_invocation("workspace"):
            assert invocation_text.invocation_scope() == "workspace"
            assert invocation_text.cli_command("runevidence", "validate x") == (
                "flagmark experiment validate x"
            )
            assert invocation_text.cli_command("rungraph", "validate x") == (
                "flagmark workspace validate x"
            )
        assert invocation_text.invocation_scope() == "experiment"

        for exc_type in (RuntimeError, SystemExit, BrokenPipeError):
            with pytest.raises(exc_type):
                with invocation_text.flagmark_invocation("workspace"):
                    assert invocation_text.invocation_scope() == "workspace"
                    raise exc_type("stop")
            assert invocation_text.invocation_scope() == "experiment"

    assert invocation_text.invocation_scope() is None
    assert invocation_text.cli_command("runevidence", "validate x") == "runevidence validate x"
    with pytest.raises(ValueError):
        invocation_text.cli_command("other", "validate")


def test_flagmark_cli_resets_context_after_exception_systemexit_and_broken_pipe(
    monkeypatch, capsys
):
    def raising_main(argv):
        assert invocation_text.invocation_scope() == "experiment"
        raise RuntimeError("delegate failed")

    monkeypatch.setattr("runevidence.cli.main", raising_main)
    with pytest.raises(RuntimeError, match="delegate failed"):
        flagmark_main(["experiment", "validate", "somewhere"])
    assert invocation_text.invocation_scope() is None

    def exiting_main(argv):
        assert invocation_text.invocation_scope() == "experiment"
        raise SystemExit("delegate refused")

    monkeypatch.setattr("runevidence.cli.main", exiting_main)
    code, out, err = _call(flagmark_main, ["experiment", "validate", "somewhere"], capsys)
    assert (code, out, err) == (1, "", "delegate refused\n")
    assert invocation_text.invocation_scope() is None

    def pipe_main(argv):
        assert invocation_text.invocation_scope() == "experiment"
        raise BrokenPipeError

    monkeypatch.setattr("runevidence.cli.main", pipe_main)
    monkeypatch.setattr("runevidence.cli._broken_pipe", lambda: 7)
    assert flagmark_main(["experiment", "validate", "somewhere"]) == 7
    assert invocation_text.invocation_scope() is None


def test_nested_delegation_restores_outer_scope_and_clears_after(monkeypatch, capsys):
    seen = []

    def fake_experiment(argv):
        seen.append(("experiment", invocation_text.invocation_scope()))
        code = flagmark_main(["workspace", "validate", "study"])
        seen.append(("after-workspace", invocation_text.invocation_scope()))
        return code

    def fake_workspace(argv):
        seen.append(("workspace", invocation_text.invocation_scope()))
        return 3

    monkeypatch.setattr("runevidence.cli.main", fake_experiment)
    monkeypatch.setattr("runevidence.rungraph_cli.main", fake_workspace)
    assert flagmark_main(["experiment", "validate", "exp"]) == 3
    assert seen == [
        ("experiment", "experiment"),
        ("workspace", "workspace"),
        ("after-workspace", "experiment"),
    ]
    assert invocation_text.invocation_scope() is None


def test_finding_hint_is_canonical_and_display_is_print_time_only():
    finding = Finding(
        code=Code.hash_mismatch,
        severity=Severity.error,
        subject="artifact-runevidence rehash",
        message="Artifact changed",
        hint=(
            "If the change is intended, accept it with "
            "`runevidence rehash <folder> artifact-runevidence rehash`; "
            "otherwise restore the original file."
        ),
    )
    canonical_dump = finding.model_dump()
    canonical_json = finding.model_dump(mode="json")
    canonical_repr = repr(finding)
    copied = finding.model_copy()
    with invocation_text.flagmark_invocation("experiment"):
        assert invocation_text.invocation_scope() == "experiment"
        assert finding.hint == canonical_dump["hint"]
        assert finding.model_dump() == canonical_dump
        assert finding.model_dump(mode="json") == canonical_json
        assert repr(finding) == canonical_repr
        assert finding == copied
        assert finding.model_copy(update={"hint": f"{finding.hint} Note."}).hint == (
            canonical_dump["hint"] + " Note."
        )
        assert format_finding(finding) == (
            "ERROR hash-mismatch [artifact-runevidence rehash]: Artifact changed\n"
            "      hint: If the change is intended, accept it with "
            "`flagmark experiment rehash <folder> artifact-runevidence rehash`; "
            "otherwise restore the original file."
        )
        report = Report(manifest_path=Path("runevidence.json"), findings=[finding])
        assert json.loads(to_json(report))["findings"][0]["hint"] == canonical_dump["hint"]
    assert format_finding(finding).endswith(
        "`runevidence rehash <folder> artifact-runevidence rehash`; "
        "otherwise restore the original file."
    )
    assert finding.model_dump() == canonical_dump


def test_finding_hint_display_prefixes_preserve_paths_ids_and_appended_notes():
    long_path = "dir-runevidence rehash\nsecond line"
    variants = [
        (
            Code.manifest_not_found,
            f"Create one with: runevidence init {long_path}",
            f"Create one with: flagmark experiment init {long_path}",
        ),
        (
            Code.hash_mismatch,
            "This artifact feeds recorded values read through a structured locator. "
            "If every recorded TensorBoard locator still matches, refresh the bytes with "
            "`runevidence rehash <folder> art-runevidence rehash --refresh-locators`; "
            "otherwise restore the original file.",
            "This artifact feeds recorded values read through a structured locator. "
            "If every recorded TensorBoard locator still matches, refresh the bytes with "
            "`flagmark experiment rehash <folder> art-runevidence rehash --refresh-locators`; "
            "otherwise restore the original file.",
        ),
        (
            Code.hash_mismatch,
            "This artifact feeds recorded values read through a structured locator, "
            "so `runevidence rehash` cannot accept its bytes. Restore the original "
            "file, or regenerate the manifest with the adapter that produced it.",
            "This artifact feeds recorded values read through a structured locator, "
            "so `flagmark experiment rehash` cannot accept its bytes. Restore the original "
            "file, or regenerate the manifest with the adapter that produced it.",
        ),
        (
            Code.hash_mismatch,
            "If the change is intended, accept it with `runevidence rehash <folder> a`; "
            "otherwise restore the original file. Summary note keeps runevidence rehash.",
            "If the change is intended, accept it with `flagmark experiment rehash <folder> a`; "
            "otherwise restore the original file. Summary note keeps runevidence rehash.",
        ),
        (
            Code.no_digest,
            'Record it with `runevidence rehash <folder> a` (or "sha256": "abc"); '
            "if its bytes change on every rerun, add --volatile",
            'Record it with `flagmark experiment rehash <folder> a` (or "sha256": "abc"); '
            "if its bytes change on every rerun, add --volatile",
        ),
    ]
    for code, legacy, flagmark in variants:
        assert invocation_text.display_finding_hint(code.value, legacy) == legacy
        with invocation_text.flagmark_invocation("experiment"):
            assert invocation_text.display_finding_hint(code.value, legacy) == flagmark
            # A prefix that does not match the known literal stays untouched.
            assert invocation_text.display_finding_hint(
                code.value, f"other runevidence text {long_path}"
            ) == f"other runevidence text {long_path}"


def test_checks_appended_summary_hint_keeps_display_override():
    finding = Finding(
        code=Code.hash_mismatch,
        severity=Severity.error,
        subject="metrics",
        message="changed",
        hint=(
            "If the change is intended, accept it with "
            "`runevidence rehash <folder> metrics`; otherwise restore the original file."
        ),
    )
    appended = finding.model_copy(
        update={"hint": f"{finding.hint} Summary values: 1.0 -> 0.75."}
    )
    assert appended.hint.startswith(finding.hint + " ")
    with invocation_text.flagmark_invocation("experiment"):
        rendered = format_finding(appended)
    assert "`flagmark experiment rehash <folder> metrics`" in rendered
    assert rendered.endswith(
        "otherwise restore the original file. Summary values: 1.0 -> 0.75."
    )
    assert "`runevidence rehash <folder> metrics`" in appended.hint


# --- exact help and usage leftovers ------------------------------------------


def test_flagmark_help_scope_lines_are_pinned(capsys):
    code, out, err = _call(flagmark_main, ["--help"], capsys)
    assert (code, err) == (0, "")
    assert (
        "Scopes:\n"
        "  experiment    Delegate to the runevidence CLI; human hints use FlagMark spellings.\n"
        "  workspace     Delegate to the rungraph CLI; human hints use FlagMark spellings.\n"
    ) in out
    assert "Delegate to the runevidence CLI, unchanged." not in out
    assert "Delegate to the rungraph CLI, unchanged." not in out
    assert out == FLAGMARK_HELP


def test_argparse_usage_and_error_names_stay_legacy(capsys):
    legacy_code, legacy_out, legacy_err = _call(experiment_main, ["validate"], capsys)
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "validate"], capsys
    )
    assert (legacy_code, legacy_out, legacy_err) == (
        flag_code,
        flag_out,
        flag_err,
    )
    assert flag_code == 2
    assert "usage: runevidence" in flag_err

    legacy_code, legacy_out, legacy_err = _call(
        workspace_main, ["validate", "--not-an-option"], capsys
    )
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["workspace", "validate", "--not-an-option"], capsys
    )
    assert (legacy_code, legacy_out, legacy_err) == (
        flag_code,
        flag_out,
        flag_err,
    )
    assert flag_code == 2
    assert "usage: rungraph" in flag_err


# --- direct human sites -------------------------------------------------------


def test_edit_refresh_type_mismatch_and_unknown_branch_texts():
    result = Result(id="r", run_id="run", name="loss", value="wrong")
    assert str(
        edit_module._refresh_mismatch_error(
            "tensorboard-string", result, "e.tfevents", None
        )
    ) == (
        "Cannot refresh result 'r': recorded value does not match the current locator. "
        "Record the intended value with 'runevidence result edit' first."
    )
    with invocation_text.flagmark_invocation("experiment"):
        assert str(
            edit_module._refresh_mismatch_error(
                "tensorboard-string", result, "e.tfevents", None
            )
        ) == (
            "Cannot refresh result 'r': recorded value does not match the current locator. "
            "Record the intended value with 'flagmark experiment result edit' first."
        )


def test_directory_publication_at_replace_texts_are_dynamic(capsys):
    dp = pytest.importorskip("runevidence.directory_publication")
    legacy_suffix = (
        "ERROR (WRITE_FAILED): the directory update could not be written. "
        "The manifest may have been replaced; run runevidence validate with "
        "--directory-artifacts."
    )
    flag_suffix = legacy_suffix.replace(
        "runevidence validate", "flagmark experiment validate", 1
    )
    legacy_internal = (
        "ERROR (INTERNAL_ERROR): the directory update failed internally after the "
        "manifest may have been replaced. Run runevidence validate PATH "
        "--directory-artifacts."
    )
    flag_internal = legacy_internal.replace(
        "runevidence validate", "flagmark experiment validate", 1
    )
    assert dp._PHASE_SUFFIX["at-replace"] == (
        "The manifest may have been replaced; run runevidence validate with "
        "--directory-artifacts."
    )
    assert dp._INTERNAL_PHASE_TEXT["at-replace"] == legacy_internal
    assert str(dp.DirectoryPublicationError("write-failed", phase="at-replace")) == legacy_suffix
    assert str(dp.DirectoryPublicationError("INTERNAL_ERROR", phase="at-replace")) == legacy_internal
    with invocation_text.flagmark_invocation("experiment"):
        assert str(dp.DirectoryPublicationError("write-failed", phase="at-replace")) == flag_suffix
        assert str(dp.DirectoryPublicationError("INTERNAL_ERROR", phase="at-replace")) == flag_internal
        capsys.readouterr()
        assert cli._directory_failure("write-failed", phase="at-replace") == 2
        assert capsys.readouterr().out == flag_suffix + "\n"
    capsys.readouterr()
    assert cli._directory_failure("write-failed", phase="at-replace") == 2
    assert capsys.readouterr().out == legacy_suffix + "\n"
    assert str(dp.DirectoryPublicationError("write-failed", phase="at-replace")) == legacy_suffix


# --- CLI pair: Next lines and write outputs ----------------------------------


def test_init_success_next_line_pair(tmp_path, capsys):
    def setup(root):
        root.mkdir()
        (root / "data").mkdir()
        (root / "data" / "train.csv").write_bytes(b"text,label\nhello,1\n")

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, setup, lambda root: ["init", str(root)]
    )
    assert f"  runevidence validate {root}\n" in legacy_out
    assert f"  flagmark experiment validate {root}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"  runevidence validate {root}\n",
        f"  flagmark experiment validate {root}\n",
        1,
    )


def test_authoring_result_add_next_line_pair(tmp_path, capsys):
    def argv(root):
        entry = _authoring_entry(
            root,
            {"id": "acc", "run_id": "run", "name": "accuracy", "value": 0.9},
        )
        return ["result", "add", str(root), "--file", str(entry)]

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, _tiny_manifest_setup, argv
    )
    assert f"Wrote {root / MANIFEST}\nNext: runevidence validate {root}\n" in legacy_out
    assert f"Wrote {root / MANIFEST}\nNext: flagmark experiment validate {root}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {root}\n",
        f"Next: flagmark experiment validate {root}\n",
        1,
    )


def test_add_and_rehash_next_line_pairs(tmp_path, capsys):
    def add_setup(root):
        _tiny_manifest_setup(root)
        (root / "new.txt").write_bytes(b"new\n")

    root, legacy_out, flag_out = _pair(
        tmp_path,
        capsys,
        add_setup,
        lambda root: ["add", str(root), str(root / "new.txt")],
    )
    assert f"Wrote {root / MANIFEST}\nNext: runevidence validate {root}\n" in legacy_out
    assert f"Wrote {root / MANIFEST}\nNext: flagmark experiment validate {root}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {root}\n",
        f"Next: flagmark experiment validate {root}\n",
        1,
    )

    def rehash_setup(root):
        shutil.copytree(EXAMPLE, root)
        metrics = root / "runs" / "tuned" / "metrics.json"
        metrics.write_bytes(metrics.read_bytes() + b"\n")

    root, legacy_out, flag_out = _pair(
        tmp_path,
        capsys,
        rehash_setup,
        lambda root: ["rehash", str(root), "tuned-metrics"],
    )
    assert f"Wrote {root / MANIFEST}\nNext: runevidence validate {root}\n" in legacy_out
    assert f"Wrote {root / MANIFEST}\nNext: flagmark experiment validate {root}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {root}\n",
        f"Next: flagmark experiment validate {root}\n",
        1,
    )


def test_author_batch_next_line_stays_flagmark_on_both_routes(tmp_path, capsys):
    def setup(root):
        root.mkdir()
        (root / "docs").mkdir()
        (root / "docs" / "report.md").write_text("report\n", encoding="utf-8", newline="\n")
        _write_manifest(
            root,
            {
                "schema_version": "0.1",
                "project": {"id": "p", "name": "p"},
                "runs": [],
                "artifacts": [],
                "results": [],
                "evidence": [],
            },
        )

    def argv(root):
        batch = root.parent / "batch.json"
        batch.write_text(
            json.dumps(
                {
                    "format": BATCH_FORMAT,
                    "runs": [],
                    "artifacts": [{"id": "report", "path": "docs/report.md"}],
                    "results": [],
                    "evidence": [],
                    "relationships": [],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return ["author-batch", str(root), "--file", str(batch)]

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, setup, argv
    )
    assert f"Next: flagmark experiment validate {root}\n" in legacy_out
    assert flag_out == legacy_out
    assert "Next: runevidence validate" not in flag_out


def test_conditions_unsupported_version_pair_text_and_json(tmp_path, capsys):
    def setup(root):
        root.mkdir()
        _write_manifest(
            root,
            {
                "schema_version": "0.1",
                "project": {"id": "p", "name": "P"},
                "runs": [{"id": "r1"}],
                "artifacts": [],
                "results": [],
                "evidence": [],
            },
        )

    argv = lambda root: ["conditions", str(root), "--run", "r1", "--clear", "environment"]
    root, legacy_out, flag_out = _pair(tmp_path, capsys, setup, argv)
    legacy_expected = (
        "ERROR (UNSUPPORTED_VERSION): the conditions command requires an explicit "
        "schema 0.2 or later manifest. A schema 0.1 manifest can be migrated with "
        "runevidence migrate PATH --to 0.2. Nothing was written.\n"
    )
    assert legacy_out == legacy_expected
    assert flag_out == legacy_expected.replace(
        "runevidence migrate", "flagmark experiment migrate", 1
    )

    legacy_args = [*argv(root), "--json"]
    _rebuild(root, setup)
    legacy_code, legacy_json, legacy_err = _call(experiment_main, legacy_args, capsys)
    _rebuild(root, setup)
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", *legacy_args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (2, "")
    assert flag_json == legacy_json
    assert json.loads(flag_json)["error"] == {"code": "UNSUPPORTED_VERSION"}


@pytest.mark.parametrize(
    "version,constant_name",
    [
        ("0.2", "INIT_0_2_REFUSAL"),
        ("0.3", "INIT_0_3_REFUSAL"),
        ("0.4", "INIT_0_4_REFUSAL"),
        ("0.5", "INIT_0_5_REFUSAL"),
        ("0.6", "INIT_0_6_REFUSAL"),
        ("0.7", "INIT_0_7_REFUSAL"),
        ("0.8", "INIT_0_8_REFUSAL"),
        ("0.9", "INIT_0_9_REFUSAL"),
        ("0.10", "INIT_0_10_REFUSAL"),
        ("0.11", "INIT_0_11_REFUSAL"),
    ],
)
def test_init_refusal_texts_pair_all_versions(tmp_path, capsys, version, constant_name):
    def setup(root):
        root.mkdir()
        (root / MANIFEST).write_text(
            json.dumps({"schema_version": version}) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    root, legacy_out, flag_out = _pair(
        tmp_path,
        capsys,
        setup,
        lambda root: ["init", str(root), "--force", "--accept-loss"],
    )
    constant = getattr(cli, constant_name)
    assert legacy_out == constant + "\n"
    assert flag_out == constant.replace(
        "runevidence migrate", "flagmark experiment migrate", 1
    ) + "\n"


# --- CLI pair: finding hints and JSON parity ---------------------------------


def test_changed_artifact_finding_hint_pair_text_and_json(tmp_path, capsys):
    def setup(root):
        shutil.copytree(EXAMPLE, root)
        metrics = root / "runs" / "tuned" / "metrics.json"
        metrics.write_text(
            metrics.read_text(encoding="utf-8").replace('"accuracy": 1.0', '"accuracy": 0.75'),
            encoding="utf-8",
            newline="\n",
        )

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, setup, lambda root: ["validate", str(root)]
    )
    legacy_hint = (
        "      hint: If the change is intended, accept it with "
        "`runevidence rehash <folder> tuned-metrics`; otherwise restore the original file.\n"
    )
    flag_hint = (
        "      hint: If the change is intended, accept it with "
        "`flagmark experiment rehash <folder> tuned-metrics`; otherwise restore the original file.\n"
    )
    assert legacy_hint in legacy_out and flag_hint not in legacy_out
    assert flag_hint in flag_out and legacy_hint not in flag_out
    assert flag_out == legacy_out.replace(legacy_hint, flag_hint, 1)

    legacy_args = ["validate", str(root), "--json"]
    _rebuild(root, setup)
    legacy_code, legacy_json, legacy_err = _call(experiment_main, legacy_args, capsys)
    _rebuild(root, setup)
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", *legacy_args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (1, "")
    assert flag_json == legacy_json
    assert (
        "`runevidence rehash <folder> tuned-metrics`"
        in json.loads(flag_json)["findings"][0]["hint"]
    )


def test_missing_manifest_hint_pair_preserves_untrusted_paths(tmp_path, capsys):
    weird = "runevidence validate rungraph report's folder"
    root = tmp_path / weird
    root.mkdir()
    legacy_code, legacy_out, legacy_err = _call(
        experiment_main, ["validate", str(root)], capsys
    )
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "validate", str(root)], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (2, "")
    resolved = (root / MANIFEST).resolve()
    assert legacy_out == (
        f"ERROR manifest-not-found: No manifest at {resolved}\n"
        f"      hint: Create one with: runevidence init {resolved.parent}\n"
        "INVALID: manifest could not be checked (exit 2)\n"
    )
    assert flag_out == (
        f"ERROR manifest-not-found: No manifest at {resolved}\n"
        f"      hint: Create one with: flagmark experiment init {resolved.parent}\n"
        "INVALID: manifest could not be checked (exit 2)\n"
    )
    assert str(resolved.parent) in flag_out
    assert "flagmark experiment validate" not in flag_out

    legacy_code, legacy_json, legacy_err = _call(
        experiment_main, ["validate", str(root), "--json"], capsys
    )
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", "validate", str(root), "--json"], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (2, "")
    assert flag_json == legacy_json
    assert json.loads(flag_json)["findings"][0]["hint"] == (
        f"Create one with: runevidence init {resolved.parent}"
    )


def test_writer_missing_folder_flagmark_hint_keeps_parent_path(tmp_path, capsys):
    target = tmp_path / "missing" / "exp"
    code, out, err = _call(
        flagmark_main,
        ["experiment", "add", str(target), str(target / "x.txt")],
        capsys,
    )
    assert code == 2 and err == ""
    assert "manifest-not-found" in out
    assert f"No manifest at {target}" in out
    assert f"      hint: Create one with: flagmark experiment init {target.parent}" in out
    assert "Create one with: runevidence init" not in out
    assert not target.exists()


def test_next_line_preserves_untrusted_path_with_command_like_text(tmp_path, capsys):
    root = tmp_path / "runevidence validate rungraph workspace's folder"
    root.mkdir()
    (root / "data.csv").write_bytes(b"x\n")
    legacy_code, legacy_out, legacy_err = _call(
        experiment_main, ["init", str(root)], capsys
    )
    assert legacy_code == 0 and legacy_err == ""
    _rebuild(root, lambda target: target.mkdir(parents=True))
    (root / "data.csv").write_bytes(b"x\n")
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "init", str(root)], capsys
    )
    assert flag_code == 0 and flag_err == ""
    assert f"  runevidence validate {root}\n" in legacy_out
    assert f"  flagmark experiment validate {root}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"  runevidence validate {root}\n",
        f"  flagmark experiment validate {root}\n",
        1,
    )


def test_validate_strict_warning_hint_pair(tmp_path, capsys):
    def setup(root):
        shutil.copytree(EXAMPLE, root)
        manifest = root / MANIFEST
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        doc["artifacts"][0]["sha256"] = None
        manifest.write_text(
            json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n"
        )

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, setup, lambda root: ["validate", str(root), "--strict"]
    )
    legacy_hint = (
        "Record it with `runevidence rehash <folder> train-data` (or "
        '"sha256": "4241a317add187981167709cede7e7cad5c4f96e7357e3f4d70739c009401110"); '
        "if its bytes change on every rerun, add --volatile"
    )
    flag_hint = legacy_hint.replace(
        "`runevidence rehash <folder> train-data`",
        "`flagmark experiment rehash <folder> train-data`",
        1,
    )
    assert legacy_hint in legacy_out
    assert flag_hint in flag_out
    assert flag_out == legacy_out.replace(legacy_hint, flag_hint, 1)


# --- CLI pair: edit errors ----------------------------------------------------


def _tb_event(value: float = 0.5, step: int = 1) -> bytes:
    return tb.records(
        tb.event(
            step=step,
            summary_bytes=tb.summary(tb.value(tag=b"loss", simple_value=value)),
        )
    )


def _tb_root(root: Path, *, event_value: float = 0.5, result_value=0.5) -> None:
    root.mkdir(parents=True)
    data = _tb_event(0.5)
    (root / "e.tfevents").write_bytes(data)
    _write_manifest(
        root,
        {
            "schema_version": "0.5",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "run", "name": "R"}],
            "artifacts": [
                {
                    "id": "a",
                    "path": "e.tfevents",
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "size_bytes": len(data),
                }
            ],
            "results": [
                {
                    "id": "r",
                    "run_id": "run",
                    "name": "loss",
                    "value": result_value,
                    "artifact_id": "a",
                    "locator": {
                        "kind": "tensorboard",
                        "tag": "loss",
                        "step": 1,
                        "occurrence": 0,
                    },
                }
            ],
        },
    )
    if event_value != 0.5:
        (root / "e.tfevents").write_bytes(_tb_event(event_value))


def test_refresh_locator_scalar_mismatch_error_pair(tmp_path, capsys):
    def setup(root):
        _tb_root(root, event_value=0.75)

    root, legacy_out, flag_out = _pair(
        tmp_path,
        capsys,
        setup,
        lambda root: ["rehash", str(root), "a", "--refresh-locators"],
    )
    legacy_expected = (
        "ERROR: Cannot refresh result 'r' (loss): locator tensorboard:step=1,"
        "occurrence=0 records 0.5 but 'e.tfevents' contains 0.75. Record the "
        "intended value with 'runevidence result edit' first.\n"
        "Nothing was written.\n"
    )
    assert legacy_out == legacy_expected
    assert flag_out == legacy_expected.replace(
        "runevidence result edit", "flagmark experiment result edit", 1
    )


def test_refresh_locator_type_mismatch_error_pair(tmp_path, capsys):
    def setup(root):
        _tb_root(root, result_value=True)

    root, legacy_out, flag_out = _pair(
        tmp_path,
        capsys,
        setup,
        lambda root: ["rehash", str(root), "a", "--refresh-locators"],
    )
    legacy_expected = (
        "ERROR: Cannot refresh result 'r': the recorded value is not a TensorBoard "
        "scalar. Fix it with 'runevidence result edit' first.\n"
        "Nothing was written.\n"
    )
    assert legacy_out == legacy_expected
    assert flag_out == legacy_expected.replace(
        "runevidence result edit", "flagmark experiment result edit", 1
    )


def test_add_duplicate_tracked_error_pair(tmp_path, capsys):
    def argv(root):
        return ["add", str(root), str(root / "notes.txt")]

    root, legacy_out, flag_out = _pair(
        tmp_path, capsys, _tiny_manifest_setup, argv
    )
    legacy_expected = (
        "ERROR: notes.txt is already tracked as 'notes'. To accept a change "
        "to it, use: runevidence rehash <folder> notes\nNothing was written.\n"
    )
    assert legacy_out == legacy_expected
    assert flag_out == legacy_expected.replace(
        "runevidence rehash", "flagmark experiment rehash", 1
    )


def test_migrate_invalid_arguments_binary_free_text_stays_unchanged(tmp_path, capsys):
    root = tmp_path / "exp"
    root.mkdir()
    _write_manifest(
        root,
        {
            "schema_version": "0.1",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "artifacts": [],
            "results": [],
            "evidence": [],
        },
    )
    args = ["migrate", str(root), "--json"]
    legacy_code, legacy_out, legacy_err = _call(experiment_main, args, capsys)
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", *args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (2, "")
    assert flag_out == legacy_out
    assert json.loads(flag_out)["error"] == {"code": "INVALID_ARGUMENTS"}


# --- CLI pair: report footers and JSON notes ---------------------------------


FOOTER_COMMANDS = [
    (
        "compare",
        lambda root, before, after: [
            "compare", str(root), "--base", "run-baseline", "--target", "run-tuned"
        ],
        "No artifact files were opened or checked. Run 'runevidence validate' "
        "separately before trusting recorded values.",
    ),
    (
        "claim",
        lambda root, before, after: ["claim", str(root), "--id", "claim-tuned-perfect"],
        "Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.",
    ),
    (
        "impact",
        lambda root, before, after: ["impact", str(root), "--id", "tuned-metrics"],
        "Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.",
    ),
    (
        "impact-diff",
        lambda root, before, after: ["impact-diff", str(before), str(after)],
        "Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.",
    ),
    (
        "lineage",
        lambda root, before, after: ["lineage", str(root), "--id", "claim-tuned-perfect"],
        "Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.",
    ),
    (
        "coverage",
        lambda root, before, after: ["coverage", str(root)],
        "Recorded assertions only. Run 'runevidence validate' separately before trusting evidence.",
    ),
    (
        "coverage-diff",
        lambda root, before, after: ["coverage-diff", str(before), str(after)],
        "Recorded structural review flags only. Run 'runevidence validate' separately.",
    ),
    (
        "review-diff",
        lambda root, before, after: ["review-diff", str(before), str(after)],
        "Recorded review suggestions only. Run 'runevidence validate' separately.",
    ),
    (
        "review-gate",
        lambda root, before, after: ["review-gate", str(before), str(after)],
        "Recorded review policy only. Run 'runevidence validate' separately.",
    ),
    (
        "coverage-gate",
        lambda root, before, after: ["coverage-gate", str(root)],
        "Recorded structural review policy only. Run 'runevidence validate' separately.",
    ),
    (
        "matrix",
        lambda root, before, after: ["matrix", str(root)],
        "Recorded values only. Run 'runevidence validate' separately to check artifact evidence.",
    ),
    (
        "leaderboard",
        lambda root, before, after: [
            "leaderboard", str(root), "--metric", "test_accuracy", "--direction", "max"
        ],
        "Recorded values only. Run 'runevidence validate' separately before relying on artifact evidence.",
    ),
    (
        "run",
        lambda root, before, after: ["run", str(root), "--id", "run-tuned"],
        "Recorded associations only. Run 'runevidence validate' separately before trusting the evidence.",
    ),
    (
        "fingerprint",
        lambda root, before, after: ["fingerprint", str(root)],
        "Recorded assertions only, not artifact/file integrity. Run 'runevidence validate' separately.",
    ),
    (
        "fingerprint-compare",
        lambda root, before, after: ["fingerprint-compare", str(before), str(after)],
        "Equality of recorded manifest assertions under the same fingerprint v1 format only. "
        "No artifact contents were checked, and this is not scientific validation. "
        "Run 'runevidence validate' separately.",
    ),
]


@pytest.mark.parametrize(
    "name,args_fn,legacy_footer",
    FOOTER_COMMANDS,
    ids=[row[0] for row in FOOTER_COMMANDS],
)
def test_report_footers_change_only_the_command_token_and_json_is_identical(
    tmp_path, capsys, name, args_fn, legacy_footer
):
    root = tmp_path / "subject"
    before = tmp_path / "before"
    after = tmp_path / "after"
    shutil.copytree(EXAMPLE, root)
    shutil.copytree(EXAMPLE, before)
    shutil.copytree(EXAMPLE, after)
    args_from = lambda: args_fn(root, before, after)
    legacy_args = args_from()
    before_state = {
        "root": _state(root),
        "before": _state(before),
        "after": _state(after),
    }

    legacy_code, legacy_out, legacy_err = _call(experiment_main, legacy_args, capsys)
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", *legacy_args], capsys
    )
    assert flag_code == legacy_code
    assert legacy_err == flag_err == ""
    flagmark_footer = legacy_footer.replace(
        "runevidence validate", "flagmark experiment validate", 1
    )
    assert legacy_footer in legacy_out
    assert flagmark_footer in flag_out
    if name == "fingerprint-compare":
        expected_flag_out = legacy_out.replace(
            "Run 'runevidence validate' separately.",
            "Run 'flagmark experiment validate' separately.",
        )
    else:
        expected_flag_out = legacy_out.replace(legacy_footer, flagmark_footer, 1)
    assert flag_out == expected_flag_out
    assert before_state == {
        "root": _state(root),
        "before": _state(before),
        "after": _state(after),
    }

    json_args = [*legacy_args, "--json"]
    legacy_code, legacy_json, legacy_err = _call(experiment_main, json_args, capsys)
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", *json_args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err)
    assert flag_json == legacy_json
    json.loads(flag_json)


def test_fingerprint_compare_explain_text_and_json_notes(tmp_path, capsys):
    before = tmp_path / "before"
    after = tmp_path / "after"
    shutil.copytree(EXAMPLE, before)
    shutil.copytree(EXAMPLE, after)
    manifest = after / MANIFEST
    doc = json.loads(manifest.read_text(encoding="utf-8"))
    doc["project"]["description"] = "changed"
    manifest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")

    args = ["fingerprint-compare", str(before), str(after), "--explain"]
    legacy_code, legacy_out, legacy_err = _call(experiment_main, args, capsys)
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", *args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (1, "")
    assert legacy_out.count("Run 'runevidence validate' separately.") == 3
    assert flag_out == legacy_out.replace(
        "Run 'runevidence validate' separately.",
        "Run 'flagmark experiment validate' separately.",
    )
    assert "Relationship note content is redacted by default" in flag_out

    legacy_code, legacy_json, legacy_err = _call(
        experiment_main, [*args, "--json"], capsys
    )
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", *args, "--json"], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (1, "")
    assert flag_json == legacy_json
    payload = json.loads(flag_json)
    assert payload["comparison"]["note"].endswith(
        "Run 'runevidence validate' separately. Relationship note content is "
        "redacted by default; object IDs and paths may still be sensitive."
    )


# --- workspace parity ---------------------------------------------------------


@pytest.mark.parametrize(
    "args_fn",
    [
        lambda root: ["validate", str(root)],
        lambda root: ["validate", str(root), "--json"],
        lambda root: ["report", str(root)],
        lambda root: ["report", str(root), "--json"],
        lambda root: ["report", str(root), "--markdown"],
        lambda root: ["graph", str(root)],
        lambda root: ["runs", str(root)],
        lambda root: ["matrix", str(root), "--text"],
    ],
    ids=[
        "validate",
        "validate-json",
        "report",
        "report-json",
        "report-markdown",
        "graph",
        "runs",
        "matrix-text",
    ],
)
def test_workspace_output_stays_byte_identical(tmp_path, capsys, args_fn):
    root = tmp_path / "subject"
    shutil.copytree(WORKSPACE, root)
    args = args_fn(root)
    legacy_code, legacy_out, legacy_err = _call(workspace_main, args, capsys)
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["workspace", *args], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err)
    assert flag_out == legacy_out
    assert "flagmark workspace" not in flag_out
    assert "flagmark experiment" not in flag_out


# --- near-cap bounded formatters ---------------------------------------------


def test_bounded_coverage_formatter_near_cap_cuts_earlier_and_stays_capped(
    tmp_path, capsys
):
    from runevidence.cli import main as cli_main
    from runevidence.run_coverage import claim_coverage, format_claim_coverage

    root = (tmp_path / "subject").resolve()
    root.mkdir()
    manifest_path = root / MANIFEST
    doc_base = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "P"},
        "runs": [],
        "artifacts": [],
        "results": [],
        "evidence": [],
    }

    def render_length(text_lengths: list[int]) -> int:
        doc = dict(doc_base)
        doc["evidence"] = [
            {
                "id": f"c{i:02d}",
                "claim": "x" * text_lengths[i],
                "supports": [
                    f"u{i}_{j}_" + "y" * 140
                    for j in range(5)
                ],
                "contradicts": [],
            }
            for i in range(15)
        ]
        model = Manifest.model_validate(doc)
        data = claim_coverage(model, manifest_path=str(manifest_path))
        return len(format_claim_coverage(data))

    base_lengths = [1] * 15
    base_length = render_length(base_lengths)
    assert base_length < 16384
    remaining = 16384 - base_length
    assert 0 < remaining <= 15 * 255
    lengths = list(base_lengths)
    for index in range(15):
        add = min(255, remaining)
        lengths[index] += add
        remaining -= add
        if remaining == 0:
            break
    assert remaining == 0
    assert render_length(lengths) == 16384

    doc = dict(doc_base)
    doc["evidence"] = [
        {
            "id": f"c{i:02d}",
            "claim": "x" * lengths[i],
            "supports": [f"u{i}_{j}_" + "y" * 140 for j in range(5)],
            "contradicts": [],
        }
        for i in range(15)
    ]
    _write_manifest(root, doc)

    legacy_footer = (
        "Recorded assertions only. Run 'runevidence validate' separately before "
        "trusting evidence."
    )
    flag_footer = (
        "Recorded assertions only. Run 'flagmark experiment validate' separately "
        "before trusting evidence."
    )
    legacy_code, legacy_out, legacy_err = _call(
        cli_main, ["coverage", str(root)], capsys
    )
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "coverage", str(root)], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    legacy_body = legacy_out[:-1] if legacy_out.endswith("\n") else legacy_out
    flag_body = flag_out[:-1] if flag_out.endswith("\n") else flag_out
    assert len(legacy_body) == 16384
    assert legacy_body.endswith(legacy_footer)
    assert "text output truncated" not in legacy_body
    assert len(flag_body) <= 16384
    assert "text output truncated (use --json for complete recorded coverage)." in flag_body
    assert flag_body.endswith(flag_footer)
    marker = "\n... text output truncated (use --json for complete recorded coverage).\n"
    legacy_prefix, flag_prefix = legacy_body.rsplit(marker, 1)[0], flag_body.rsplit(marker, 1)[0]
    assert legacy_prefix.startswith(flag_prefix)
    assert len(legacy_prefix) > len(flag_prefix)

    legacy_code, legacy_json, legacy_err = _call(
        cli_main, ["coverage", str(root), "--json"], capsys
    )
    flag_code, flag_json, flag_err = _call(
        flagmark_main, ["experiment", "coverage", str(root), "--json"], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    assert flag_json == legacy_json


# --- rescan and directory authoring CLI pairs --------------------------------


def _tensorboard_available() -> bool:
    try:
        import runevidence_tensorboard.adapter  # noqa: F401
    except Exception:
        return False
    return True


def test_rescan_write_noop_and_recovery_lines_pair(tmp_path, capsys):
    if not _tensorboard_available():
        pytest.skip("install packages/runevidence-tensorboard to run tensorboard rescan tests")
    base = tmp_path / "base"
    base.mkdir()
    (base / "logs").mkdir()
    event1 = tb.records(
        tb.event(
            step=1,
            summary_bytes=tb.summary(tb.value(tag=b"loss", simple_value=1.0)),
        )
    )
    event2 = tb.records(
        tb.event(
            step=1,
            summary_bytes=tb.summary(tb.value(tag=b"acc", simple_value=0.9)),
        )
    )
    (base / "logs" / "events.out.tfevents.1").write_bytes(event1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert experiment_main(["init", str(base), "--adapter", "tensorboard"]) == 0

    subject = tmp_path / "subject"
    for side in ("legacy", "flagmark"):
        _rebuild(subject, lambda root: shutil.copytree(base, root))
        (subject / "logs" / "events.out.tfevents.2").write_bytes(event2)
        if side == "legacy":
            legacy_code, legacy_out, legacy_err = _call(
                experiment_main, ["rescan", str(subject)], capsys
            )
            legacy_state = _state(subject)
        else:
            flag_code, flag_out, flag_err = _call(
                flagmark_main, ["experiment", "rescan", str(subject)], capsys
            )
            flag_state = _state(subject)
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    assert legacy_state == flag_state
    assert f"Wrote {subject / MANIFEST}\nNext: runevidence validate {subject}\n" in legacy_out
    assert f"Wrote {subject / MANIFEST}\nNext: flagmark experiment validate {subject}\n" in flag_out
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {subject}\n",
        f"Next: flagmark experiment validate {subject}\n",
        1,
    )

    _rebuild(subject, lambda root: shutil.copytree(base, root))
    legacy_code, legacy_out, legacy_err = _call(
        experiment_main, ["rescan", str(subject)], capsys
    )
    _rebuild(subject, lambda root: shutil.copytree(base, root))
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "rescan", str(subject)], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    assert (
        "The manifest is unchanged and no backup was made\n"
        f"Next: runevidence validate {subject}\n" in legacy_out
    )
    assert (
        "The manifest is unchanged and no backup was made\n"
        f"Next: flagmark experiment validate {subject}\n" in flag_out
    )
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {subject}\n",
        f"Next: flagmark experiment validate {subject}\n",
        1,
    )

    _rebuild(subject, lambda root: shutil.copytree(base, root))
    (subject / "logs" / "events.out.tfevents.1").unlink()
    legacy_code, legacy_out, legacy_err = _call(
        experiment_main, ["rescan", str(subject)], capsys
    )
    _rebuild(subject, lambda root: shutil.copytree(base, root))
    (subject / "logs" / "events.out.tfevents.1").unlink()
    flag_code, flag_out, flag_err = _call(
        flagmark_main, ["experiment", "rescan", str(subject)], capsys
    )
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    recovery = (
        "Next: if a file was renamed, retarget any claim that cites the old "
        "result with evidence edit, then remove the old artifact with "
        "artifact remove --with-results. If it was deleted, remove the old "
        "artifact the same way."
    )
    assert recovery in legacy_out and recovery in flag_out
    assert "flagmark experiment evidence edit" not in flag_out
    assert flag_out == legacy_out.replace(
        f"Next: runevidence validate {subject}\n",
        f"Next: flagmark experiment validate {subject}\n",
        1,
    )


def test_directory_authoring_next_line_pair(tmp_path, capsys):
    if os.name != "posix" or not sys.platform.startswith("linux"):
        pytest.skip("directory authoring is Linux/ext4 only")
    fcntl = pytest.importorskip("fcntl")
    from runevidence import directory_publication as dp
    import runevidence.directory_scanner as ds

    probe = tmp_path / "fs-probe"
    probe.mkdir()
    try:
        parts = ds._root_components(str(probe))
        table = dp._mount_table()
        _roots, mount = ds._preflight_mounts(parts, dp._release_policy(), table)
        fstype = mount.fstype
    except Exception:
        fstype = "unknown"
    if fstype != "ext4":
        pytest.skip(f"host temp is {fstype!r}, not ext4: real-write evidence missing")
    fd = os.open(probe, os.O_RDONLY)
    try:
        try:
            fcntl.ioctl(fd, dp._FS_IOC_GETFLAGS, b"\0" * 8)
        except OSError:
            pytest.skip("FS_IOC_GETFLAGS unavailable: metadata preflight evidence missing")
    finally:
        os.close(fd)

    subject = tmp_path / "subject"
    for side in ("legacy", "flagmark"):
        _rebuild(subject, lambda root: root.mkdir(parents=True))
        (subject / "data").mkdir()
        (subject / "data" / "a.txt").write_bytes(b"hello\n")
        doc = {
            "project": {"id": "demo", "name": "Demo"},
            "schema_version": "0.1",
            "runs": [],
            "artifacts": [],
            "results": [],
            "evidence": [],
        }
        (subject / MANIFEST).write_bytes(
            (json.dumps(doc, indent=2) + "\n").encode("utf-8")
        )
        args = [
            "add", str(subject), str(subject / "data"), "--directory", "--id", "data"
        ]
        if side == "legacy":
            legacy_code, legacy_out, legacy_err = _call(experiment_main, args, capsys)
            legacy_state = _state(subject)
        else:
            flag_code, flag_out, flag_err = _call(
                flagmark_main, ["experiment", *args], capsys
            )
            flag_state = _state(subject)
    assert (legacy_code, legacy_err) == (flag_code, flag_err) == (0, "")
    assert legacy_state == flag_state
    legacy_next = f"Next: runevidence validate {subject} --directory-artifacts\n"
    flag_next = f"Next: flagmark experiment validate {subject} --directory-artifacts\n"
    assert legacy_next in legacy_out
    assert flag_next in flag_out
    assert flag_out == legacy_out.replace(legacy_next, flag_next, 1)
