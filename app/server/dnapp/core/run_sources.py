"""A flow run's record of the FCS files it read, sources.json in its folder (docs/app/cell-rows.md):
the run's gate and, for each of the gate's files in its order (left-out files too), its number
from 1, its upload's name and id, and the size, SHA-256, event count and channels gates.json
recorded for it. It holds no path: the file is found again through its upload, so a data folder
moved elsewhere still works. The flow worker writes it as the run starts; a run made before it was
written gets the same record from its gate (from_gate), while the gate stands. A cells table
(features/cellrows) reads it, and the plot payload takes each file's event count from it."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from dnapp.core.config import SOURCES_FILE, SOURCES_SCHEMA
from dnapp.core.errors import ApiError
from dnapp.core.payload import read_json
from dnapp.core.workspace import write_json

FILE_KEYS = ("number", "name", "upload", "size", "sha256", "n_events", "pnn", "pns")


def _files(entries: list[dict], uploads: list[str]) -> list[dict]:
    if len(entries) != len(uploads):
        raise ValueError(f"{len(entries)} gated files for {len(uploads)} uploads")
    return [
        {
            "number": int(e["number"]),
            "name": str(e["name"]),
            "upload": str(u),
            "size": int(e["size"]),
            "sha256": str(e["sha256"]),
            "n_events": int(e["n_events"]),
            "pnn": [str(c) for c in e["pnn"]],
            "pns": [str(c) for c in e["pns"]],
        }
        for e, u in zip(entries, uploads, strict=True)
    ]


def write(out: Path, gate_id: str, entries: list[dict], uploads: list[str]) -> None:
    """sources.json for the run in out, from its gate's gates.json entries (gate order) and the
    gate's uploads in the same order."""
    record = {"schema": SOURCES_SCHEMA, "gate": gate_id, "files": _files(entries, uploads)}
    write_json(out / SOURCES_FILE, record)


def from_gate(gate_id: str, entries: list[dict], uploads: list[str]) -> dict:
    """The record write would have written, built from the gate for a run made before runs wrote
    one, and marked as taken from gates.json."""
    return {
        "schema": SOURCES_SCHEMA,
        "gate": gate_id,
        "files": _files(entries, uploads),
        "from": "gates.json",
    }


def read(out: Path, rid: str) -> dict | None:
    """The run's sources.json, or None when it has none; 409 when it is not a record of this
    schema with every key."""
    path = out / SOURCES_FILE
    if not path.is_file():
        return None
    bad = ApiError("wrong_state", f"Run {rid}'s sources.json is not a {SOURCES_SCHEMA} record.")
    try:
        record = read_json(path)
    except (OSError, ValueError):
        raise bad from None
    if not isinstance(record, dict) or record.get("schema") != SOURCES_SCHEMA:
        raise bad
    files = record.get("files")
    if not isinstance(record.get("gate"), str) or not isinstance(files, list):
        raise bad
    if not all(isinstance(f, dict) and all(k in f for k in FILE_KEYS) for f in files):
        raise bad
    return {"schema": SOURCES_SCHEMA, "gate": record["gate"], "files": files, "from": SOURCES_FILE}


def events(out: Path, entries: Callable[[], list[dict] | None] | None = None) -> dict[int, int]:
    """Each file's event count by its number: from sources.json, else from the gate's entries,
    which entries() gives (it reads gates.json, so it is called only then); {} when neither can
    be read."""
    try:
        record = read(out, out.name)
    except ApiError:
        record = None
    files = record["files"] if record else (entries() if entries else None) or []
    try:
        return {int(f["number"]): int(f["n_events"]) for f in files}
    except (KeyError, TypeError, ValueError):
        return {}
