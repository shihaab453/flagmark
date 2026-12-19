"""Recorded run inventory shared by the single-manifest and workspace CLIs."""

from __future__ import annotations

import json
import os
from json.encoder import encode_basestring_ascii
from typing import Any

from .models import Manifest


def summarize_metadata(metadata: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Whitelisted adapter summaries, never arbitrary metadata."""
    summaries: dict[str, dict[str, Any]] = {}
    mlflow = metadata.get("mlflow")
    if isinstance(mlflow, dict):
        summary = {
            key: mlflow[key]
            for key in ("experiment_id", "experiment_name", "run_id", "status", "lifecycle_stage")
            if isinstance(mlflow.get(key), str)
        }
        if summary:
            summaries["mlflow"] = summary
    sacred = metadata.get("sacred")
    if isinstance(sacred, dict):
        summary = {
            key: sacred[key]
            for key in ("status", "command", "start_time", "stop_time")
            if isinstance(sacred.get(key), str)
        }
        if summary:
            summaries["sacred"] = summary
    wandb = metadata.get("wandb")
    if isinstance(wandb, dict):
        summary = {
            key: wandb[key]
            for key in ("run_id", "summary")
            if isinstance(wandb.get(key), str)
        }
        if summary:
            summaries["wandb"] = summary
    return summaries


def inventory_rows(
    manifest: Manifest,
    *,
    member: str = "",
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> list[dict[str, Any]]:
    """Rows for one manifest, with per-run artifact/result counts."""
    artifacts: dict[str, int] = {}
    results: dict[str, int] = {}
    for artifact in manifest.artifacts:
        if artifact.run_id is not None:
            artifacts[artifact.run_id] = artifacts.get(artifact.run_id, 0) + 1
    for result in manifest.results:
        results[result.run_id] = results.get(result.run_id, 0) + 1
    rows: list[dict[str, Any]] = []
    for run in manifest.runs:
        row: dict[str, Any] = {
            "member": member,
            "run": run.id,
            "name": run.name,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "params": run.params,
            "conditions": (
                run.conditions.model_dump(mode="json")
                if run.conditions is not None
                else None
            ),
            "counts": {
                "artifacts": artifacts.get(run.id, 0),
                "results": results.get(run.id, 0),
            },
        }
        if include_metadata:
            row["metadata"] = run.metadata
        if include_summaries:
            summaries = summarize_metadata(run.metadata)
            if summaries:
                row["summaries"] = summaries
        rows.append(row)
    return rows


def runs_manifest(
    manifest: Manifest,
    *,
    manifest_path: str,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> dict[str, Any]:
    return {
        "format": "runevidence-runs-v1",
        "version": "0.1",
        "manifest": manifest_path,
        "metadata": include_metadata,
        "summaries": include_summaries,
        "runs": inventory_rows(
            manifest,
            include_metadata=include_metadata,
            include_summaries=include_summaries,
        ),
        "exit_code": 0,
    }


_STREAM_LARGE_STRING_MIN_CHARS = 4096
_STREAM_LARGE_STRING_CHUNK_CHARS = 65536


def _iter_row_strings(value):
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            for key, nested in item.items():
                if isinstance(key, str):
                    yield key
                stack.append(nested)
        elif isinstance(item, (list, tuple)):
            stack.extend(item)


def _contains_large_string(value) -> bool:
    if isinstance(value, str):
        return len(value) >= _STREAM_LARGE_STRING_MIN_CHARS
    if isinstance(value, dict):
        for key, nested in value.items():
            if isinstance(key, str) and len(key) >= _STREAM_LARGE_STRING_MIN_CHARS:
                return True
            if isinstance(nested, str):
                if len(nested) >= _STREAM_LARGE_STRING_MIN_CHARS:
                    return True
            elif isinstance(nested, (dict, list, tuple)) and _contains_large_string(nested):
                return True
        return False
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, str):
                if len(item) >= _STREAM_LARGE_STRING_MIN_CHARS:
                    return True
            elif isinstance(item, (dict, list, tuple)) and _contains_large_string(item):
                return True
        return False
    return False


def _new_stream_prefix(strings) -> str:
    while True:
        prefix = f"__runevidence_stream_{os.urandom(16).hex()}_"
        if not any(prefix in existing for existing in strings):
            return prefix


def _prepare_streamed_row(value, prefix, counter, replacements):
    if isinstance(value, str):
        if len(value) >= _STREAM_LARGE_STRING_MIN_CHARS:
            token = f"{prefix}{counter[0]}__"
            counter[0] += 1
            replacements[token] = value
            return token
        return value
    if isinstance(value, dict):
        prepared = {}
        for key, nested in value.items():
            if isinstance(key, str):
                key = _prepare_streamed_row(key, prefix, counter, replacements)
            prepared[key] = _prepare_streamed_row(nested, prefix, counter, replacements)
        return prepared
    if isinstance(value, (list, tuple)):
        return [
            _prepare_streamed_row(item, prefix, counter, replacements)
            for item in value
        ]
    return value


def _write_indented_text(stream, text: str) -> None:
    if "\n" in text:
        stream.write(text.replace("\n", "\n    "))
    elif text:
        stream.write(text)


def _write_streamed_string(stream, value: str) -> None:
    stream.write('"')
    for start in range(0, len(value), _STREAM_LARGE_STRING_CHUNK_CHARS):
        piece = value[start : start + _STREAM_LARGE_STRING_CHUNK_CHARS]
        encoded = encode_basestring_ascii(piece)
        stream.write(encoded[1:-1])
    stream.write('"')


def _write_streamed_chunk(stream, chunk: str, prefix: str, replacements) -> None:
    while chunk:
        index = chunk.find(prefix)
        if index == -1:
            _write_indented_text(stream, chunk)
            return
        quote_start = index - 1
        end = chunk.find('"', index)
        token = chunk[index:end]
        value = replacements.get(token)
        if value is None or quote_start < 0 or chunk[quote_start] != '"':
            _write_indented_text(stream, chunk[: index + len(prefix)])
            chunk = chunk[index + len(prefix) :]
            continue
        if quote_start:
            _write_indented_text(stream, chunk[:quote_start])
        _write_streamed_string(stream, value)
        chunk = chunk[end + 1 :]


def _write_runs_json_document(
    stream,
    *,
    header,
    rows,
    exit_code: int,
    encode,
    encode_chunks,
    array_key: str = "runs",
    list_fields=(),
    trailing=(),
    stream_large_strings: bool = False,
) -> None:
    """Write one streamed JSON envelope and its array items incrementally.

    The layout matches one ``json.dumps(document, indent=2)`` call: fields in
    header order, then the array under ``array_key`` (default ``"runs"``),
    then optional trailing fields, then ``exit_code`` and one trailing newline.
    Header scalar fields are small and use ``encode``. A header field whose key
    is named in ``list_fields`` is a list written item by item: empty as
    ``[]``, non-empty with four-space items, commas and a two-space closing
    bracket, matching nested ``json.dumps(..., indent=2)`` output for scalar
    items. Each array item is consumed from the caller's incremental chunk
    iterator ``encode_chunks(item)`` (for example
    ``JSONEncoder.iterencode``), written chunk by chunk, and never built as a
    whole-item string or a whole-item indented copy. A chunk with no newline is
    written as-is without copying or replacing; only chunks containing a
    newline receive the four-space continuation indent. By default
    (``stream_large_strings=False``) one large scalar token is still emitted by
    the encoder as one chunk, which is an accepted size limit, not a bound, and
    a list-contained large scalar also takes the newline-replace copy path.
    When ``stream_large_strings=True`` (the two runs emitters), rows containing
    strings of at least 4096 characters are prepared with one random ASCII
    prefix checked once against all row strings, unique prefix-plus-counter
    placeholder tokens, and bounded per-code-point chunks emitted through
    ``encode_basestring_ascii``; the default path is unchanged and matrix JSON
    keeps the default. ``trailing`` is an ordered sequence of
    ``(key, value)`` fields written after the array, or a zero-argument
    callable returning that sequence after the array has been consumed. Each
    chunk, chunk iterator and item reference is released before the next item
    is requested. The caller keeps its own encoder flags and envelope fields.
    The explicit flush surfaces a write or flush failure inside the route.
    """
    stream.write("{")
    first = True
    for key, value in header:
        if not first:
            stream.write(",")
        stream.write("\n  ")
        stream.write(encode(key))
        stream.write(": ")
        if key in list_fields:
            stream.write("[")
            first_item = True
            for item in value:
                if not first_item:
                    stream.write(",")
                stream.write("\n    ")
                stream.write(encode(item))
                del item
                first_item = False
            if not first_item:
                stream.write("\n  ")
            stream.write("]")
        else:
            stream.write(encode(value))
        first = False
    if not first:
        stream.write(",")
    stream.write("\n  ")
    stream.write(encode(array_key))
    stream.write(": [")
    first_row = True
    for row in rows:
        if not first_row:
            stream.write(",")
        stream.write("\n    ")
        if stream_large_strings and _contains_large_string(row):
            strings = list(_iter_row_strings(row))
            prefix = _new_stream_prefix(strings)
            del strings
            replacements: dict[str, str] = {}
            prepared = _prepare_streamed_row(row, prefix, [0], replacements)
            chunks = encode_chunks(prepared)
            for chunk in chunks:
                _write_streamed_chunk(stream, chunk, prefix, replacements)
                del chunk
            del chunks, prepared, replacements
        else:
            chunks = encode_chunks(row)
            for chunk in chunks:
                if "\n" in chunk:
                    stream.write(chunk.replace("\n", "\n    "))
                else:
                    stream.write(chunk)
                del chunk
            del chunks
        del row
        first_row = False
    if not first_row:
        stream.write("\n  ")
    stream.write("]")
    trailing_fields = trailing() if callable(trailing) else trailing
    for key, value in trailing_fields:
        stream.write(",")
        stream.write("\n  ")
        stream.write(encode(key))
        stream.write(": ")
        stream.write(encode(value))
    stream.write(",")
    stream.write("\n  ")
    stream.write(encode("exit_code"))
    stream.write(": ")
    stream.write(encode(exit_code))
    stream.write("\n}\n")
    stream.flush()


def _shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, allow_nan=False)


def format_runs(data: dict[str, Any]) -> str:
    lines = [f"Manifest: {_shown(data['manifest'])}", f"Runs ({len(data['runs'])}):"]
    for row in data["runs"]:
        name = f" ({row['name']})" if row["name"] else ""
        lines.append(
            f"  {row['run']}{name}: {row['counts']['artifacts']} artifacts, "
            f"{row['counts']['results']} results"
        )
        if row["params"]:
            lines.append(f"    params: {_shown(row['params'])[:240]}")
        if row["conditions"] is not None:
            lines.append(f"    conditions: {_shown(row['conditions'])[:240]}")
        if row["started_at"]:
            lines.append(f"    started: {_shown(row['started_at'])[:80]}")
        if data["metadata"]:
            lines.append(f"    metadata: {_shown(row['metadata'])[:240]}")
        if data.get("summaries") and row.get("summaries"):
            lines.append(f"    summaries: {_shown(row['summaries'])[:240]}")
    return "\n".join(lines)
