"""Transactional additive batch authoring for one existing manifest.

A batch is one small JSON document naming new runs, existing-file artifacts,
results, evidence claims and relationships. Nothing is written unless the whole
intended manifest validates, every artifact is read through the protected
reader, every JSON-pointer locator resolves to its recorded scalar value, and
all references and link kinds are valid. Existing entries are never edited or
removed. Repeating the exact same batch is a no-op; conflicting IDs are
refused rather than overwritten.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from . import authoring
from .checks.csv import CsvProfile, CsvProfileError
from .checks.files import _is_absolute, _read_snapshot_parts, _targeted_parts
from .checks.results import (
    MAX_JSON_BYTES,
    _MISSING,
    _LocatorValues,
    resolve_pointer,
    select_csv_cell,
    select_jsonl_value,
    values_match,
)
from .locator_profiles import (
    ProfileError,
    compare_values,
    display_locator,
    parse_json_document,
)
from .manifest import LoadedManifest, artifact_to_dict, dump_raw, validate_manifest
from .models import (
    Artifact,
    CsvCellLocator,
    ID_PATTERN,
    JsonlLocator,
    is_excluded_at_discovery,
)

BATCH_FORMAT = "runevidence-author-batch-v1"
MAX_BATCH_FILE_BYTES = 4 * 1024 * 1024
MAX_BATCH_ENTRIES = 10_000

SECTIONS = ("runs", "artifacts", "results", "evidence", "relationships")
_ALLOWED_TOP = {"format", *SECTIONS}
_RUN_KEYS = {
    "id", "name", "started_at", "params", "metadata", "conditions",
    "role", "analysis_summary", "provenance_pins",
}
_RUN_SHORTHAND = {"role", "analysis_summary", "provenance_pins"}
_ARTIFACT_KEYS = {"id", "path", "kind", "run_id", "metadata"}
_RESULT_KEYS = {
    "id", "run_id", "name", "value", "artifact_id", "locator",
    "metadata", "metric_definition",
}
_EVIDENCE_KEYS = {"id", "claim", "supports", "contradicts", "source", "metadata"}
_RELATIONSHIP_KEYS = {"source", "target", "type", "note"}
_ANALYSIS_SUMMARY_KEYS = {"source_artifacts", "contributing_runs", "notes"}
_PROVENANCE_PIN_KEYS = {"name", "sha256", "artifact_id", "notes"}
_SAFE_ID_MAX_LENGTH = 64
_REDACTED_ID = "'<redacted-id>'"


def _safe_id(value: object) -> str:
    if (
        isinstance(value, str)
        and len(value) <= _SAFE_ID_MAX_LENGTH
        and re.fullmatch(ID_PATTERN, value) is not None
        and "/" not in value
    ):
        return repr(value)
    return _REDACTED_ID


def _batch_artifact_validation_message(ident: object) -> str:
    if not isinstance(ident, str) or re.fullmatch(ID_PATTERN, ident) is None:
        return (
            "the batch artifact is invalid: the artifact ID must match "
            f"{ID_PATTERN!r}"
        )
    return "the batch artifact is invalid"


class BatchAuthoringError(ValueError):
    """The batch cannot be applied as asked; nothing was written."""


def _unsupported_locator_message(where: str) -> str:
    return (
        f"{where}.locator uses an unsupported locator kind; batch authoring "
        "accepts a JSON-pointer string locator, a jsonl locator object "
        "(schema 0.3 or later), a csv-cell locator object (schema 0.4 or "
        "later), or null."
    )


def _jsonl_locator_shape_message(where: str, exc: ValidationError) -> str:
    """Map pydantic locator errors to fixed safe field or shape messages."""
    errors = exc.errors()
    types = {error.get("type") for error in errors}
    if "extra_forbidden" in types or "missing" in types:
        return (
            f"{where}.locator must be a jsonl locator object with exactly the "
            "keys kind, line and pointer"
        )
    fields = {
        error["loc"][-1]
        for error in errors
        if isinstance(error.get("loc"), tuple) and error["loc"]
    }
    if "line" in fields:
        return f"{where}.locator.line must be an integer from 1 to 9223372036854775807"
    if "pointer" in fields:
        return (
            f"{where}.locator.pointer must be a JSON Pointer string (empty or "
            "starting with '/', with ~0/~1 escapes only)"
        )
    return (
        f"{where}.locator must be a jsonl locator object with exactly the keys "
        "kind, line and pointer"
    )


def _csv_cell_locator_shape_message(where: str, exc: ValidationError) -> str:
    """Map pydantic csv-cell locator errors to fixed safe messages."""
    errors = exc.errors()
    types = {error.get("type") for error in errors}
    if "extra_forbidden" in types or "missing" in types:
        return (
            f"{where}.locator must be a csv-cell locator object with exactly "
            "the keys kind, row, column and header"
        )
    fields = {
        error["loc"][-1]
        for error in errors
        if isinstance(error.get("loc"), tuple) and error["loc"]
    }
    if "row" in fields:
        return f"{where}.locator.row must be an integer from 1 to 9223372036854775807"
    if "column" in fields:
        return f"{where}.locator.column must be an integer from 1 to 9223372036854775807"
    if "header" in fields:
        return (
            f"{where}.locator.header must be a non-empty UTF-8 string of at "
            "most 65536 code points"
        )
    return (
        f"{where}.locator must be a csv-cell locator object with exactly the "
        "keys kind, row, column and header"
    )


def _structured_locator(
    entry: dict[str, Any],
) -> Optional[JsonlLocator | CsvCellLocator]:
    locator = entry.get("locator")
    if not isinstance(locator, dict):
        return None
    if locator.get("kind") == "jsonl":
        return JsonlLocator.model_validate(locator)
    if locator.get("kind") == "csv-cell":
        return CsvCellLocator.model_validate(locator)
    return None


def _structured_source_state_error(
    result_id: str, display: str, artifact_id: str, state: str
) -> BatchAuthoringError:
    return BatchAuthoringError(
        f"result {result_id} locator {display} source artifact {artifact_id} "
        f"could not be used ({state})"
    )


def _ownership_conflict_message(
    result_id: Any, run_id: Any, artifact_id: Any, artifact_run_id: Any,
    *, structured: bool,
) -> str:
    if structured:
        return (
            f"result {_safe_id(result_id)} run_id {_safe_id(run_id)} conflicts "
            f"with artifact {_safe_id(artifact_id)} run_id "
            f"{_safe_id(artifact_run_id)}"
        )
    return (
        f"result {result_id!r} run_id {run_id!r} conflicts with artifact "
        f"{artifact_id!r} run_id {artifact_run_id!r}"
    )


@dataclass
class BatchPlan:
    raw: dict[str, Any]
    changed: dict[str, int] = field(default_factory=dict)
    unchanged: dict[str, int] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)

    @property
    def total_changed(self) -> int:
        return sum(self.changed.values())

    @property
    def total_unchanged(self) -> int:
        return sum(self.unchanged.values())


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def read_batch_file(path: Path) -> dict[str, Any]:
    """Read one bounded UTF-8 batch JSON object with duplicate-key refusal."""
    try:
        info = path.stat()
    except OSError as exc:
        raise BatchAuthoringError(f"cannot read {path}: {exc}") from None
    if not stat.S_ISREG(info.st_mode):
        raise BatchAuthoringError(f"cannot read {path}: not a regular file")
    if info.st_size > MAX_BATCH_FILE_BYTES:
        raise BatchAuthoringError(
            f"cannot read {path}: batch file is larger than the "
            f"{MAX_BATCH_FILE_BYTES}-byte limit"
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BatchAuthoringError(f"cannot read {path}: {exc}") from None
    if len(data) > MAX_BATCH_FILE_BYTES:
        raise BatchAuthoringError(
            f"cannot read {path}: batch file is larger than the "
            f"{MAX_BATCH_FILE_BYTES}-byte limit"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BatchAuthoringError(f"cannot read {path}: {exc}") from None
    def reject_constant(token: str) -> None:
        raise ValueError(f"non-finite JSON number {token!r} is not accepted")

    try:
        parsed = json.loads(
            text, object_pairs_hook=_unique_object, parse_constant=reject_constant
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise BatchAuthoringError(f"cannot read {path}: {exc}") from None
    if not isinstance(parsed, dict):
        raise BatchAuthoringError("the batch file must contain one JSON object")
    try:
        _reject_nonfinite(parsed, "batch")
        json.dumps(parsed, ensure_ascii=False).encode("utf-8")
    except BatchAuthoringError:
        raise
    except RecursionError:
        raise BatchAuthoringError(
            "the batch file is nested too deeply to process safely"
        ) from None
    except (UnicodeEncodeError, TypeError, ValueError):
        raise BatchAuthoringError(
            "the batch file contains text that cannot be encoded as UTF-8"
        ) from None
    return parsed


def _reject_nonfinite(value: Any, where: str) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise BatchAuthoringError(f"{where} contains a non-finite number")
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_nonfinite(item, f"{where}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_nonfinite(item, f"{where}[{index}]")


def _sort_nested(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sort_nested(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_sort_nested(item) for item in value]
    return value


def _require_dict(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BatchAuthoringError(f"{where} must be a JSON object")
    return value


def _check_keys(entry: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(entry) - allowed)
    if unknown:
        listed = ", ".join(repr(key) for key in unknown)
        raise BatchAuthoringError(f"{where} has unknown key(s): {listed}")


def _text(entry: dict[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BatchAuthoringError(f"{where} needs a non-empty string {key!r}")
    return value


def _optional_text(entry: dict[str, Any], key: str, where: str) -> Optional[str]:
    if key not in entry or entry[key] is None:
        return None
    value = entry[key]
    if not isinstance(value, str) or not value.strip():
        raise BatchAuthoringError(f"{where} needs {key!r} to be a non-empty string or null")
    return value


def _optional_dict(entry: dict[str, Any], key: str, where: str) -> dict[str, Any]:
    if key not in entry:
        return {}
    value = entry[key]
    if not isinstance(value, dict):
        raise BatchAuthoringError(f"{where} needs {key!r} to be an object")
    return copy.deepcopy(value)


def _string_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list):
        raise BatchAuthoringError(f"{where} must be a list of IDs")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise BatchAuthoringError(f"{where} must contain non-empty string IDs")
        result.append(item)
    return result


def _validate_analysis_summary(value: Any, where: str) -> dict[str, Any]:
    summary = _require_dict(value, f"{where}.analysis_summary")
    _check_keys(summary, _ANALYSIS_SUMMARY_KEYS, f"{where}.analysis_summary")
    out: dict[str, Any] = {}
    for key in ("source_artifacts", "contributing_runs"):
        if key in summary:
            out[key] = _string_list(summary[key], f"{where}.analysis_summary.{key}")
    if "notes" in summary:
        if not isinstance(summary["notes"], str):
            raise BatchAuthoringError(f"{where}.analysis_summary.notes must be a string")
        out["notes"] = summary["notes"]
    return out


def _validate_provenance_pins(value: Any, where: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise BatchAuthoringError(f"{where}.provenance_pins must be a list")
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(value):
        pin_where = f"{where}.provenance_pins[{index}]"
        pin = _require_dict(raw, pin_where)
        _check_keys(pin, _PROVENANCE_PIN_KEYS, pin_where)
        name = _text(pin, "name", pin_where)
        sha = _text(pin, "sha256", pin_where)
        if len(sha) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in sha):
            raise BatchAuthoringError(f"{pin_where}.sha256 must be 64 hex characters")
        entry: dict[str, Any] = {"name": name, "sha256": sha.lower()}
        if "artifact_id" in pin:
            entry["artifact_id"] = _text(pin, "artifact_id", pin_where)
        if "notes" in pin:
            if not isinstance(pin["notes"], str):
                raise BatchAuthoringError(f"{pin_where}.notes must be a string")
            entry["notes"] = pin["notes"]
        out.append(entry)
    return out


def _normalise_run(raw: dict[str, Any], where: str) -> dict[str, Any]:
    _check_keys(raw, _RUN_KEYS, where)
    run_id = _text(raw, "id", where)
    metadata_given = "metadata" in raw
    metadata = _optional_dict(raw, "metadata", where)
    shorthand_seen = False
    if "role" in raw:
        shorthand_seen = True
        role = _text(raw, "role", where)
        if "role" in metadata and metadata["role"] != role:
            raise BatchAuthoringError(f"{where} metadata.role conflicts with shorthand role")
        metadata["role"] = role
    if "analysis_summary" in raw:
        shorthand_seen = True
        summary = _validate_analysis_summary(raw["analysis_summary"], where)
        if "analysis_summary" in metadata and metadata["analysis_summary"] != summary:
            raise BatchAuthoringError(
                f"{where} metadata.analysis_summary conflicts with shorthand analysis_summary"
            )
        metadata["analysis_summary"] = summary
    if "provenance_pins" in raw:
        shorthand_seen = True
        pins = _validate_provenance_pins(raw["provenance_pins"], where)
        if "provenance_pins" in metadata and metadata["provenance_pins"] != pins:
            raise BatchAuthoringError(
                f"{where} metadata.provenance_pins conflicts with shorthand provenance_pins"
            )
        metadata["provenance_pins"] = pins
    if metadata_given and "role" in metadata:
        if not isinstance(metadata["role"], str) or not metadata["role"].strip():
            raise BatchAuthoringError(f"{where} metadata.role must be a non-empty string")
    if metadata_given and "analysis_summary" in metadata:
        metadata["analysis_summary"] = _validate_analysis_summary(
            metadata["analysis_summary"], where
        )
    if metadata_given and "provenance_pins" in metadata:
        metadata["provenance_pins"] = _validate_provenance_pins(
            metadata["provenance_pins"], where
        )
    entry: dict[str, Any] = {"id": run_id}
    for key in ("name", "started_at", "params", "conditions"):
        if key in raw:
            entry[key] = _sort_nested(copy.deepcopy(raw[key]))
    if metadata_given or shorthand_seen:
        entry["metadata"] = _sort_nested(metadata)
    return entry


def _normalise_result(
    raw: dict[str, Any], where: str, schema_version: str
) -> dict[str, Any]:
    _check_keys(raw, _RESULT_KEYS, where)
    _text(raw, "id", where)
    _text(raw, "run_id", where)
    _text(raw, "name", where)
    entry: dict[str, Any] = {}
    for key in ("id", "run_id", "name", "value", "artifact_id", "locator",
                "metadata", "metric_definition"):
        if key in raw:
            value = copy.deepcopy(raw[key])
            if key in ("metadata", "metric_definition", "value"):
                value = _sort_nested(value)
            entry[key] = value
    if "artifact_id" in entry:
        _text(entry, "artifact_id", where)
    if "locator" in entry and entry["locator"] is not None:
        locator = entry["locator"]
        if isinstance(locator, str):
            pointer = locator
            if pointer != "" and not pointer.startswith("/"):
                raise BatchAuthoringError(
                    f"{where} locator {pointer!r} is not a JSON Pointer (it must be empty or start with '/')"
                )
        elif isinstance(locator, dict):
            kind = locator.get("kind")
            if kind == "jsonl":
                hint = authoring._locator_schema_hint(
                    "jsonl", schema_version, where=where
                )
                if hint is not None:
                    raise BatchAuthoringError(hint)
                try:
                    model = JsonlLocator.model_validate(locator)
                except ValidationError as exc:
                    raise BatchAuthoringError(
                        _jsonl_locator_shape_message(where, exc)
                    ) from None
                entry["locator"] = _sort_nested(model.model_dump(mode="json"))
                value = entry.get("value")
                if value is not None and not (
                    type(value) in (str, bool, int, float)
                    and not (type(value) is float and not math.isfinite(value))
                ):
                    raise BatchAuthoringError(
                        f"{where}.value is not a supported scalar for this locator kind"
                    )
            elif kind == "csv-cell":
                hint = authoring._locator_schema_hint(
                    "csv-cell", schema_version, where=where
                )
                if hint is not None:
                    raise BatchAuthoringError(hint)
                try:
                    model = CsvCellLocator.model_validate(locator)
                except ValidationError as exc:
                    raise BatchAuthoringError(
                        _csv_cell_locator_shape_message(where, exc)
                    ) from None
                entry["locator"] = _sort_nested(model.model_dump(mode="json"))
                if "value" not in entry or type(entry["value"]) is bool or (
                    type(entry["value"]) not in (int, float)
                ) or (
                    type(entry["value"]) is float
                    and not math.isfinite(entry["value"])
                ):
                    raise BatchAuthoringError(
                        f"{where}.value is not a supported scalar for this locator kind"
                    )
            else:
                raise BatchAuthoringError(_unsupported_locator_message(where))
        else:
            raise BatchAuthoringError(_unsupported_locator_message(where))
    if "metadata" in entry and not isinstance(entry["metadata"], dict):
        raise BatchAuthoringError(f"{where} needs 'metadata' to be an object")
    return entry


def _normalise_evidence(raw: dict[str, Any], where: str) -> dict[str, Any]:
    _check_keys(raw, _EVIDENCE_KEYS, where)
    _text(raw, "id", where)
    _text(raw, "claim", where)
    entry: dict[str, Any] = {"id": raw["id"], "claim": raw["claim"]}
    for key in ("supports", "contradicts"):
        if key in raw:
            entry[key] = _string_list(raw[key], f"{where}.{key}")
    if "source" in raw:
        if raw["source"] is not None and not isinstance(raw["source"], str):
            raise BatchAuthoringError(f"{where}.source must be a string or null")
        entry["source"] = raw["source"]
    if "metadata" in raw:
        if not isinstance(raw["metadata"], dict):
            raise BatchAuthoringError(f"{where} needs 'metadata' to be an object")
        entry["metadata"] = _sort_nested(copy.deepcopy(raw["metadata"]))
    return entry


def _normalise_relationship(raw: dict[str, Any], where: str) -> dict[str, Any]:
    _check_keys(raw, _RELATIONSHIP_KEYS, where)
    _text(raw, "source", where)
    _text(raw, "target", where)
    _text(raw, "type", where)
    entry: dict[str, Any] = {
        "source": raw["source"],
        "target": raw["target"],
        "type": raw["type"],
    }
    if "note" in raw:
        if raw["note"] is not None and not isinstance(raw["note"], str):
            raise BatchAuthoringError(f"{where}.note must be a string or null")
        entry["note"] = raw["note"]
    return entry


def _norm_existing_path(value: str) -> str:
    out = value.replace("\\", "/")
    while out.startswith("./"):
        out = out[2:]
    return out


def _artifact_error(artifact_id: str, state: str, path: str) -> BatchAuthoringError:
    if state == "missing":
        return BatchAuthoringError(f"artifact {artifact_id!r} path {path!r} does not exist")
    if state == "refused-path":
        return BatchAuthoringError(
            f"artifact {artifact_id!r} path {path!r} is not a safe manifest-relative path"
        )
    if state == "over-cap":
        return BatchAuthoringError(
            f"artifact {artifact_id!r} path {path!r} exceeds the 50 MiB batch artifact limit"
        )
    if state == "escapes-root":
        return BatchAuthoringError(
            f"artifact {artifact_id!r} path {path!r} resolves outside the experiment folder"
        )
    if state == "symlinked-parent":
        return BatchAuthoringError(
            f"artifact {artifact_id!r} path {path!r} uses a symbolic-link parent directory"
        )
    return BatchAuthoringError(
        f"artifact {artifact_id!r} path {path!r} could not be read safely ({state})"
    )


def _read_artifact(root: Path, path: str, artifact_id: str, *, cap: int):
    parts, state = _targeted_parts(root, path)
    if state != "ok":
        raise _artifact_error(artifact_id, state, path)
    read = _read_snapshot_parts(root, parts, cap=cap)
    if read.state != "ok" or read.snapshot is None or read.snapshot.data is None:
        raise _artifact_error(artifact_id, read.state, path)
    return parts, read.snapshot


def _validate_run_metadata(
    metadata: dict[str, Any], where: str,
    final_artifacts: set[str], final_runs: set[str],
) -> None:
    if "role" in metadata:
        if not isinstance(metadata["role"], str) or not metadata["role"].strip():
            raise BatchAuthoringError(f"{where} metadata.role must be a non-empty string")
    summary = metadata.get("analysis_summary")
    if summary is not None:
        summary = _require_dict(summary, f"{where} metadata.analysis_summary")
        _check_keys(summary, _ANALYSIS_SUMMARY_KEYS, f"{where} metadata.analysis_summary")
        for key, known, label in (
            ("source_artifacts", final_artifacts, "artifact"),
            ("contributing_runs", final_runs, "run"),
        ):
            if key in summary:
                for ident in _string_list(summary[key], f"{where} metadata.analysis_summary.{key}"):
                    if ident not in known:
                        raise BatchAuthoringError(
                            f"{where} metadata.analysis_summary.{key} names {ident!r}, "
                            f"which is not a {label} in the final manifest"
                        )
        if "notes" in summary and not isinstance(summary["notes"], str):
            raise BatchAuthoringError(f"{where} metadata.analysis_summary.notes must be a string")
    pins = metadata.get("provenance_pins")
    if pins is not None:
        for index, pin in enumerate(_validate_provenance_pins(pins, f"{where} metadata")):
            artifact_id = pin.get("artifact_id")
            if artifact_id is not None and artifact_id not in final_artifacts:
                raise BatchAuthoringError(
                    f"{where} metadata.provenance_pins[{index}].artifact_id names "
                    f"{artifact_id!r}, which is not an artifact in the final manifest"
                )


def _validate_locator(
    result: dict[str, Any],
    artifact: dict[str, Any],
    artifact_bytes: bytes | bytearray,
    root: Path,
    *,
    structured_locator: Optional[JsonlLocator | CsvCellLocator] = None,
    structured_lines: Optional[dict[str, set[int]]] = None,
    structured_rows: Optional[dict[str, set[int]]] = None,
    locator_values_cache: Optional[dict[str, _LocatorValues]] = None,
    csv_profiles: Optional[dict[str, CsvProfile | None]] = None,
) -> None:
    locator = result.get("locator")
    if locator is None:
        return
    artifact_id = artifact["id"]
    path = artifact["path"]
    if structured_locator is not None:
        result_id = _safe_id(result["id"])
        safe_artifact_id = _safe_id(artifact_id)
        display = display_locator(structured_locator)
        extension = path.replace("\\", "/").lower()
        if isinstance(structured_locator, JsonlLocator):
            if not extension.endswith(".jsonl"):
                raise BatchAuthoringError(
                    f"result {result_id} locator {display} needs a .jsonl artifact "
                    f"(artifact {safe_artifact_id})"
                )
            assert artifact_bytes is not None
            assert structured_lines is not None and locator_values_cache is not None
            values = locator_values_cache.get(artifact_id)
            if values is None:
                values = _LocatorValues(artifact_bytes)
                lines = structured_lines.get(artifact_id)
                if lines:
                    values.request_lines(lines)
                locator_values_cache[artifact_id] = values
            actual, failure = select_jsonl_value(structured_locator, values)
            if failure == "profile":
                raise BatchAuthoringError(
                    f"result {result_id} locator {display} could not be read under "
                    f"the strict profile in source artifact {safe_artifact_id}"
                )
            if failure in ("not_selectable", "not_found"):
                raise BatchAuthoringError(
                    f"result {result_id} locator {display} was not found in source "
                    f"artifact {safe_artifact_id}"
                )
            if failure == "unsupported_value":
                raise BatchAuthoringError(
                    f"result {result_id} locator {display} selects an unsupported "
                    f"value in source artifact {safe_artifact_id}"
                )
            recorded = result.get("value")
            if not compare_values(recorded, actual):
                raise BatchAuthoringError(
                    f"result {result_id} locator {display} does not match the "
                    f"recorded value in source artifact {safe_artifact_id}"
                )
            return
        if not extension.endswith(".csv"):
            raise BatchAuthoringError(
                f"result {result_id} locator {display} needs a .csv artifact "
                f"(artifact {safe_artifact_id})"
            )
        assert artifact_bytes is not None
        assert structured_rows is not None and csv_profiles is not None
        if artifact_id not in csv_profiles:
            try:
                csv_profiles[artifact_id] = CsvProfile(
                    artifact_bytes, rows=structured_rows.get(artifact_id)
                )
            except CsvProfileError:
                csv_profiles[artifact_id] = None
        profile = csv_profiles[artifact_id]
        actual, failure = select_csv_cell(structured_locator, profile)
        if failure == "profile":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} could not be read under "
                f"the strict profile in source artifact {safe_artifact_id}"
            )
        if failure == "not_found":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} was not found in source "
                f"artifact {safe_artifact_id}"
            )
        if failure == "not_selectable":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} was not selectable in "
                f"source artifact {safe_artifact_id}"
            )
        if failure == "header_mismatch":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} selected header does not "
                f"match the header at this column in source artifact "
                f"{safe_artifact_id}"
            )
        if failure == "not_numeric":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} selected cell is not a "
                f"number under the csv-cell profile in source artifact "
                f"{safe_artifact_id}"
            )
        if failure == "unsupported_value":
            raise BatchAuthoringError(
                f"result {result_id} locator {display} selects an unsupported "
                f"value in source artifact {safe_artifact_id}"
            )
        recorded = result.get("value")
        if not compare_values(recorded, actual):
            raise BatchAuthoringError(
                f"result {result_id} locator {display} does not match the "
                f"recorded value in source artifact {safe_artifact_id}"
            )
        return
    if not path.replace("\\", "/").lower().endswith(".json"):
        raise BatchAuthoringError(
            f"result {result['id']!r} uses a JSON-pointer locator on non-JSON artifact {path!r}"
        )
    try:
        document = parse_json_document(artifact_bytes)
    except (ProfileError, ValueError, RecursionError, UnicodeDecodeError) as exc:
        raise BatchAuthoringError(
            f"result {result['id']!r} cannot read JSON artifact {path!r}: {exc}"
        ) from None
    actual = resolve_pointer(document, locator)
    if actual is _MISSING:
        raise BatchAuthoringError(
            f"result {result['id']!r} locator {locator!r} was not found in artifact {path!r}"
        )
    if isinstance(actual, (dict, list)):
        raise BatchAuthoringError(
            f"result {result['id']!r} locator {locator!r} in artifact {path!r} "
            "does not resolve to a single scalar"
        )
    recorded = result.get("value")
    if not values_match(recorded, actual):
        raise BatchAuthoringError(
            f"result {result['id']!r} records {recorded!r} but artifact {path!r} "
            f"at locator {locator!r} contains {actual!r}"
        )


def _cached_existing_read(
    artifact: dict[str, Any],
    existing_reads: dict[str, tuple[str, Any]],
    root: Path,
) -> tuple[str, Any]:
    artifact_id = artifact["id"]
    cached = existing_reads.get(artifact_id)
    if cached is not None:
        return cached
    parts, targeted_state = _targeted_parts(root, artifact["path"])
    read = _read_snapshot_parts(root, parts, cap=MAX_JSON_BYTES)
    loaded = (targeted_state, read)
    existing_reads[artifact_id] = loaded
    return loaded


def _result_artifact_source(
    entry: dict[str, Any],
    artifact_entries: dict[str, dict[str, Any]],
    artifact_bytes: dict[str, bytes | bytearray],
    existing_artifacts: dict[str, dict[str, Any]],
    root: Path,
    existing_reads: dict[str, tuple[str, Any]],
    structured_locator: Optional[JsonlLocator | CsvCellLocator],
) -> tuple[dict[str, Any], Optional[bytes | bytearray]]:
    artifact_id = entry["artifact_id"]
    locator = entry.get("locator")
    if artifact_id in artifact_entries:
        artifact = artifact_entries[artifact_id]
        data = artifact_bytes.get(artifact_id) if locator is not None else None
        if locator is not None and data is None:
            if structured_locator is not None:
                raise BatchAuthoringError(
                    f"result {_safe_id(entry['id'])} locator source bytes are unavailable"
                )
            raise BatchAuthoringError(
                f"result {entry['id']!r} locator source bytes are unavailable"
            )
        return artifact, data
    artifact = existing_artifacts[artifact_id]
    if structured_locator is not None:
        result_id = _safe_id(entry["id"])
        safe_artifact_id = _safe_id(artifact_id)
        display = display_locator(structured_locator)
        if artifact.get("artifact_type") == "directory":
            raise _structured_source_state_error(
                result_id, display, safe_artifact_id, "directory"
            )
        if artifact.get("volatile") is True:
            raise _structured_source_state_error(
                result_id, display, safe_artifact_id, "volatile"
            )
        if locator is not None and artifact.get("sha256") is None:
            raise BatchAuthoringError(
                f"artifact {safe_artifact_id} has no recorded sha256; a locator "
                "needs a recorded digest to verify its value"
            )
        targeted_state, read = _cached_existing_read(artifact, existing_reads, root)
        state = targeted_state if targeted_state != "ok" else read.state
        if (
            state != "ok"
            or read.snapshot is None
            or read.snapshot.data is None
        ):
            raise _structured_source_state_error(
                result_id, display, safe_artifact_id, state
            )
        if read.snapshot.digest != artifact["sha256"]:
            raise BatchAuthoringError(
                f"artifact {safe_artifact_id} bytes do not match its recorded "
                "sha256; run rehash or restore it before adding results"
            )
        return artifact, read.snapshot.data
    if locator is not None and artifact.get("sha256") is None:
        raise BatchAuthoringError(
            f"artifact {artifact_id!r} has no recorded sha256; a locator needs "
            "a recorded digest to verify its value"
        )
    _targeted_state, read = _cached_existing_read(artifact, existing_reads, root)
    if read.state != "ok" or read.snapshot is None or read.snapshot.data is None:
        raise _artifact_error(artifact_id, read.state, artifact["path"])
    if artifact.get("sha256") is not None and not artifact.get("volatile"):
        if read.snapshot.digest != artifact["sha256"]:
            raise BatchAuthoringError(
                f"artifact {artifact_id!r} bytes do not match its recorded sha256; "
                "run rehash or restore it before adding results"
            )
    data = read.snapshot.data if locator is not None else None
    return artifact, data


def _find_existing(raw: dict[str, Any], section: str, entry_id: str) -> Optional[dict[str, Any]]:
    for entry in raw.get(section, []):
        if entry.get("id") == entry_id:
            return entry
    return None


def _strict_equal(left: Any, right: Any) -> bool:
    """JSON equality that does not treat booleans as numbers (True == 1)."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _strict_equal(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _strict_equal(a, b) for a, b in zip(left, right)
        )
    return left == right


def _section_ids(raw: dict[str, Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    project = raw.get("project")
    if isinstance(project, dict) and isinstance(project.get("id"), str):
        found[project["id"]] = "project"
    for section in ("runs", "artifacts", "results", "evidence"):
        for entry in raw.get(section, []):
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                found[entry["id"]] = section
    return found


_CSV_CELL_MANIFEST_CAP_MESSAGE = (
    "the resulting manifest would exceed the csv-cell verification limit "
    "(10,000 entries or 16 MiB of header metadata)"
)


def _candidate_manifest_cap_error(
    manifest: Any, new_results: list[dict[str, Any]]
) -> Optional[str]:
    """Pre-write candidate-manifest cap check scoped to added structured kinds.

    Only a batch that adds at least one new csv-cell result triggers the
    csv-cell manifest cap refusal, so a pointer-only or jsonl-only batch on an
    already-capped manifest keeps its existing behaviour.
    """
    added_kinds = {
        entry["locator"].get("kind")
        for entry in new_results
        if isinstance(entry.get("locator"), dict)
    }
    if "csv-cell" not in added_kinds:
        return None
    from .checks import _csv_cell_cap

    capped, _ = _csv_cell_cap(manifest)
    return _CSV_CELL_MANIFEST_CAP_MESSAGE if capped else None


def plan_batch(
    loaded: LoadedManifest, raw: dict[str, Any], payload: dict[str, Any],
) -> BatchPlan:
    """Validate and plan a whole additive batch against ``raw`` without writing."""
    try:
        return _plan_batch(loaded, raw, payload)
    except RecursionError:
        raise BatchAuthoringError(
            "the batch file is nested too deeply to process safely"
        ) from None


def _plan_batch(
    loaded: LoadedManifest, raw: dict[str, Any], payload: dict[str, Any],
) -> BatchPlan:
    if not isinstance(payload, dict):
        raise BatchAuthoringError("the batch file must contain one JSON object")
    _check_keys(payload, _ALLOWED_TOP, "the batch file")
    if "format" in payload and payload["format"] != BATCH_FORMAT:
        raise BatchAuthoringError(
            f"batch format must be {BATCH_FORMAT!r}, got {payload['format']!r}"
        )
    sections: dict[str, list[dict[str, Any]]] = {}
    total = 0
    for section in SECTIONS:
        if section not in payload:
            sections[section] = []
            continue
        value = payload[section]
        if not isinstance(value, list):
            raise BatchAuthoringError(f"batch section {section!r} must be a list")
        entries: list[dict[str, Any]] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                raise BatchAuthoringError(f"{section}[{index}] must be a JSON object")
            entries.append(item)
        total += len(entries)
        if total > MAX_BATCH_ENTRIES:
            raise BatchAuthoringError(
                f"batch has more than the {MAX_BATCH_ENTRIES}-entry limit"
            )
        sections[section] = entries
    if total == 0:
        raise BatchAuthoringError("batch contains no entries to add")

    existing_ids = _section_ids(raw)
    seen_batch: dict[str, str] = {}
    normalised: dict[str, list[dict[str, Any]]] = {
        "runs": [], "artifacts": [], "results": [], "evidence": [],
    }
    relationships: list[dict[str, Any]] = []

    for section, entries in sections.items():
        for index, entry in enumerate(entries):
            where = f"{section}[{index}]"
            if section == "runs":
                norm = _normalise_run(entry, where)
            elif section == "artifacts":
                _check_keys(entry, _ARTIFACT_KEYS, where)
                _text(entry, "id", where)
                _text(entry, "path", where)
                if "kind" in entry and entry["kind"] is not None and not isinstance(entry["kind"], str):
                    raise BatchAuthoringError(f"{where}.kind must be a string or null")
                if "run_id" in entry and entry["run_id"] is not None and not isinstance(entry["run_id"], str):
                    raise BatchAuthoringError(f"{where}.run_id must be a string or null")
                if "metadata" in entry and not isinstance(entry["metadata"], dict):
                    raise BatchAuthoringError(f"{where} needs 'metadata' to be an object")
                norm = copy.deepcopy(entry)
            elif section == "results":
                norm = _normalise_result(entry, where, loaded.manifest.schema_version)
            elif section == "evidence":
                norm = _normalise_evidence(entry, where)
            else:
                norm = _normalise_relationship(entry, where)
                relationships.append(norm)
                continue
            ident = norm["id"]
            if ident in seen_batch:
                raise BatchAuthoringError(
                    f"duplicate ID {ident!r} in batch ({seen_batch[ident]} and {section})"
                )
            seen_batch[ident] = section
            normalised[section].append(norm)

    # Artifacts need file reads before their final shape can be compared.
    existing_artifacts = {
        a["id"]: a for a in raw.get("artifacts", []) if isinstance(a, dict) and "id" in a
    }
    existing_paths = {
        _norm_existing_path(a["path"]): a["id"]
        for a in raw.get("artifacts", [])
        if isinstance(a, dict) and isinstance(a.get("path"), str) and "id" in a
    }
    artifact_entries: dict[str, dict[str, Any]] = {}
    artifact_bytes: dict[str, bytes | bytearray] = {}
    batch_paths: dict[str, str] = {}
    root = loaded.root
    locator_artifact_ids = {
        entry["artifact_id"]
        for entry in normalised["results"]
        if entry.get("locator") is not None and isinstance(entry.get("artifact_id"), str)
    }
    structured_lines: dict[str, set[int]] = {}
    structured_rows: dict[str, set[int]] = {}
    result_artifact_uses: dict[str, int] = {}
    for entry in normalised["results"]:
        artifact_id = entry.get("artifact_id")
        if isinstance(artifact_id, str):
            result_artifact_uses[artifact_id] = (
                result_artifact_uses.get(artifact_id, 0) + 1
            )
        locator = entry.get("locator")
        if isinstance(locator, dict) and isinstance(artifact_id, str):
            if locator.get("kind") == "jsonl":
                structured_lines.setdefault(artifact_id, set()).add(locator["line"])
            elif locator.get("kind") == "csv-cell":
                structured_rows.setdefault(artifact_id, set()).add(locator["row"])
    existing_reads: dict[str, tuple[str, Any]] = {}
    locator_values_cache: dict[str, _LocatorValues] = {}
    csv_profiles: dict[str, CsvProfile | None] = {}

    def release_result_source(artifact_id: Any) -> None:
        if not isinstance(artifact_id, str) or artifact_id not in result_artifact_uses:
            return
        remaining = result_artifact_uses[artifact_id] - 1
        result_artifact_uses[artifact_id] = remaining
        if remaining <= 0:
            artifact_bytes.pop(artifact_id, None)
            existing_reads.pop(artifact_id, None)
            locator_values_cache.pop(artifact_id, None)
            csv_profiles.pop(artifact_id, None)
    for entry in sorted(normalised["artifacts"], key=lambda item: item["id"]):
        ident = entry["id"]
        raw_path = entry["path"]
        if _is_absolute(raw_path.replace("\\", "/")):
            raise _artifact_error(ident, "refused-path", raw_path)
        parts, state = _targeted_parts(root, raw_path)
        if state != "ok":
            raise _artifact_error(ident, state, raw_path)
        rel = "/".join(parts)
        same_as_manifest = rel == loaded.path.name
        if not same_as_manifest:
            try:
                same_as_manifest = os.path.samefile(root / rel, loaded.path)
            except OSError:
                same_as_manifest = False
        if is_excluded_at_discovery(rel) or same_as_manifest:
            raise BatchAuthoringError(
                f"artifact {ident!r} path {raw_path!r} is FlagMark's own manifest, "
                "workspace document or backup"
            )
        if ident in existing_ids and existing_ids[ident] != "artifacts":
            raise BatchAuthoringError(
                f"ID {ident!r} is already used by {existing_ids[ident]}"
            )
        if rel in batch_paths and batch_paths[rel] != ident:
            raise BatchAuthoringError(
                f"artifacts {batch_paths[rel]!r} and {ident!r} name the same path {rel!r}"
            )
        batch_paths[rel] = ident
        existing_owner = existing_paths.get(_norm_existing_path(rel))
        if existing_owner is not None and existing_owner != ident:
            raise BatchAuthoringError(
                f"artifact {ident!r} path {rel!r} is already tracked as {existing_owner!r}"
            )
        read = _read_snapshot_parts(root, parts, cap=MAX_JSON_BYTES)
        if read.state != "ok" or read.snapshot is None or read.snapshot.data is None:
            raise _artifact_error(ident, read.state, raw_path)
        snapshot = read.snapshot
        try:
            artifact = Artifact(
                id=ident,
                path=rel,
                sha256=snapshot.digest,
                size_bytes=snapshot.size,
                kind=entry.get("kind"),
                run_id=entry.get("run_id"),
                metadata=_sort_nested(entry.get("metadata", {})),
            )
        except Exception:
            raise BatchAuthoringError(
                _batch_artifact_validation_message(ident)
            ) from None
        generated = artifact_to_dict(artifact, schema_version=loaded.manifest.schema_version)
        artifact_entries[ident] = generated
        if ident in locator_artifact_ids:
            artifact_bytes[ident] = snapshot.data
        del read, snapshot

    # Resolve existing vs new for every ID-bearing section.
    final_runs = {r["id"] for r in raw.get("runs", []) if isinstance(r, dict) and "id" in r}
    final_artifacts = set(existing_artifacts)
    final_results = {r["id"] for r in raw.get("results", []) if isinstance(r, dict) and "id" in r}
    final_evidence = {e["id"] for e in raw.get("evidence", []) if isinstance(e, dict) and "id" in e}

    new_entries: dict[str, list[dict[str, Any]]] = {section: [] for section in SECTIONS}
    unchanged_counts = {section: 0 for section in SECTIONS}
    changed_counts = {section: 0 for section in SECTIONS}
    lines: list[str] = []

    for entry in sorted(normalised["runs"], key=lambda item: item["id"]):
        ident = entry["id"]
        if ident in existing_ids:
            if existing_ids[ident] != "runs":
                raise BatchAuthoringError(f"ID {ident!r} is already used by {existing_ids[ident]}")
            existing = _find_existing(raw, "runs", ident)
            if existing is not None and _strict_equal(existing, entry):
                unchanged_counts["runs"] += 1
                continue
            raise BatchAuthoringError(
                f"run {ident!r} already exists with different content"
            )
        new_entries["runs"].append(entry)
        final_runs.add(ident)
        changed_counts["runs"] += 1
        lines.append(f"  run {ident}")

    for ident in sorted(artifact_entries):
        generated = artifact_entries[ident]
        if ident in existing_ids:
            if existing_ids[ident] != "artifacts":
                raise BatchAuthoringError(f"ID {ident!r} is already used by {existing_ids[ident]}")
            existing = _find_existing(raw, "artifacts", ident)
            if existing is not None and _strict_equal(existing, generated):
                unchanged_counts["artifacts"] += 1
                continue
            raise BatchAuthoringError(
                f"artifact {ident!r} already exists with different path, content or metadata"
            )
        new_entries["artifacts"].append(generated)
        final_artifacts.add(ident)
        changed_counts["artifacts"] += 1
        lines.append(
            f"  artifact {ident}: {generated['path']} sha256 {generated['sha256']}"
        )

    # Run metadata references may name artifacts/runs added in this batch.
    for entry in new_entries["runs"]:
        metadata = entry.get("metadata", {})
        if isinstance(metadata, dict):
            _validate_run_metadata(
                metadata, f"run {entry['id']!r}", final_artifacts, final_runs
            )
    for entry in new_entries["artifacts"]:
        run_id = entry.get("run_id")
        if run_id is not None and run_id not in final_runs:
            raise BatchAuthoringError(
                f"artifact {entry['id']!r} run_id {run_id!r} is not in the final manifest"
            )

    for entry in sorted(normalised["results"], key=lambda item: item["id"]):
        ident = entry["id"]
        locator = entry.get("locator")
        artifact_id = entry.get("artifact_id")
        structured_locator = _structured_locator(entry)
        if ident in existing_ids:
            if existing_ids[ident] != "results":
                raise BatchAuthoringError(f"ID {ident!r} is already used by {existing_ids[ident]}")
            existing = _find_existing(raw, "results", ident)
            if existing is None or not _strict_equal(existing, entry):
                if structured_locator is not None:
                    raise BatchAuthoringError(
                        f"result {_safe_id(ident)} already exists with different content"
                    )
                raise BatchAuthoringError(
                    f"result {ident!r} already exists with different content"
                )
            if artifact_id is not None:
                if artifact_id not in final_artifacts:
                    if structured_locator is not None:
                        raise BatchAuthoringError(
                            f"result {_safe_id(ident)} artifact_id "
                            f"{_safe_id(artifact_id)} is not in the final manifest"
                        )
                    raise BatchAuthoringError(
                        f"result {ident!r} artifact_id {artifact_id!r} is not in the final manifest"
                    )
                artifact, data = _result_artifact_source(
                    entry,
                    artifact_entries,
                    artifact_bytes,
                    existing_artifacts,
                    root,
                    existing_reads,
                    structured_locator,
                )
                if (
                    structured_locator is not None
                    and artifact.get("run_id") is not None
                    and artifact.get("run_id") != entry["run_id"]
                ):
                    raise BatchAuthoringError(
                        _ownership_conflict_message(
                            ident,
                            entry["run_id"],
                            artifact_id,
                            artifact.get("run_id"),
                            structured=True,
                        )
                    )
                if locator is not None:
                    _validate_locator(
                        entry,
                        artifact,
                        data,
                        root,
                        structured_locator=structured_locator,
                        structured_lines=structured_lines,
                        structured_rows=structured_rows,
                        locator_values_cache=locator_values_cache,
                        csv_profiles=csv_profiles,
                    )
            elif locator is not None:
                if structured_locator is not None:
                    raise BatchAuthoringError(
                        f"result {_safe_id(ident)} has a locator but no artifact_id"
                    )
                raise BatchAuthoringError(
                    f"result {ident!r} has a locator but no artifact_id"
                )
            unchanged_counts["results"] += 1
            release_result_source(artifact_id)
            continue
        run_id = entry["run_id"]
        if run_id not in final_runs:
            if structured_locator is not None:
                raise BatchAuthoringError(
                    f"result {_safe_id(ident)} run_id {_safe_id(run_id)} is not "
                    "in the final manifest"
                )
            raise BatchAuthoringError(
                f"result {ident!r} run_id {run_id!r} is not in the final manifest"
            )
        artifact = None
        data = None
        if artifact_id is not None:
            if artifact_id not in final_artifacts:
                if structured_locator is not None:
                    raise BatchAuthoringError(
                        f"result {_safe_id(ident)} artifact_id "
                        f"{_safe_id(artifact_id)} is not in the final manifest"
                    )
                raise BatchAuthoringError(
                    f"result {ident!r} artifact_id {artifact_id!r} is not in the final manifest"
                )
            artifact, data = _result_artifact_source(
                entry,
                artifact_entries,
                artifact_bytes,
                existing_artifacts,
                root,
                existing_reads,
                structured_locator,
            )
            if artifact.get("run_id") is not None and artifact["run_id"] != run_id:
                raise BatchAuthoringError(
                    _ownership_conflict_message(
                        ident,
                        run_id,
                        artifact_id,
                        artifact["run_id"],
                        structured=structured_locator is not None,
                    )
                )
        if locator is not None:
            if artifact_id is None:
                if structured_locator is not None:
                    raise BatchAuthoringError(
                        f"result {_safe_id(ident)} has a locator but no artifact_id"
                    )
                raise BatchAuthoringError(
                    f"result {ident!r} has a locator but no artifact_id"
                )
            _validate_locator(
                entry,
                artifact,
                data,
                root,
                structured_locator=structured_locator,
                structured_lines=structured_lines,
                structured_rows=structured_rows,
                locator_values_cache=locator_values_cache,
                csv_profiles=csv_profiles,
            )
        new_entries["results"].append(entry)
        final_results.add(ident)
        changed_counts["results"] += 1
        lines.append(f"  result {ident}")
        release_result_source(artifact_id)

    for entry in sorted(normalised["evidence"], key=lambda item: item["id"]):
        ident = entry["id"]
        if ident in existing_ids:
            if existing_ids[ident] != "evidence":
                raise BatchAuthoringError(f"ID {ident!r} is already used by {existing_ids[ident]}")
            existing = _find_existing(raw, "evidence", ident)
            if existing is not None and _strict_equal(existing, entry):
                unchanged_counts["evidence"] += 1
                continue
            raise BatchAuthoringError(
                f"claim {ident!r} already exists with different content"
            )
        new_entries["evidence"].append(entry)
        final_evidence.add(ident)
        changed_counts["evidence"] += 1
        lines.append(f"  claim {ident}")

    existing_relationships = [
        r for r in raw.get("relationships", []) if isinstance(r, dict)
    ]
    seen_batch_relationships: set[str] = set()
    for rel in sorted(
        relationships,
        key=lambda r: (
            r["source"], r["target"], r["type"],
            json.dumps(r, sort_keys=True, ensure_ascii=False),
        ),
    ):
        marker = json.dumps(rel, sort_keys=True, ensure_ascii=False)
        if marker in seen_batch_relationships:
            raise BatchAuthoringError(f"duplicate relationship in batch: {rel['source']!r} -> {rel['target']!r}")
        seen_batch_relationships.add(marker)
        if any(_strict_equal(rel, existing) for existing in existing_relationships):
            unchanged_counts["relationships"] += 1
            continue
        new_entries["relationships"].append(rel)
        changed_counts["relationships"] += 1
        lines.append(
            f"  relationship {rel['source']} -> {rel['target']} ({rel['type']})"
        )

    working = copy.deepcopy(raw)
    for section in ("runs", "artifacts", "results", "evidence"):
        if new_entries[section]:
            working.setdefault(section, []).extend(new_entries[section])
    if new_entries["relationships"]:
        working.setdefault("relationships", []).extend(new_entries["relationships"])

    final_ids = _section_ids(working)
    for section in ("results", "evidence"):
        for entry in new_entries[section]:
            ident = entry["id"]
            if section == "results":
                if entry["run_id"] not in final_runs:
                    raise BatchAuthoringError(f"result {ident!r} run_id does not exist")
                artifact_id = entry.get("artifact_id")
                if artifact_id is not None and artifact_id not in final_artifacts:
                    raise BatchAuthoringError(f"result {ident!r} artifact_id does not exist")
            else:
                for key in ("supports", "contradicts"):
                    for target in entry.get(key, []) or []:
                        if target not in final_ids:
                            raise BatchAuthoringError(
                                f"claim {_safe_id(ident)} {key} names "
                                f"{_safe_id(target)}, which is not in the manifest. "
                                "Add the missing target in this batch or add it "
                                "first, then rerun the batch."
                            )
    for rel in new_entries["relationships"]:
        for key in ("source", "target"):
            if rel[key] not in final_ids:
                raise BatchAuthoringError(
                    f"relationship {key} {rel[key]!r} is not in the manifest"
                )

    try:
        manifest = validate_manifest(working)
        authoring._check_link_types(manifest)
    except authoring.AuthoringError as exc:
        raise BatchAuthoringError(str(exc)) from None
    except Exception:
        hint = authoring._manifest_validation_hint(working)
        raise BatchAuthoringError(
            hint or "the batch would produce an invalid manifest"
        ) from None
    cap_error = _candidate_manifest_cap_error(manifest, new_entries["results"])
    if cap_error is not None:
        raise BatchAuthoringError(cap_error)
    for entry in new_entries["runs"]:
        try:
            authoring._validate_run_selectors(working, entry["id"])
        except authoring.AuthoringError as exc:
            raise BatchAuthoringError(str(exc)) from None
    try:
        dump_raw(working).encode("utf-8")
    except (UnicodeEncodeError, TypeError, ValueError, RecursionError) as exc:
        raise BatchAuthoringError(
            f"the batch cannot be written as UTF-8 manifest text: {exc}"
        ) from None

    return BatchPlan(
        raw=working,
        changed=changed_counts,
        unchanged=unchanged_counts,
        lines=lines,
    )
